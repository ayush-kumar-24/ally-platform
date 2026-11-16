/**
 * components/interview/InterviewShell.jsx — focus-mode layout for the three
 * diagnosis phases.
 *
 * The phase pages own the conversation (what to ask, how to resume, how to
 * recover from a timeout) and hand this the transcript. This owns how it
 * looks: the journey stepper and real progress at the top, the earlier
 * answers folded into a compact trail, the current question on its own card
 * with the wait shown as stages rather than a spinner, and the founder's
 * answers collected by area beside it.
 *
 * See turns.js for how the transcript is split into trail and card.
 */

import { useEffect, useState } from 'react';
import useAutoScroll from '../../hooks/useAutoScroll';
import Markdown from '../Markdown';
import MessageActions from '../MessageActions';
import PhaseStepper from './PhaseStepper';
import ThinkingSteps from './ThinkingSteps';
import HeardPanel from './HeardPanel';
import { KIND, groupHeard, kindOf, pairTrail, splitTurns } from './turns';

// Earlier Q&A pairs shown before "Show earlier answers". Enough to keep the
// thread of the conversation in view without burying the question under it.
const TRAIL_VISIBLE = 2;

const AllyMark = ({ className = 'iv-mark' }) => (
  <img className={className} src="/ally-logo-mark-on-dark.png" alt="" aria-hidden="true" />
);

/** One line under the question: an answer, a nudge, a notice. */
function Reply({ m }) {
  const k = kindOf(m);
  if (k === KIND.ANSWER) {
    return (
      <div className="iv-mine">
        <span className="iv-mine-lbl">You</span>
        <p>{m.text}</p>
      </div>
    );
  }
  if (k === KIND.NUDGE) {
    return (
      <div className="iv-nudge" role="note">
        <AllyMark className="iv-nudge-mark" />
        <div className="iv-nudge-body"><Markdown>{m.text}</Markdown></div>
      </div>
    );
  }
  if (k === KIND.ERROR) {
    return (
      <div className="iv-err" role="alert"><span>{m.text}</span></div>
    );
  }
  return <div className="iv-intro"><Markdown>{m.text}</Markdown></div>;
}

function Trail({ trail, expanded = false }) {
  const [all, setAll] = useState(false);
  const pairs = pairTrail(trail);
  if (!pairs.length) return null;
  const hidden = all || expanded ? 0 : Math.max(0, pairs.length - TRAIL_VISIBLE);
  const hiddenAnswers = pairs.slice(0, hidden).filter(p => p.question).length;

  return (
    <div className="iv-trail">
      {hidden > 0 && (
        <button type="button" className="iv-more" onClick={() => setAll(true)}>
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 15l6-6 6 6" /></svg>
          Show {hiddenAnswers} earlier {hiddenAnswers === 1 ? 'answer' : 'answers'}
        </button>
      )}
      {pairs.slice(hidden).map((p, i) => (
        <div key={hidden + i} className="iv-pair">
          {p.question && (
            <div className="iv-pq">
              {p.question.area && <span className="iv-pq-area">{p.question.area}</span>}
              <Markdown>{p.question.text}</Markdown>
            </div>
          )}
          {p.replies.map((r, j) => (
            kindOf(r) === KIND.ANSWER
              ? <div key={j} className="iv-pa">{r.text}<MessageActions text={r.text} what="your answer" /></div>
              : <div key={j} className={`iv-pn ${kindOf(r)}`}>{r.text}</div>
          ))}
        </div>
      ))}
    </div>
  );
}

/**
 * @param {object} props
 * @param {'founder-dna'|'current-problem'|'diagnosis'} props.phase
 * @param {string} props.label                 accessible name of the transcript
 * @param {Array} props.messages               see turns.js for the shape
 * @param {boolean} props.busy                 an answer is being processed
 * @param {{text: string, value?: number, max?: number}} props.progress
 * @param {string} [props.helper]              shown under an unanswered question
 * @param {Array<{label: string, quiet?: boolean}>} [props.choices]
 * @param {(text: string) => void} [props.onChoose]
 * @param {(text: string) => void} [props.onRetry] resend after "didn't save"
 * @param {import('react').ReactNode} [props.final] replaces the card when done
 * @param {boolean} [props.complete]           the phase itself is finished
 * @param {{subtitle: string, fallback?: string, footer?: string}} props.heard
 * @param {import('react').ReactNode} props.composer
 * @param {import('react').RefObject} [props.taRef] focused when a question lands
 * @param {boolean} [props.expandTrail]        show every earlier answer (review)
 */
