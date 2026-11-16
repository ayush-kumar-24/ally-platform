import { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { useApp } from '../context/AppContext';
import { getCurrentSession, normalise, resumeOrStart, submitAnswer } from '../services/diagnosis';
import { explainLimit, getMyPlan } from '../services/plans';
import { grantDiagnosisConsent } from '../services/consents';
import { useVoiceInput } from '../hooks/useVoiceInput';
import useAutoGrow from '../hooks/useAutoGrow';
import FeedbackPrompt from '../components/FeedbackPrompt';
import InterviewShell from '../components/interview/InterviewShell';
import InterviewComposer from '../components/interview/InterviewComposer';
import InterviewNotice from '../components/interview/InterviewNotice';
import { ICONS } from '../components/interview/icons';
import { areasCovered } from '../components/interview/turns';
import { FEEDBACK } from '../services/feedback';
import { clearDraft, DRAFT, readDraft, writeDraft } from '../services/drafts';
import { track } from '../utils/track';

/* There was a filter bar here: All / Revenue / Strategy / Team / Operations /
   Finance / Market. It filtered nothing -- the click handler set state nothing
   ever read -- and none of those seven are real: the question bank uses
   seventeen categories ("Sales Execution", "Founder Psychology", "Target
   Customer & ICP" and so on), and the server decides what to ask next anyway.
   A founder cannot choose their own diagnosis path, so offering a chooser was
   a lie twice over. What's shown now is the category actually being asked, on the
   question card itself (each question carries its own `area`). */

const clock = (d) => (d ? new Date(d) : new Date()).toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' });

/* POST /diagnosis/start answers 409 when the founder has not finished an
   EARLIER phase -- this chat is the third of three (Founder DNA, then the
   Current Problem capture, then the business interrogation). That is a routing
   answer, not a server fault: no amount of refreshing clears it, so the
   generic "please refresh to try again" below is both wrong and a dead end for
   anyone who arrives here early. Each one names the phase that is actually
   next, and we take them there -- the same move CurrentProblemChat makes when
   Founder DNA is missing. Keyed on the backend's error class name (ApiError
   carries it as `code`) rather than the bare status, so a future 409 that
   means something else is not silently swallowed as a wrong-turn. */
const NEXT_PHASE = {
  FounderDnaNotCompleteError: {
    text: "Let's finish getting to know you first — I'll take you back.",
    go: '/app/founder-dna-journey',
  },
  CurrentProblemNotCompleteError: {
    text: "First tell me what's going on, in your own words — I'll take you there.",
    go: '/app/current-problem',
  },
};

export default function DiagnosisChat() {
  const navigate = useNavigate();
  const { showToast } = useApp();
  const [answered, setAnswered] = useState(0);
  const [messages, setMessages] = useState([]);
  /* Seeded from the draft store, so walking off to the Compass mid-answer
     and coming back does not lose a paragraph that was never sent. Only the
     UNSENT text lives there -- everything already submitted is on the server,
     which is what makes resume work at all. See services/drafts.js for why
     this is sessionStorage and what that does and does not promise. */
  const [input, setInput] = useState(() => readDraft(DRAFT.DIAGNOSIS));
  const taRef = useAutoGrow(input);
  const [question, setQuestion] = useState(null);
  const [sessionId, setSessionId] = useState(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  // Set only when the founder has already completed their one free diagnosis
  // (DiagnosisAlreadyCompletedError). This blocks the diagnosis screen
  // entirely -- there is no partial state to resume into, so nothing below it
  // renders at all. See the resumeOrStart().catch below.
  const [blocked, setBlocked] = useState(null);
  const [consenting, setConsenting] = useState(false);

  // Resume if a session is in progress, otherwise start one. The server owns the
  // progress, which is what makes closing the tab mid-diagnosis safe.
  useEffect(() => {
    let cancelled = false;
    resumeOrStart()
      .then((session) => {
        if (cancelled) return;
        setSessionId(session.sessionId);
        setQuestion(session.question);
        // Real counters, straight off the session the server already returns.
        setAnswered(session.answered ?? 0);
        // Live-reproduced: resuming showed only the single current question
        // -- every prior answer was safely saved server-side but never sent
        // back to render, so the transcript looked wiped on every reload.
        // Rebuilds the full history as alternating ally/founder bubbles,
        // oldest first, using each turn's real answered_at rather than "now".
        const past = session.history.flatMap((h) => [
          { role: 'ally', kind: 'question', area: h.category, time: clock(h.answeredAt), text: h.questionText },
          { role: 'me', kind: 'answer', time: clock(h.answeredAt), text: h.answerText },
        ]);
        // A plain page load really can end a diagnosis: _attach_question
        // (diagnosis/service.py) completes the session when the bank is
        // exhausted or the scorer already flipped routing_state to
        // generate_report, so GET /current answers is_complete with no
        // question. Only `question.text` was branched on below, so that
        // reply fell through every branch and left the founder on a blank
        // transcript with a live input box, on a diagnosis already over and
        // a report already being built. Same hand-off as the answer path.
        if (session.complete) {
          setDone(true);
          setMessages([...past, { role: 'ally', kind: 'done', time: clock(),
            text: 'That completes your diagnosis. I am building your report now.' }]);
          return;
        }
        if (session.question?.text) {
          // A greeting precedes the first question on a genuine fresh start
          // only -- resuming reloads the same in-progress session (page
          // refresh, closed tab), and re-greeting there would read as Ally
          // forgetting the conversation was already underway.
          const opening = session.resumed
            ? []
            : [{ role: 'ally', kind: 'note', time: clock(),
                // No question count. The engine picks adaptively and stops when
                // it has enough, so any number here is a promise the diagnosis
                // does not make -- and one a founder would hold it to.
                // The second sentence is the only way a founder learns they can
                // ask: a question they do not understand is explained again in
                // simpler words rather than scored (see diagnosis/advisor.py).
                text: "Hi, I'm Ally. Let's get started — answer honestly and we'll get to your report as fast as your answers let us. If a question isn't clear, just tell me and I'll explain it more simply." }];
          setMessages([...opening, ...past, {
            role: 'ally', kind: 'question', area: session.question.category,
            text: session.question.text, time: clock(),
          }]);
        }
      })
      .catch(async (error) => {
        if (cancelled) return;
        const limit = explainLimit(error);
        if (limit?.kind === 'completed') {
          // Not a transient failure -- the founder's one free diagnosis is
          // already spent, and starting is never going to succeed here. The
          // chat UI never mounts for this founder; it stays blocked at the
          // message below until they upgrade or go read their report.
          setBlocked({ kind: 'completed', text: limit.message });
          return;
        }
        // Live-reported: a founder who HAD finished their diagnosis was still
        // told to "refresh to try again", forever. DiagnosisAlreadyCompletedError
        // is only one of the ways POST /start refuses someone who is already
        // done -- the route also runs consent, profile and rate-limit gates
        // ahead of the handler, and any of those answers with a different code
        // (403/429/5xx) that lands here instead. Refreshing cannot clear any of
        // them, so the message above was both wrong and a dead end.
        //
        /* An earlier phase is unfinished -- settled by the error itself, so
           there is nothing to ask /plans about. Handled before the usage
           lookup below for that reason, and because that lookup can fail on
           its own and fall through to the dead-end message. */
        const phase = NEXT_PHASE[error?.code];
        if (phase) {
          setMessages([{ role: 'ally', kind: 'note', time: clock(), text: phase.text }]);
          setTimeout(() => { if (!cancelled) navigate(phase.go, { replace: true }); }, 1800);
          return;
        }
        /* No stage on the founder, so there is no question bank to draw from.
           Nowhere to send them automatically -- the backend's own message
           already says where to set it -- so this blocks rather than loops. */
        if (error?.code === 'StageNotRecordedError') {
          setBlocked({ kind: 'stage', text: error.detail
            || "Tell us what stage you're at in your profile — the questions you'll be asked depend on it." });
          return;
        }
        /* The two consent gates. Both are 403s a refresh can never clear, and
           both were landing on the dead-end message below -- the live run that
           found this had answered the entire Founder DNA interview and the
           current-problem phase before hitting it, because POST
           /diagnosis/start is the only one of the three gated by
           `require_diagnosis_consent`. The backend's own detail names the
           screen to fix it on, so it is shown rather than reworded. */
        if (error?.code === 'DiagnosisConsentMissingError'
            || error?.code === 'ProcessingRestrictedError') {
          setBlocked({
            kind: error.code === 'ProcessingRestrictedError' ? 'restricted' : 'consent',
            text: error.detail
              || 'Ally needs your consent to run a diagnosis on your answers. You can give it from your profile.',
          });
          return;
        }
        // The founder's usage is the thing that actually settles it, so ask for
        // it rather than inferring the answer from which error came back. Same
        // count and limit the start gate enforces (plans/router.py
        // _diagnosis_usage exists so the two can never disagree).
        try {
          const usage = (await getMyPlan())?.diagnosis_usage;
          if (cancelled) return;
          if (usage && usage.limit != null && usage.used >= usage.limit) {
            setBlocked({ kind: 'completed', text: 'Your diagnosis is complete — your report is ready to read.' });
            return;
          }
        } catch {
          // Could not confirm either way; say the honest transient thing below
          // rather than guessing at a completion that may not have happened.
        }
        if (cancelled) return;
        setMessages([{ role: 'ally', kind: 'error', time: clock(),
          text: "I couldn't start your diagnosis just now. Please refresh to try again." }]);
      });
    return () => { cancelled = true; };
    // `navigate` is stable across renders in react-router v6, so listing it
    // cannot re-run this effect and re-start the diagnosis.
  }, [navigate]);

  const answer = async (text) => {
    if (!text.trim() || busy || done) return;
    setMessages(prev => [...prev, { role: 'me', kind: 'answer', text, time: clock() }]);
    setInput('');
    /* Sent, so it is no longer a draft. Cleared here rather than on success:
       the text is in `messages` and in the request either way, and leaving it
       in the store would re-fill the composer with the answer they just gave. */
    clearDraft(DRAFT.DIAGNOSIS);
    setBusy(true);
    try {
      const res = await submitAnswer({ questionId: question?.id, answer: text });
      const state = normalise(res, true);
      // The answer did not address the question -- nothing was kept and the same
      // question stands. Handled before anything below, because the server sends
      // that same question back as `question`, which would otherwise render as
      // Ally asking it twice in a row with no explanation. Mirrors
      // FounderDnaChat, which gates the identity phase the same way.
      if (!state.accepted) {
        setMessages(prev => [...prev, {
          role: 'ally', kind: 'nudge', time: clock(),
          text: state.reprompt || "That didn't quite answer the question — try again.",
        }]);
        return;
      }
      const next = state.question;
      // The server's count is authoritative; only fall back to counting
      // locally if it didn't send one.
      if (typeof state.answered === 'number') setAnswered(state.answered);
      else setAnswered(a => a + 1);
      // Trust the explicit is_complete flag over "no next question": a transient
      // gap must not be mistaken for the end of the diagnosis.
      //
      // Branch on `complete` FIRST. The previous shape — `if (next?.text &&
      // !state.complete) ... else done` — fell into the completion branch on
      // any falsy question regardless of the flag, which is the opposite of
      // what the comment above describes. A response carrying no question and
      // is_complete:false (an abandoned session, a serialisation gap) told the
      // founder their diagnosis was over and sent them to /app/thinking, where
      // no report would ever arrive.
      if (state.complete) {
        setDone(true);
        // The answer that finished it -- the live moment, once. The resume
        // paths below also set done, but for a diagnosis completed earlier.
        track('diagnosis_complete');
        setMessages(prev => [...prev, {
          role: 'ally', kind: 'done', time: clock(),
          text: 'That completes your diagnosis. I am building your report now.',
        }]);
        // The hand-off to the report interstitial now waits on the feedback
        // prompt below: the moment the diagnosis ends is the only point the
        // founder has just experienced it, and navigating 1.2s later would tear
        // the dialog off the screen. FeedbackPrompt resolves immediately when
        // there is nothing to ask, so this never strands anyone.
      } else if (next?.text) {
        setQuestion(next);
        setMessages(prev => [...prev, {
          role: 'ally', kind: 'question', area: next.category, time: clock(), text: next.text,
        }]);
      } else {
        // Not complete, but no question came back. The answer was accepted, so
        // the founder has not lost anything — keep them on the question they
        // are already sitting on rather than declaring the diagnosis over.
        setMessages(prev => [...prev, {
          // No `retry`: the answer WAS accepted, and resending it would score
          // it a second time.
          role: 'ally', kind: 'error', time: clock(),
          text: "Got that. I lost my place for a second — give me the next one "
            + 'again by refreshing, and nothing you have answered will be lost.',
        }]);
      }
    } catch (error) {
      /* The same two consent gates the start effect handles, reached here
         instead. A session already in progress is resumed through GET
         /diagnosis/current, which is deliberately ungated -- so a founder
         without diagnosis consent lands mid-diagnosis and only meets the gate
         on POST /diagnosis/answer. Live-reproduced: every answer then 403'd in
         ~50ms and fell through to "That didn't save", which is untrue (nothing
         was going to save) and gave no way forward. Same screen as the start
         path, so "Give consent and continue" is one click away. */
      if (error?.code === 'DiagnosisConsentMissingError'
          || error?.code === 'ProcessingRestrictedError') {
        setBlocked({
          kind: error.code === 'ProcessingRestrictedError' ? 'restricted' : 'consent',
          text: error.detail
            || 'Ally needs your consent to run a diagnosis on your answers. You can give it from your profile.',
        });
        return;
      }
      // Live-reproduced: a client-side timeout on this call does not mean the
      // server failed -- the answer-scoring pipeline routinely runs 12-15s and
      // has hit 23s, and the server goes on to save successfully after the
      // client has already given up and shown a "failed" message. Blindly
      // saying "try again" is actively wrong there: resubmitting the same
      // question_id after the server already advanced past it gets rejected
      // with 409 QuestionMismatchError, which read as a second, worse failure
      // for an answer that was never actually lost. Check server truth first.
      try {
        const raw = await getCurrentSession();
        const current = raw ? normalise(raw, true) : null;
        if (current?.question?.id && current.question.id !== question?.id) {
          // The server did move on -- the answer saved. Silently reconcile
          // instead of alarming the founder over nothing.
          setQuestion(current.question);
          if (typeof current.answered === 'number') setAnswered(current.answered);
          setMessages(prev => [...prev, {
            role: 'ally', kind: 'question', area: current.question.category,
            time: clock(), text: current.question.text,
          }]);
          return;
        }
        if (raw === null) {
          // No active session at all -- it genuinely completed while we were
          // waiting on this request (the last answer crossed the confidence
          // threshold or the 30-question cap).
          setDone(true);
          setMessages(prev => [...prev, {
            role: 'ally', kind: 'done', time: clock(),
            text: 'That completes your diagnosis. I am building your report now.',
          }]);
          return;
        }
      } catch {
        // The reconciliation check itself failed -- fall through to the
        // honest "didn't save" message below, since we genuinely don't know.
      }
      setMessages(prev => [...prev, {
        role: 'ally', kind: 'error', retry: true, time: clock(),
        text: "That didn't save. Your answer wasn't lost — try sending it again.",
      }]);
    } finally {
      setBusy(false);
    }
  };

  // Voice is free on every plan in diagnosis (only chat is plan-gated) -- no
  // canUseVoiceInChat check here, matching the product decision.
  const voice = useVoiceInput({
    context: 'diagnosis',
    onTranscribed: (text) => setInput((prev) => {
      const next = prev ? `${prev} ${text}` : text;
      writeDraft(DRAFT.DIAGNOSIS, next);
      return next;
    }),
    onError: () => showToast('Could not access the microphone — check your browser permissions.'),
    inputRef: taRef,
  });

  /* Give the consent and start the diagnosis, from the screen that refused
     it. A reload rather than re-running the start effect by hand: the whole
     page's state -- session, question, history -- is derived from that one
     start call, and re-entering it from here would have to reproduce every
     branch it takes. This path runs at most once per founder. */
  const grantConsent = async () => {
    if (consenting) return;
    setConsenting(true);
    try {
      await grantDiagnosisConsent();
    } catch {
      setConsenting(false);
      showToast('Could not save your consent just now. Please try again.');
      return;
    }
    window.location.reload();
  };

  /* One screen per REASON the diagnosis will not start, because they are not
     the same news. This used to render "Diagnosis already completed" with a
     "View your report" button for every one of them -- so a founder with no
     stage recorded, or one whose consent was never stored, was told their
     diagnosis was finished and sent to a report that does not exist. */
  if (blocked) {
    const kind = blocked.kind || 'completed';
    const view = {
      completed: {
        icon: ICONS.check,
        tone: 'done',
        heading: 'Diagnosis already completed',
        action: { label: 'View your report', go: '/app/report' },
      },
      stage: {
        icon: ICONS.compass,
        tone: 'blocked',
        heading: 'One thing missing first',
        action: { label: 'Go to your profile', go: '/app/profile' },
      },
      consent: {
        icon: ICONS.lock,
        tone: 'blocked',
        heading: 'Ally needs your consent',
        // Handled here rather than by sending the founder away: the Privacy
        // Center can withdraw consent but has no control that GIVES it, so
        // "you can give it from your profile" had nowhere to land.
        action: { label: 'Give consent and continue', onClick: grantConsent },
      },
      restricted: {
        icon: ICONS.pause,
        tone: 'blocked',
        heading: 'AI processing is paused',
        // Deliberately NOT a one-click grant. They restricted processing on
        // purpose; undoing that belongs in the Privacy Center, where the
        // choice was made.
        action: { label: 'Open Privacy Center', go: '/app/profile' },
      },
    }[kind];

    return (
      <InterviewNotice
        phase="diagnosis"
        complete={kind === 'completed'}
        tone={view.tone}
        icon={view.icon}
        title={view.heading}
        actions={[{
          label: consenting ? 'Saving…' : view.action.label,
          disabled: consenting,
          onClick: view.action.onClick || (() => navigate(view.action.go)),
        }]}
      >
        <p>{blocked.text}</p>
      </InterviewNotice>
    );
  }

  /* Real numbers only. There is no total to show the count against -- the
     engine picks questions adaptively and stops when it has enough, so
     "12 of N" would be inventing the N. The areas covered are the honest
     sense of ground gained: they come straight off the questions asked. */
  const areas = areasCovered(messages).length;
  const progressText = answered > 0
    ? `${answered} answered${areas > 1 ? ` · ${areas} areas covered` : ''}`
    : 'Just started';

  return (
    <>
      <InterviewShell
        phase="diagnosis"
        label="Your diagnosis with Ally"
        messages={messages}
        busy={busy}
        complete={done}
        progress={{ text: progressText }}
        /* The only way a founder learns they can ask: a question they do not
           understand is explained again in simpler words rather than scored
           (see diagnosis/advisor.py). */
        helper="Not sure what this is asking? Say so — Ally will explain it more simply."
        /* "I'm not sure" is a real answer, and the responsiveness gate treats
           it as one -- it judges topic, not quality.

           "Can you rephrase that?" and "Skip this one" are deliberately NOT
           here. There is no rephrase or skip endpoint -- every chip posts to
           /diagnosis/answer -- so both sent a NON-ANSWER into the scored
           evidence set. The gate catches the first tap and re-asks, but it
           discards at most once per question by design, so a second tap left
           the non-answer KEPT and scored, skewing that category's risk, its
           pillar band and, on a distress-tagged question, the distress
           trigger itself. */
        choices={[{ label: 'I’m not sure', quiet: true }]}
        onChoose={answer}
        onRetry={answer}
        taRef={taRef}
        final={done ? (
          <>
            <div className="iv-final-ic" aria-hidden="true">{ICONS.report}</div>
            <h2>That's your diagnosis done</h2>
            <p>
              Ally has what it needs. Your report brings together your Founder
              DNA, the problem in your own words, and what your answers point to.
            </p>
            <div className="iv-loading" role="status">
              <span className="iv-spin" /> Building your report…
            </div>
          </>
        ) : null}
        heard={{
          subtitle: 'Your answers so far, grouped by the area of the business each question explored.',
          fallback: 'Other',
          footer: 'All of this goes into your report. Leave any time — every answer is saved and you pick up where you stopped.',
        }}
        /* Past answers get copy only (MessageActions in the shell), never
           edit. An answer here is not a chat message: submitAnswer scored it
           server-side and moved the session on. Re-sending old text would
           post it against the question now on screen, scoring an answer to
           one question as the answer to a different one. */
        composer={done ? null : (
          <InterviewComposer
            id="dg-answer"
            taRef={taRef}
            value={input}
            onChange={(v) => { setInput(v); writeDraft(DRAFT.DIAGNOSIS, v); }}
            onSend={answer}
            disabled={busy || done}
            placeholder="Type your answer — a real example helps most"
            voice={voice}
            /* Voice is free on every plan in diagnosis (only chat is
               plan-gated) -- no canUseVoiceInChat check here. */
            hint={busy ? 'Saving your answer…' : 'Voice answers are free on every plan'}
          />
        )}
      />

      {/* Asked once, the moment the diagnosis ends, and it holds the hand-off
          to the report interstitial so the dialog is not navigated out from
          under them.

          It does NOT ask about the report, and that distinction is the whole
          reason it sits here: this is the only moment the founder has just
          experienced the questions, which is what it asks about. Reported as
          "modal overlays report generation" -- true of the timing, but moving
          it after the report would change the subject to the report and lose
          the answer to the question actually being asked. What it can do is
          say plainly that the report is building behind it, so the founder is
          not left thinking the dialog is in the way of something. */}
      <FeedbackPrompt
        type={FEEDBACK.DIAGNOSIS}
        when={done}
        sessionId={sessionId}
        title="How was that diagnosis?"
        subtitle={'Your report is building now — this takes a few seconds. '
          + 'While it does: were those the right questions?'}
        onResolved={() => navigate('/app/thinking')}
      />
    </>
  );
}
