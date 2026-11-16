/**
 * components/interview/HeardPanel.jsx — "What Ally has heard".
 *
 * Replaces LiveKnowledgeGraph. That panel was a fixed SVG: the same five nodes
 * and edges for every founder, with their last three answers squeezed onto it
 * at 22 characters ("Festival season, I as…") and labels that overlapped once
 * the second answer landed. It looked like analysis and showed none.
 *
 * This shows only what is true: the founder's own accepted answers, grouped by
 * the area each question explored (the diagnosis category, the Founder DNA
 * dimension). That is both reassurance that nothing was lost and a real map of
 * the ground covered -- which, for a diagnosis with no fixed length, is the
 * honest substitute for "question 12 of N".
 *
 * Beside the conversation on a wide screen; a bottom sheet on a narrow one,
 * opened from the header, so it never pushes the question off the screen.
 */

import { groupHeard } from './turns';

export default function HeardPanel({ messages, open, onClose, subtitle, fallback, footer }) {
  const groups = groupHeard(messages, { fallback });
  const total = groups.reduce((n, g) => n + g.items.length, 0);

  return (
    <>
      {/* The sheet's backdrop. Narrow screens only -- CSS hides it elsewhere. */}
      {open && <button type="button" className="iv-scrim" aria-label="Close your answers" onClick={onClose} />}
      <aside
        id="iv-heard"
        className={`iv-aside${open ? ' open' : ''}`}
        aria-label="What Ally has heard"
      >
        <div className="iv-aside-head">
          <h3>What Ally has heard</h3>
          <button type="button" className="iv-aside-x" aria-label="Close" onClick={onClose}>
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18" /></svg>
          </button>
        </div>
        <p className="iv-aside-sub">{subtitle}</p>

        {total === 0 ? (
          <div className="iv-aside-empty">
            <span className="iv-empty-dot" aria-hidden="true" />
            Nothing yet — your answers collect here as you go, grouped by area.
          </div>
        ) : (
          <div className="iv-groups">
            {groups.map((g, i) => (
              /* The newest area opens; the rest fold to a count so a long
                 diagnosis stays scannable. `key` on the label keeps a group's
                 open/closed state when a new answer lands in it. */
              <details key={g.label} className="iv-group" open={i === groups.length - 1}>
                <summary>
                  <span className="iv-group-lbl">{g.label}</span>
                  <span className="iv-group-n">{g.items.length}</span>
                </summary>
                <ul>
                  {g.items.map((it, j) => (
                    <li key={j}>
                      <span className="iv-heard-q">{it.question}</span>
                      <span className="iv-heard-a">{it.answer}</span>
                    </li>
                  ))}
                </ul>
              </details>
            ))}
          </div>
        )}

        {footer && <p className="iv-aside-foot">{footer}</p>}
      </aside>
    </>
  );
}
