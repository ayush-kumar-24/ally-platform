/**
 * components/interview/ThinkingSteps.jsx — what Ally is doing while the
 * founder waits.
 *
 * Every answer takes a round-trip that runs an LLM classification and a
 * confidence recompute -- routinely 12-15s, observed past 20s. That used to be
 * one line, "Ally is thinking", for the whole wait, which reads as a hang by
 * the eighth second. These are the stages the server actually goes through,
 * in order, so the screen keeps moving without claiming anything that is not
 * happening. The timings only pace the wording; nothing here pretends to know
 * when the server will answer, and the last line is honest about a long one.
 */

import { useEffect, useState } from 'react';

const STEPS = {
  'founder-dna': [
    'Reading your answer',
    'Placing it in your Founder DNA',
    'Choosing what to ask next',
  ],
  'current-problem': [
    'Reading your answer',
    'Noting it in your own words',
    'Choosing the next follow-up',
  ],
  diagnosis: [
    'Reading your answer',
    'Weighing it against what you have said so far',
    'Choosing the next question',
  ],
};

// When each step starts (ms). The fourth is the "still here" line.
const AT = [0, 2600, 6500, 15000];
const SLOW = 'Still on it — a detailed answer takes a little longer to read.';

export default function ThinkingSteps({ phase }) {
  const steps = STEPS[phase] ?? STEPS.diagnosis;
  const [at, setAt] = useState(0);

  useEffect(() => {
    const timers = AT.slice(1).map((ms, i) => setTimeout(() => setAt(i + 1), ms));
    return () => timers.forEach(clearTimeout);
  }, []);

  const shown = steps.slice(0, Math.min(at, steps.length - 1) + 1);
  const current = at >= steps.length ? SLOW : steps[at];

  return (
    <div className="iv-think">
      <ol className="iv-think-steps" aria-hidden="true">
        {shown.map((s, i) => {
          const live = i === shown.length - 1;
          return (
            <li key={s} className={live ? 'live' : 'past'}>
              <span className="iv-think-ic">
                {live ? <span className="iv-spin" /> : (
                  <svg viewBox="0 0 24 24"><path d="M5 12.5l4.2 4.2L19 7" /></svg>
                )}
              </span>
              {s}
            </li>
          );
        })}
      </ol>
      {at >= steps.length && <p className="iv-think-slow" aria-hidden="true">{SLOW}</p>}
      {/* One announcement per stage, not a re-read of the whole list. */}
      <span className="sr-only" role="status" aria-live="polite">{current}</span>
    </div>
  );
}
