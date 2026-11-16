/**
 * components/interview/PhaseStepper.jsx — where the founder is in the journey.
 *
 * The diagnosis is three conversations and a report, each on its own route,
 * and nothing on screen used to say so: the header read "Business DNA / Your
 * diagnosis" on the third phase and "Founder first" on the first, so a founder
 * fifteen answers in had no way to tell whether they were nearly done or
 * barely started. This is the one place that says it, on every phase.
 *
 * Steps are the journey's real order (FounderDnaChat forwards to
 * CurrentProblemChat, which forwards to DiagnosisChat, which hands off to the
 * report), so "done" here is never a guess: reaching a phase means the ones
 * before it are complete -- each page forwards past a finished phase on load.
 */

import { JOURNEY } from './journey';

const Check = () => (
  <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.5l4.2 4.2L19 7" /></svg>
);

/**
 * @param {object} props
 * @param {string} props.phase key from JOURNEY
 * @param {boolean} [props.complete] the current phase is finished too
 */
export default function PhaseStepper({ phase, complete = false }) {
  const at = Math.max(0, JOURNEY.findIndex(s => s.key === phase));
  return (
    <ol className="iv-steps" aria-label={`Step ${at + 1} of ${JOURNEY.length}: ${JOURNEY[at].label}`}>
      {JOURNEY.map((s, i) => {
        const state = i < at || (i === at && complete) ? 'done' : i === at ? 'now' : 'next';
        return (
          <li key={s.key} className={`iv-step ${state}${i === at ? ' here' : ''}`} aria-current={i === at ? 'step' : undefined}>
            <span className="iv-step-dot" aria-hidden="true">
              {state === 'done' ? <Check /> : i + 1}
            </span>
            <span className="iv-step-lbl">{s.label}</span>
            <span className="sr-only">
              {state === 'done' ? ' (done)' : state === 'now' ? ' (you are here)' : ''}
            </span>
          </li>
        );
      })}
    </ol>
  );
}
