import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useApp } from '../../context/AppContext';
import { businessContextPercent } from '../../services/journey';
import { getProgress } from '../../services/profile';

/**
 * Resume — "you are part-way through; carry on".
 *
 * THE NUMBERS USED TO BE INVENTED. This screen showed a 64% ring, "You're 64%
 * of the way to your Founder Report", and two cards reading "Founder DNA 64% /
 * Analyzing style" and "Business DNA 55% / Mapping dimensions" -- all four
 * hardcoded, shown to every founder regardless of how much they had actually
 * answered. A founder who had answered two questions was told they were nearly
 * two thirds done.
 *
 * Now there is one number and it is real: the share of the REQUIRED profile
 * fields that are filled, straight from `/profile/progress` -- the same tally
 * `/profile/validate` uses to decide whether the diagnosis may start, so the
 * two can only ever disagree about timing. Business DNA has no honest
 * percentage at all (the diagnosis engine asks adaptively and stops when it
 * has enough, so there is no denominator), so it is not claimed.
 *
 * While the figure is loading, or if it cannot be read, the ring and the
 * sentence are simply absent. A founder is never shown a number that is not
 * theirs.
 */
export default function Resume() {
  const navigate = useNavigate();
  const { user } = useApp();
  const [percent, setPercent] = useState(null);

  useEffect(() => {
    let cancelled = false;
    getProgress()
      .then((progress) => { if (!cancelled) setPercent(businessContextPercent(progress)); })
      .catch(() => { /* no number rather than a wrong one */ });
    return () => { cancelled = true; };
  }, []);

  // Was a hardcoded real person's name ("Ayush", presumably a team member's
  // test account) shown to every founder with no name yet -- the exact
  // fabricated-identity pattern already fixed everywhere else in guided/
  // (see Welcome.jsx's own note on this). 'there' is a neutral placeholder,
  // never someone else's actual name.
  const firstName = user?.name ? user.name.split(' ')[0] : 'there';

  /* The ring's circumference, so the arc matches the figure rather than being
     a dash offset someone typed once. r=57 -> 2*pi*57. */
  const CIRCUMFERENCE = 2 * Math.PI * 57;

  return (
    <section className="view j-stage active" id="v-resume">
      <div className="j-inner" style={{ maxWidth: '568px' }}>
        <div style={{ textAlign: 'center' }}>
          {percent !== null && (
            <div style={{ marginBottom: '24px', display: 'flex', justifyContent: 'center' }}>
              <div className="ring" style={{ width: '110px', height: '110px' }}>
                <svg viewBox="0 0 132 132">
                  <circle className="bg" cx="66" cy="66" r="57" />
                  <circle
                    className="fg"
                    cx="66"
                    cy="66"
                    r="57"
                    style={{
                      strokeDasharray: `${CIRCUMFERENCE}px`,
                      strokeDashoffset: `${CIRCUMFERENCE * (1 - percent / 100)}px`,
                    }}
                  />
                </svg>
                <div className="mid">
                  <div className="n" style={{ fontSize: '26px' }}>
                    {percent}<span style={{ fontSize: '12px', color: 'var(--emerald)' }}>%</span>
                  </div>
                </div>
              </div>
            </div>
          )}
          <h1 className="j-title">
            Welcome back, <em style={{ fontStyle: 'italic', color: 'var(--emerald-glow)' }}>{firstName}</em>.
          </h1>
          <p className="j-sub" style={{ marginBottom: '32px' }}>
            {percent === null
              ? "Let's finish what we started — everything you've told me is saved."
              : `Let's finish what we started. Your business context is ${percent}% complete.`}
          </p>
        </div>

        <div className="j-actions" style={{ marginTop: 0 }}>
          <button
            className="btn btn-em j-btn-lg"
            type="button"
            onClick={() => navigate('/guided/expectation')}
          >
            Continue assessment
            <svg viewBox="0 0 24 24"><path d="M5 12h14M13 6l6 6-6 6" /></svg>
          </button>
        </div>
      </div>
    </section>
  );
}
