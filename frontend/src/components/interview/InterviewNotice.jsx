/**
 * components/interview/InterviewNotice.jsx — a full-screen moment inside the
 * journey: a phase just finished, or the next one cannot start yet.
 *
 * These were three hand-rolled centred stacks (an emoji, an h2, a muted
 * paragraph, a button) with inline styles, sitting on the cream app
 * background while the conversation itself was dark -- so finishing a phase
 * felt like being dropped out of it. Same ground as the conversation now, with
 * the stepper on top so a finished phase visibly ticks over to the next one.
 */

import PhaseStepper from './PhaseStepper';

/**
 * @param {object} props
 * @param {string} props.phase                stepper position
 * @param {boolean} [props.complete]          tick the current step
 * @param {'done'|'blocked'} [props.tone]
 * @param {import('react').ReactNode} props.icon
 * @param {string} props.title
 * @param {import('react').ReactNode} props.children body copy
 * @param {Array<{label: string, onClick: Function, quiet?: boolean, disabled?: boolean}>} props.actions
 */
export default function InterviewNotice({ phase, complete = false, tone = 'done', icon, title, children, actions = [] }) {
  return (
    <div className={`iv iv-notice-wrap iv-${phase}`}>
      <div className="iv-main">
        <header className="iv-head">
          <PhaseStepper phase={phase} complete={complete} />
        </header>
        <div className="iv-notice-stage">
          <div className={`iv-notice ${tone}`} role="status">
            <div className="iv-notice-ic" aria-hidden="true">{icon}</div>
            <h2>{title}</h2>
            <div className="iv-notice-body">{children}</div>
            {actions.length > 0 && (
              <div className="iv-notice-actions">
                {actions.map(a => (
                  <button
                    key={a.label}
                    type="button"
                    className={a.quiet ? 'iv-btn-quiet' : 'iv-btn'}
                    disabled={a.disabled}
                    onClick={a.onClick}
                  >
                    {a.label}
                  </button>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