export default function InterviewShell({
  phase, label, messages, busy, progress, helper, choices, onChoose, onRetry,
  final = null, complete = false, heard, composer, taRef, expandTrail = false,
}) {
  const [sheet, setSheet] = useState(false);
  const { trail, intro, question, thread } = splitTurns(messages);
  const heardTotal = groupHeard(messages, { fallback: heard.fallback })
    .reduce((n, g) => n + g.items.length, 0);

  /* With an anchor, a question taller than the window stops at the top of
     the screen instead of being scrolled past to reach the composer. */
  const scrollRef = useAutoScroll([messages, busy, final], { anchor: '.iv-card' });

  /* Put the cursor back in the answer box when a new question lands, so a
     keyboard user never has to go and find it. Fine pointers only: on a phone
     this would throw the keyboard up over the question they have not read. */
  const qText = question?.text;
  useEffect(() => {
    if (busy || !qText || !taRef?.current) return;
    if (typeof window !== 'undefined' && window.matchMedia?.('(pointer: fine)').matches) {
      taRef.current.focus({ preventScroll: true });
    }
  }, [qText, busy, taRef]);

  // Close the sheet on Escape, the way every other sheet in the app closes.
  useEffect(() => {
    if (!sheet) return undefined;
    const onKey = (e) => { if (e.key === 'Escape') setSheet(false); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [sheet]);

  const last = thread[thread.length - 1];
  const prev = thread[thread.length - 2];
  // "Send it again" only for a failed save of an answer that is still the
  // newest thing on the card -- never for a start failure. `retry` is set by the page, and only where resending is safe: a save
  // that failed outright. An answer that DID land (the server moved on but
  // sent no question back) must never be offered for resending -- it would
  // be scored a second time against whatever question is current.
  const retryText = !busy && question && last?.retry && kindOf(prev) === KIND.ANSWER
    ? prev.text : null;
  const awaiting = question && !busy && !final
    && (thread.length === 0 || kindOf(last) !== KIND.ANSWER);
  const pct = progress?.max ? Math.min(100, Math.round((progress.value / progress.max) * 100)) : null;

  return (
    <div className={`iv iv-${phase}`}>
      <div className="iv-main">
        <header className="iv-head">
          <PhaseStepper phase={phase} complete={complete} />
          <div className="iv-meta">
            {pct != null && (
              <span className="iv-meter" aria-hidden="true"><span style={{ width: `${pct}%` }} /></span>
            )}
            <span className="iv-progress" aria-live="polite">{progress?.text}</span>
            <span className="iv-saved">
              <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.5l4.2 4.2L19 7" /></svg>
              Saved as you go
            </span>
            <button
              type="button"
              className="iv-heard-btn"
              aria-expanded={sheet}
              aria-controls="iv-heard"
              onClick={() => setSheet(true)}
            >
              Your answers
              <span className="iv-heard-n">{heardTotal}</span>
            </button>
          </div>
        </header>

        {/* role="log" is a polite live region: each new card is announced as
            it lands, and the card itself is deliberately not a second one. */}
        <div className="iv-scroll" ref={scrollRef} role="log" aria-label={label}>
          <div className="iv-col">
            <Trail
              trail={final ? messages.filter(m => kindOf(m) !== KIND.DONE) : trail}
              expanded={expandTrail}
            />

            {final ? (
              <section className="iv-card iv-final">{final}</section>
            ) : (
              /* Keyed on the question so each new one re-mounts and plays
                 the entry animation -- the visible "next question" beat. */
              <section key={question?.text || 'none'} className={`iv-card${busy ? ' is-busy' : ''}`}>
                <div className="iv-card-top">
                  <AllyMark />
                  {question?.area && <span className="iv-area">{question.area}</span>}
                  {question?.lead && <span className="iv-lead">{question.lead}</span>}
                </div>

                {intro.map((m, i) => <div key={i} className="iv-intro"><Markdown>{m.text}</Markdown></div>)}

                {question ? (
                  <>
                    <h2 className="sr-only">Ally asks</h2>
                    <div className="iv-q"><Markdown>{question.text}</Markdown></div>
                    {helper && thread.length === 0 && !busy && <p className="iv-helper">{helper}</p>}
                    <MessageActions text={question.text} what="Ally's question" />
                  </>
                ) : null}

                {(question ? thread : thread.slice(0, -1)).map((m, i) => (
                  <Reply key={i} m={m} />
                ))}
                {/* No question at all (start failed, being redirected):
                    whatever Ally said last IS the headline. */}
                {!question && last && (
                  kindOf(last) === KIND.ERROR
                    ? (
                      <div className="iv-err iv-err-big" role="alert">
                        <span>{last.text}</span>
                        <button type="button" className="iv-err-btn" onClick={() => window.location.reload()}>
                          Refresh
                        </button>
                      </div>
                    )
                    : <div className="iv-q"><Markdown>{last.text}</Markdown></div>
                )}
                {!question && !last && (
                  <div className="iv-loading" role="status">
                    <span className="iv-spin" /> Getting your next question…
                  </div>
                )}
                {retryText && (
                  <button type="button" className="iv-err-btn iv-retry" onClick={() => onRetry?.(retryText)}>
                    Send it again
                  </button>
                )}

                {busy && <ThinkingSteps phase={phase} />}

                {awaiting && choices?.length > 0 && (
                  <div className="iv-choices" role="group" aria-label="Quick answers">
                    {choices.map(c => (
                      <button
                        key={c.label}
                        type="button"
                        className={`iv-choice${c.quiet ? ' quiet' : ''}`}
                        onClick={() => onChoose?.(c.label)}
                      >
                        {c.label}
                      </button>
                    ))}
                  </div>
                )}
              </section>
            )}
          </div>
        </div>

        {composer}
      </div>

      <HeardPanel
        messages={messages}
        open={sheet}
        onClose={() => setSheet(false)}
        subtitle={heard.subtitle}
        fallback={heard.fallback}
        footer={heard.footer}
      />
    </div>
  );
}
