import { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { useApp } from '../context/AppContext';
import {
  getCurrentProblem,
  normalise,
  resumeOrStartCurrentProblem,
  submitCurrentProblemAnswer,
} from '../services/currentProblem';
import { useVoiceInput } from '../hooks/useVoiceInput';
import useAutoGrow from '../hooks/useAutoGrow';
import InterviewShell from '../components/interview/InterviewShell';
import InterviewComposer from '../components/interview/InterviewComposer';
import InterviewNotice from '../components/interview/InterviewNotice';
import { ICONS } from '../components/interview/icons';

/* The bridge between Founder DNA and the business diagnosis: the founder
   says, in their own words, what they think is wrong — then answers three
   stage-specific probes.

   Mirrors FounderDnaChat's shape (same transcript, same saved-as-you-go
   promise, same voice input) so the journey reads as one conversation. The
   differences are deliberate:

     * no intro brief. FounderDnaChat already explained the whole journey,
       and re-explaining it to someone fifteen answers deep reads as Ally
       having forgotten the conversation.
     * progress is a real "2 of 4". This phase has a fixed length, so unlike
       Founder DNA an honest count exists and withholding it would be
       needlessly vague.
     * the opening question is announced. It is the one answer the report
       quotes back verbatim, and a founder who dashes it off in five words
       has weakened their own report without knowing it. */

const clock = (d) => (d ? new Date(d) : new Date()).toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' });

const DONE_LINE = "That's what I needed. Now let's trace it back to what's actually causing it.";

/* The opening question is the one answer the report quotes back verbatim;
   the rest are stage-specific probes. Shown as the question's area, so the
   founder can see which is which -- and the side panel groups them the same
   way. */
const SYMPTOM_AREA = 'In your words';
const PROBE_AREA = 'Follow-ups';

/** A question as a transcript message, with what the card needs to say about it. */
const asQuestion = (q, time = clock()) => ({
  role: 'ally', kind: 'question', time, text: q.text,
  area: q.isSymptom ? SYMPTOM_AREA : PROBE_AREA,
  // Saying so before they answer is what gets a real sentence instead of
  // four words -- and the report is only as good as this.
  lead: q.isSymptom ? "Take this one slowly — I'll quote it back in your report." : null,
});

export default function CurrentProblemChat() {
  const navigate = useNavigate();
  const { showToast } = useApp();
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState('');
  const taRef = useAutoGrow(input);
  const [question, setQuestion] = useState(null);
  const [progress, setProgress] = useState({ answered: 0, total: 0 });
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    resumeOrStartCurrentProblem()
      .then((state) => {
        if (cancelled) return;
        setProgress({ answered: state.answered, total: state.total });
        if (state.complete) {
          // Already finished on arrival -- pass straight through, same
          // reasoning as FounderDnaChat's: this route is on the path every
          // "Start Diagnosis" button takes, so a founder who has done the
          // phase must never see a completion screen for it again.
          navigate('/app/diagnosis', { replace: true });
          return;
        }
        setQuestion(state.question);
        const opening = state.answered > 0
          ? []
          // "Now the business itself" belonged to the phase AFTER this one.
          // This phase captures the problem in the founder's own words; the
          // business is examined in the diagnosis, as this page's own footer
          // hint says. The opening was announcing the wrong thing, one step
          // ahead of the question directly beneath it.
          : [{ role: 'ally', kind: 'note', time: clock(),
              text: "Good — I've got a clear read on you. Now the problem itself." }];
        // Rebuild what was already said, so a reload doesn't render one lone
        // question in an empty transcript. Real answered_at timestamps, not
        // "now", so the history stays honest.
        const past = state.history.flatMap(h => [
          { ...asQuestion({ text: h.questionText, isSymptom: h.isSymptom }, clock(h.answeredAt)), lead: null },
          { role: 'me', kind: 'answer', time: clock(h.answeredAt), text: h.answerText },
        ]);
        setMessages([
          ...opening,
          ...past,
          ...(state.question?.text ? [asQuestion(state.question)] : []),
        ]);
      })
      .catch((err) => {
        if (cancelled) return;
        setFailed(true);
        // A 409 here means the Founder DNA phase isn't finished -- a routing
        // problem, not a server fault, and "please refresh" would loop them
        // forever on a page that cannot work yet.
        //
        // `err.status`, not `err.response.status`: services/api.js normalises
        // every failure into an ApiError carrying {status, detail, code} and
        // deliberately keeps axios internals away from callers, so
        // `err.response` is always undefined here. This read therefore never
        // matched, and the redirect below was dead code -- a founder who had
        // not finished Founder DNA got the "please refresh" dead end anyway,
        // which is exactly what this branch existed to prevent.
        const needsDna = err?.status === 409 || err?.code === 'FounderDnaNotCompleteError';
        setMessages([{ role: 'ally', kind: needsDna ? 'note' : 'error', time: clock(),
          text: needsDna
            ? "Let's finish getting to know you first — I'll take you back."
            : "I couldn't start this just now. Please refresh to try again." }]);
        if (needsDna) setTimeout(() => navigate('/app/founder-dna-journey', { replace: true }), 1800);
      });
    return () => { cancelled = true; };
    // `navigate` is stable across renders in react-router v6, so listing it
    // cannot re-run this effect and re-start the phase.
  }, [navigate]);

  const answer = async (text) => {
    if (!text.trim() || busy || done) return;
    setMessages(prev => [...prev, { role: 'me', kind: 'answer', text, time: clock() }]);
    setInput('');
    setBusy(true);
    try {
      const state = normalise(await submitCurrentProblemAnswer({
        questionId: question?.id, answer: text,
      }));
      setProgress(p => ({ answered: state.answered, total: state.total || p.total }));
      if (state.question?.text && !state.complete) {
        setQuestion(state.question);
        setMessages(prev => [...prev, asQuestion(state.question)]);
      } else {
        setDone(true);
        setQuestion(null);
        setMessages(prev => [...prev, { role: 'ally', kind: 'done', time: clock(), text: DONE_LINE }]);
      }
    } catch {
      // Same reconciliation as FounderDnaChat/DiagnosisChat: a client-side
      // failure does not prove the server failed, and telling a founder to
      // resend an answer that already landed earns them a 409 on the retry.
      try {
        const current = normalise(await getCurrentProblem());
        if (current.complete) {
          setDone(true);
          setQuestion(null);
          setMessages(prev => [...prev, { role: 'ally', kind: 'done', time: clock(), text: DONE_LINE }]);
          return;
        }
        if (current.question?.id && current.question.id !== question?.id) {
          setQuestion(current.question);
          setProgress({ answered: current.answered, total: current.total });
          setMessages(prev => [...prev, asQuestion(current.question)]);
          return;
        }
      } catch {
        // Reconciliation itself failed -- fall through to the honest message.
      }
      setMessages(prev => [...prev, {
        role: 'ally', kind: 'error', retry: true, time: clock(),
        text: "That didn't save. Your answer wasn't lost — try sending it again.",
      }]);
    } finally {
      setBusy(false);
    }
  };

  const voice = useVoiceInput({
    context: 'current_problem',
    onTranscribed: (text) => setInput(prev => (prev ? `${prev} ${text}` : text)),
    onError: () => showToast('Could not access the microphone — check your browser permissions.'),
    inputRef: taRef,
  });

  if (done) {
    return (
      <InterviewNotice
        phase="current-problem"
        complete
        icon={ICONS.target}
        title="Got it — that's the problem as you see it"
        actions={[{ label: 'Continue to diagnosis', onClick: () => navigate('/app/diagnosis') }]}
      >
        <p>
          Next, Ally works through the business itself and traces this back to
          what's actually causing it. Your report will show both — what you
          said, and what the answers point to.
        </p>
      </InterviewNotice>
    );
  }

  return (
    <InterviewShell
      phase="current-problem"
      label="Describing your current problem to Ally"
      messages={messages}
      busy={busy}
      /* A real count, unlike the other two phases' adaptive length -- this
         phase is a fixed handful of questions, so any vagueness here would be
         invented rather than honest. */
      progress={progress.total
        ? {
          text: `Question ${Math.min(progress.answered + 1, progress.total)} of ${progress.total}`,
          value: progress.answered,
          max: progress.total,
        }
        : { text: 'Getting started' }}
      onRetry={answer}
      taRef={taRef}
      heard={{
        subtitle: "The problem as you've described it so far.",
        fallback: SYMPTOM_AREA,
        footer: 'Your report quotes your first answer back to you — then shows whether the evidence agrees with it.',
      }}
      composer={(
        <InterviewComposer
          id="cp-answer"
          taRef={taRef}
          value={input}
          onChange={setInput}
          onSend={answer}
          disabled={busy || failed}
          placeholder={
            failed ? 'Refresh to try again.'
              : question?.isSymptom
                ? "In your own words — don't polish it."
                : 'The specific example is the useful one.'
          }
          voice={voice}
          hint={busy ? 'Saving your answer…' : 'Then Ally examines the business itself'}
        />
      )}
    />
  );
}
