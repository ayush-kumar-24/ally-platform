import { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { useApp } from '../context/AppContext';
import {
  TOTAL_DIMENSIONS,
  dimensionLabel,
  getCurrentFounderDna,
  normalise,
  resumeOrStartFounderDna,
  submitFounderDnaAnswer,
} from '../services/founderDna';
import { useVoiceInput } from '../hooks/useVoiceInput';
import useAutoGrow from '../hooks/useAutoGrow';
import InterviewShell from '../components/interview/InterviewShell';
import InterviewComposer from '../components/interview/InterviewComposer';
import InterviewNotice from '../components/interview/InterviewNotice';
import { ICONS } from '../components/interview/icons';
import { track } from '../utils/track';

/* The identity half of the journey, asked before the business diagnosis.
   Deliberately mirrors DiagnosisChat's shape -- same transcript, same
   saved-as-you-go promise, same voice input -- so it reads as one continuous
   conversation with Ally rather than two different products. The differences
   are the ones that carry meaning:

     * a forced-choice question renders as buttons, not a textarea. The
       backend sends `format` and `options`; typing "Bracing with the team"
       by hand would be a worse answer to a question that is a pick-one.
     * progress counts DIMENSIONS understood, not questions answered. The
       count of questions is an implementation detail a founder has no
       reason to care about; "9 of 14 understood" is the thing that is
       actually happening.
     * the closing question is announced. The doc calls for a deliberately
       larger final question, and landing it without a beat of separation
       wastes it. */

const clock = (d) => (d ? new Date(d) : new Date()).toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' });

const DONE_LINE = "That's your Founder DNA mapped. Now — what do you think is actually going wrong?";

/** A question as a transcript message, with what the card needs to say about it. */
const asQuestion = (q, time = clock()) => ({
  role: 'ally', kind: 'question', time, text: q.text,
  area: q.dimension ? dimensionLabel(q.dimension) : null,
  // The doc asks for the journey to end on one deliberately bigger question.
  // Dropping it in unannounced reads as just another question and wastes the
  // moment it was written for.
  lead: q.isClosing ? 'One last one — and this is the one worth sitting with.' : null,
});

export default function FounderDnaChat() {
  const navigate = useNavigate();
  const { showToast } = useApp();
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState('');
  const taRef = useAutoGrow(input);
  const [question, setQuestion] = useState(null);
  const [resolved, setResolved] = useState([]);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [failed, setFailed] = useState(false);
  // Shown before the first question, and ONLY to a founder who hasn't
  // started -- someone resuming has already read it, and re-explaining the
  // process to a person nine answers deep reads as Ally having forgotten
  // the conversation. Set from the server's answered count on load, so it
  // survives a refresh mid-phase.
  const [showBrief, setShowBrief] = useState(false);
  // Toggles the completion screen back to the transcript. See the button
  // below for why this replaced a link to the Founder DNA page.
  const [reviewing, setReviewing] = useState(false);

  useEffect(() => {
    let cancelled = false;
    resumeOrStartFounderDna()
      .then((state) => {
        if (cancelled) return;
        setResolved(state.resolved);
        if (state.complete) {
          // Already finished on arrival -- pass straight through to the next
          // phase rather than showing a completion screen for something they
          // did days ago. `replace` so Back doesn't bounce them here again.
          // This is what lets the dashboard's single "Start Diagnosis" button
          // always point at this route: each phase forwards to the next once
          // done, so a founder lands on the first thing they still owe and
          // /diagnosis/start's 409 gates are never reached from the UI.
          navigate('/app/current-problem', { replace: true });
          return;
        }
        setQuestion(state.question);
        setShowBrief(state.answered === 0);
        // Nothing answered yet = the diagnosis is starting now, not resuming.
        if (state.answered === 0) track('diagnosis_start');
        const opening = state.answered > 0
          ? []
          : [{ role: 'ally', kind: 'note', time: clock(),
              text: "Right — let's start with you. There are no wrong answers here, and a specific story tells me far more than a polished one." }];
        // Rebuild what was already said. Without this a reload showed one
        // lone question in an empty transcript -- every earlier answer was
        // safe on the server but invisible, which reads as the conversation
        // having been thrown away. Each turn keeps its real answered_at
        // rather than "now", so the timestamps stay honest.
        const past = state.history.flatMap(h => [
          asQuestion({ text: h.questionText, dimension: h.dimension }, clock(h.answeredAt)),
          { role: 'me', kind: 'answer', time: clock(h.answeredAt), text: h.answerText },
        ]);
        setMessages([
          ...opening,
          ...past,
          ...(state.question?.text ? [asQuestion(state.question)] : []),
        ]);
      })
      .catch(() => {
        if (cancelled) return;
        setFailed(true);
        setMessages([{ role: 'ally', kind: 'error', time: clock(),
          text: "I couldn't start this just now. Please refresh to try again." }]);
      });
    return () => { cancelled = true; };
    // `navigate` is referenced for the already-complete pass-through above.
    // It is stable across renders in react-router v6, so listing it cannot
    // re-run this effect and re-start the phase.
  }, [navigate]);

  const answer = async (text) => {
    if (!text.trim() || busy || done) return;
    setMessages(prev => [...prev, { role: 'me', kind: 'answer', text, time: clock() }]);
    setInput('');
    setBusy(true);
    try {
      const state = normalise(await submitFounderDnaAnswer({
        questionId: question?.id, answer: text,
      }));
      setResolved(state.resolved);
      // Not an answer to what was asked -- Ally says so and the same question
      // stands. Handled before the advance branch because the server sends
      // that same question back as `question`, which would otherwise render
      // as Ally asking it twice in a row with no explanation.
      if (!state.accepted) {
        setMessages(prev => [...prev, {
          role: 'ally', kind: 'nudge', time: clock(),
          text: state.reprompt || "That didn't quite answer it — try again in your own words.",
        }]);
        return;
      }
      if (state.question?.text && !state.complete) {
        setQuestion(state.question);
        setMessages(prev => [...prev, asQuestion(state.question)]);
      } else {
        setDone(true);
        setQuestion(null);
        setMessages(prev => [...prev, { role: 'ally', kind: 'done', time: clock(), text: DONE_LINE }]);
      }
    } catch {
      // Same reconciliation as DiagnosisChat, for the same measured reason:
      // a client timeout here does not mean the server failed. The
      // dimension-resolution call can push this past the client's patience
      // while the answer saves fine, and telling a founder to resend an
      // answer that already landed gets them a 409 on the retry.
      try {
        const current = normalise(await getCurrentFounderDna());
        if (current.complete) {
          setDone(true);
          setQuestion(null);
          setMessages(prev => [...prev, { role: 'ally', kind: 'done', time: clock(), text: DONE_LINE }]);
          return;
        }
        if (current.question?.id && current.question.id !== question?.id) {
          setQuestion(current.question);
          setResolved(current.resolved);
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
    context: 'founder_dna',
    onTranscribed: (text) => setInput(prev => (prev ? `${prev} ${text}` : text)),
    onError: () => showToast('Could not access the microphone — check your browser permissions.'),
    inputRef: taRef,
  });

  const isChoice = question?.format === 'forced_choice' && Array.isArray(question.options);

  /* What's about to happen, before it happens. This is a ~40-minute
     commitment across two phases and a founder should be able to decide
     whether now is the moment -- previously the only warning was a single
     chat bubble that scrolls away, which is easy to start half-attentively
     and abandon at question nine. Reuses the guided flow's phase-card
     pattern (Expectation.jsx) so "here is the shape of this" looks the same
     wherever Ally says it.

     Note the times are honest about the WHOLE journey, not just this phase:
     Founder DNA is ~15 min, the business diagnosis after it is ~20. */
  if (showBrief && !failed) {
    return (
      <div className="fd-container">
        {/* Same dark hero + white-cards-on-cream language as the Founder DNA
            result page (styles/founder-dna.css). An earlier cut of this
            screen reused the guided flow's `.j-*` classes, which are written
            for that flow's dark stage -- on this light shell `.j-sub` is
            `#a7c0b4` on cream, so the intro paragraph came out unreadable
            and the phase cards lost their hierarchy entirely. */}
        <div className="fd-hero">
          <div className="fd-hero-content">
            <div className="fd-hero-kicker">Founder diagnosis</div>
            <h1 className="fd-hero-title">
              Here's how this <em>works</em>
            </h1>
            <p className="fd-hero-desc">
              Three short stretches and a report. Ally asks one question at a
              time, adapts to what you say, and stops as soon as it has what it
              needs — so the length depends on your answers.
            </p>
          </div>
        </div>

        <div className="fd-section-head">
          <h2 className="fd-section-title">What happens</h2>
        </div>

        <div className="fd-grid" style={{ gridTemplateColumns: '1fr' }}>
          {[
            {
              step: 'First · ~15 min',
              title: 'Ally gets to know you',
              desc: 'Around fifteen questions about how you decide, what drives you, where your energy goes, and how you handle pressure. Not a personality quiz — real situations from how you actually run this.',
            },
            {
              step: 'Then · ~5 min',
              title: 'You say what you think is wrong',
              desc: "In your own words, plus a few follow-ups. Ally quotes this back in your report — and then shows you whether the answers actually agree with it.",
            },
            {
              /* No estimate on this one, unlike the two above it. Those draw
                 from a fixed bank, so "around fifteen questions" is a count
                 that holds. This phase does not: the engine picks adaptively
                 and stops when its confidence threshold is met, so its length
                 is whatever the founder's own answers make it. A number here
                 is a promise the diagnosis never made. */
              step: 'Then',
              title: 'Ally examines the business',
              desc: "A structured diagnosis across revenue, market, product, team and operations — tracing symptoms back to what's actually causing them.",
            },
            {
              step: 'Finally',
              title: 'You get your report',
              desc: 'Your Founder DNA, your business health, the root cause Ally found, and the specific next steps that follow from it.',
            },
          ].map(({ step, title, desc }) => (
            <div className="fd-card" key={title}>
              <div className="fd-card-top">
                <div className="fd-card-info">
                  <div className="fd-card-title-wrap">
                    <h4 className="fd-card-title">{title}</h4>
                  </div>
                  <div className="fd-card-subtitle">{step}</div>
                </div>
              </div>
              <p className="fd-card-desc">{desc}</p>
            </div>
          ))}
        </div>

        <div className="fd-card" style={{ marginTop: 18 }}>
          <p className="fd-card-desc" style={{ margin: 0 }}>
            <strong style={{ color: 'var(--ink, #16241c)' }}>Two things worth knowing.</strong>{' '}
            Every answer saves as you go, so you can close this and pick it up
            exactly where you left off. And honest beats impressive every time —
            Ally is reading for patterns, not judging the answers.
          </p>
        </div>

        {/* Sticky, not inline: on a narrow viewport the cards push the CTA
            past the fold (measured at y=1089 in a 741px window), leaving the
            founder scrolling to find how to begin. Same intent as the guided
            flow's fixed bar, but sticky inside the scroll container so it
            cannot sit over the app's own chrome. */}
        <div
          style={{
            position: 'sticky', bottom: 0, display: 'flex', gap: 12,
            alignItems: 'center', flexWrap: 'wrap',
            padding: '18px 0 10px', marginTop: 10,
            background: 'linear-gradient(to bottom, transparent, var(--bg, #f7f5ef) 22%)',
          }}
        >
          <button type="button" className="btn btn-em" onClick={() => setShowBrief(false)}>
            I'm ready — let's start
          </button>
          <button type="button" className="btn btn-ghost" onClick={() => navigate('/app')}>
            Not right now
          </button>
        </div>
      </div>
    );
  }

  // `reviewing` deliberately falls through to the transcript below rather than
  // rendering a second copy of it here -- the messages are already in state,
  // and the read-only view is the same view with the composer suppressed.
  const allMapped = resolved.length >= TOTAL_DIMENSIONS;
  /* "Your Founder DNA is mapped" over "11 of 15 dimensions understood" says
     two different things, and the founder is left wondering what happened to
     the other four. They were asked about -- the interview only stops once
     every dimension has had its turn -- but an answer that stays general does
     not settle one, and the engine moves on rather than pressing. That is a
     deliberate choice and it should be said out loud, not left as an
     unexplained number. */
  const doneSummary = allMapped
    ? `All ${TOTAL_DIMENSIONS} dimensions understood.`
    : `${resolved.length} of ${TOTAL_DIMENSIONS} dimensions came through clearly. `
      + 'Ally asked about the rest too — your answers there stayed general, '
      + 'so it moved on rather than pressing. Nothing is missing that it needed.';

  if (done && !reviewing) {
    return (
      <InterviewNotice
        phase="founder-dna"
        complete
        icon={ICONS.dna}
        title={allMapped ? 'Your Founder DNA is mapped' : 'That is your Founder DNA'}
        actions={[
          { label: 'Continue', onClick: () => navigate('/app/current-problem') },
          /* Was "See my Founder DNA", linking to /app/founder-dna. That page
             renders the Founder DNA SECTION OF A DIAGNOSIS REPORT, and at this
             exact moment no report exists, so the button could only ever land
             on "isn't ready yet" -- bypassing the nav's own `needsReport` gate.
             What the founder actually has right now is what they just said, so
             that is what this offers. No new route and no new request -- the
             transcript is already in `messages`. */
          { label: 'Review my answers', quiet: true, onClick: () => setReviewing(true) },
        ]}
      >
        <p>{doneSummary}</p>
        <p>
          Next, tell Ally what you think the problem is — then it goes looking
          for what's actually causing it.
        </p>
      </InterviewNotice>
    );
  }

  return (
    <InterviewShell
      phase="founder-dna"
      label="Mapping your Founder DNA with Ally"
      messages={messages}
      busy={busy}
      complete={done}
      /* Dimensions understood, not questions answered -- the question count
         is an implementation detail; the dimensions are the actual thing
         being built, and they have a real total. */
      progress={{
        text: `${resolved.length} of ${TOTAL_DIMENSIONS} dimensions understood`,
        value: resolved.length,
        max: TOTAL_DIMENSIONS,
      }}
      /* A pick-one question gets buttons. Typing the option text by hand
         would be a worse answer and a worse experience. */
      choices={isChoice ? question.options.map(label => ({ label })) : null}
      onChoose={answer}
      onRetry={answer}
      taRef={taRef}
      expandTrail={reviewing}
      /* Reviewing a finished phase: the transcript is the point, and a live
         composer under it would invite an answer that submit_answer already
         refuses (the phase is complete -- it 409s). Navigation replaces it
         rather than sitting disabled next to it. */
      final={done ? (
        <>
          <div className="iv-final-ic" aria-hidden="true">{ICONS.dna}</div>
          <h2>That's what you told Ally</h2>
          <p>{doneSummary}</p>
          <div className="iv-notice-actions">
            <button type="button" className="iv-btn" onClick={() => navigate('/app/current-problem')}>
              Continue
            </button>
            <button type="button" className="iv-btn-quiet" onClick={() => setReviewing(false)}>
              Back
            </button>
          </div>
        </>
      ) : null}
      heard={{
        subtitle: 'Your answers so far, grouped by the part of your Founder DNA each one speaks to.',
        fallback: 'Other',
        footer: 'This becomes the Founder DNA section of your report.',
      }}
      composer={done ? null : (
        <InterviewComposer
          id="fdna-answer"
          taRef={taRef}
          value={input}
          onChange={setInput}
          onSend={answer}
          disabled={busy || failed}
          placeholder={
            failed ? 'Refresh to try again.'
              : isChoice ? 'Pick one above — or type if none of them fit.'
              : 'Take your time — the specific answer is the useful one.'
          }
          voice={voice}
          hint={busy ? 'Saving your answer…' : 'There are no wrong answers — a real story beats a polished one'}
        />
      )}
    />
  );
}
