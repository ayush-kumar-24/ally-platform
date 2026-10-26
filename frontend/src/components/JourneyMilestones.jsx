/**
 * JourneyMilestones — Business Context -> Key Challenges -> Clarity Report.
 *
 * Presentation only. Every number and every state it shows is computed in
 * services/journey.js from what the API actually returned; this file decides
 * nothing and infers nothing, so there is no second place for the rail and the
 * reality behind it to drift apart.
 *
 * A milestone with no honest percentage shows words instead of a bar. That is
 * the point of the `percent === null` branch below, not an oversight: the
 * diagnosis engine stops when it has enough evidence, so "Key Challenges" has
 * no denominator and will never grow one.
 */

const STATUS_LABEL = { done: 'Complete', active: 'In progress', todo: 'Not started' };

export default function JourneyMilestones({ items, className = '' }) {
  if (!items?.length) return null;

  return (
    <ol className={`jm${className ? ` ${className}` : ''}`} aria-label="Your progress with Ally">
      {items.map((m) => (
        <li key={m.key} className={`jm-step is-${m.status}`}>
          <span className="jm-mark" aria-hidden="true">
            {m.status === 'done' ? (
              <svg viewBox="0 0 24 24"><path d="M20 6 9 17l-5-5" /></svg>
            ) : (
              <i className="jm-dot" />
            )}
          </span>
          <span className="jm-body">
            <span className="jm-label">
              {m.label}
              {/* The status is in the shape and the colour, which a screen
                  reader cannot see and a colourblind founder may not either. */}
              <span className="sr-only">{` — ${STATUS_LABEL[m.status] || ''}`}</span>
            </span>
            <span className="jm-detail">{m.detail}</span>
            {typeof m.percent === 'number' && (
              <span
                className="jm-bar"
                role="progressbar"
                aria-valuenow={m.percent}
                aria-valuemin={0}
                aria-valuemax={100}
                aria-label={`${m.label} progress`}
              >
                <i style={{ width: `${m.percent}%` }} />
              </span>
            )}
          </span>
        </li>
      ))}
    </ol>
  );
}
