import { Navigate, Outlet, useNavigate, useLocation } from 'react-router-dom';
import { useApp } from '../context/AppContext';
import { useEffect, useLayoutEffect } from 'react';
import { getAccessToken } from '../services/api';
import { resolveLandingPath } from '../services/journey';
import { getProfile } from '../services/profile';

const STEP_LABELS = {
  /* No count on sign-up itself: "1 / 14" before an email was even typed read
     as fourteen screens of work, and to a returning founder it was wrong. */
  '/guided/login': { stage: 'Sign up', step: null, pct: 0 },
  '/guided/welcome': { stage: 'Welcome', step: '2 / 14', pct: 14 },
  '/guided/expectation': { stage: 'How It Works', step: '3 / 14', pct: 21 },
  '/guided/ally-intro': { stage: 'Meet Ally', step: '3 / 14', pct: 21 },
  '/guided/profile': { stage: 'Building your profile', step: '3 / 14', pct: 21 },
  '/guided/tour': { stage: 'First impression', step: '4 / 14', pct: 29 },
  '/guided/summary': { stage: 'Founder summary', step: '5 / 14', pct: 36 },
  '/guided/validate': { stage: 'A quick check', step: '6 / 14', pct: 43 },
  '/guided/problem': { stage: 'The perceived problem', step: '7 / 14', pct: 50 },
  '/guided/recommend': { stage: 'Recommendation', step: '12 / 14', pct: 86 },
  '/guided/discovery': { stage: 'Discovery call', step: '13 / 14', pct: 93 },
  '/guided/success': { stage: 'All set', step: '14 / 14', pct: 100 },
};

export default function GuidedLayout() {
  const { exitGuided, setIsGuided } = useApp();
  const navigate = useNavigate();
  const location = useLocation();
  /* Read once, at mount, for the same reason the completion check below only
     runs once: it decides whether that check runs at all, and a value that
     changed underneath it afterwards would have nothing left to affect. */
  const reviewing = location.pathname === '/guided/profile'
    && new URLSearchParams(location.search).get('review') === '1';
  /* A founder rereading their answers is not on step 3 of signing up, so the
     header does not tell them they are. */
  const meta = reviewing
    ? { stage: 'Your answers', step: 'Review', pct: 100 }
    : (STEP_LABELS[location.pathname] || { stage: 'Getting Started', step: '1 / 14', pct: 7 });

  useEffect(() => {
    setIsGuided(true);
    return () => setIsGuided(false);
  }, [setIsGuided]);

  /**
   * A founder who already finished onboarding used to be forced through this
   * entire 14-step sequence again on every login -- nothing anywhere checked
   * whether they'd already done it. `profile_completed` only becomes true once
   * every required field (including the problem statement from the last guided
   * step) is filled, so by the time it flips, a founder who is still legitimately
   * on a guided page hasn't finished it yet -- this can only fire for someone
   * returning to /guided/* after already completing it.
   */
  useEffect(() => {
    if (!getAccessToken()) return undefined;
    /* ...unless they asked to come back and look. The profile page's
       completeness ring links here as /guided/profile?review=1 so a founder
       can reread what they told Ally and change any of it (see ProfileBuild's
       edit affordance). Without this exemption that link was a dead click for
       exactly the founders most likely to use it: the redirect below fires on
       mount and bounces a COMPLETED profile straight back to /app, which is
       the only state in which "review my answers" means anything at all. */
    if (reviewing) return undefined;
    let cancelled = false;
    getProfile()
      .then((p) => {
        if (cancelled || !p?.profile_completed) return;
        /* Same destination rule as sign-in: a founder who has finished
           onboarding goes wherever their journey actually is, which for
           anyone mid-diagnosis or holding a report is the dashboard. */
        resolveLandingPath().then((path) => {
          if (!cancelled) navigate(path, { replace: true });
        });
      })
      .catch(() => { /* not signed in, or offline -- let onboarding proceed as normal */ });
    return () => { cancelled = true; };
    // Runs once per mount of the guided shell, not on every step -- re-checking on
    // every pathname change would refetch the profile on each of the 10 clicks
    // through a normal first-time onboarding for no benefit.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  /* The ivory auth canvas, and which screens get it.
   *
   * /guided/login is deliberately NOT on this list any more. It used to be,
   * which meant the sign-in screen rendered ivory -- but only while this class
   * was actually on the body. It is added here, from a layout effect keyed on
   * the pathname, and removed again on every route change and unmount, so the
   * SAME sign-in screen could appear ivory or on the guided flow's dark green
   * depending on timing. Founders reported that as "a second, different login
   * screen", and reasonably: it is the only screen in the product that could
   * show up in two skins. It is the dark one now, always, whatever the body
   * class says, because it is no longer asked for here.
   *
   * useLayoutEffect, not useEffect: a passive effect runs AFTER paint, so the
   * browser could show one frame of the previous screen's theme before this
   * corrected it -- exactly the flicker between the two skins that made this
   * look like two screens. A layout effect runs before paint, so no frame can
   * ever carry the wrong theme.
   */
  useLayoutEffect(() => {
    if (location.pathname === '/guided/welcome') {
      document.body.classList.add('auth-active');
    } else {
      document.body.classList.remove('auth-active');
    }
    return () => document.body.classList.remove('auth-active');
  }, [location.pathname]);

  const handleBack = () => navigate(-1);
  const handleExit = () => { exitGuided(); navigate('/'); };

  /* The shell below was height:100vh + overflow:hidden, which pinned the guided
     flow to the viewport and left no page scroll at all. Any screen taller than
     the window -- the summary, with thirteen answers plus Ally's read -- had to
     grow its own inner scrollbar, so content below the fold was reachable only
     by scrolling inside a box. minHeight lets the page itself scroll. */

  /* Onboarding writes to the founder's row from the very first answer, so it
     needs a session before it starts -- not at the end. Without one, the dev
     auth fallback resolves every request to a placeholder founder that has no
     database row, so each write comes back 404: the founder answers thirteen
     questions, none of it saves, and the only symptom is being bounced to login
     at the /app boundary once RequireAuth finally checks. The login step is of
     course exempt. */
  if (location.pathname !== '/guided/login' && !getAccessToken()) {
    return <Navigate to="/guided/login" replace state={{ from: location.pathname }} />;
  }

  // The shell's sizing lives in .guided-shell (platform.css), including why
  // its overflow-x is `clip` rather than `hidden` and why the profile chat --
  // and only the profile chat -- is capped to the viewport there.
  return (
    <div className="guided-shell">
      <div id="guidedBg" style={{ display: 'block' }}>
        <div className="gb-orb o1" />
        <div className="gb-orb o2" />
        <div className="gb-orb o3" />
        <div className="gb-ray" />
        <div className="gb-particles">
          {[...Array(12)].map((_, i) => (
            <i key={i} style={{
              left: `${(i * 8.5) % 100}%`,
              animationDuration: `${6 + (i * 1.3) % 8}s`,
              animationDelay: `${(i * 0.7) % 5}s`,
              width: i % 3 === 0 ? '4px' : '3px',
              height: i % 3 === 0 ? '4px' : '3px',
            }} />
          ))}
        </div>
      </div>

      <nav className="guided-nav">
        <a className="gn-logo" href="/" onClick={e => { e.preventDefault(); handleExit(); }}>
          {/* The same lockup as the website's top-left corner -- mark, "GoXL
              Ally", "by GoXL Entrepreneurship" -- so a founder who clicks
              Sign up on goxlally.ai lands under the brand they just left. */}
          <img className="gn-brand-mark" src="/goxl-ally-logo.png" alt="" width="30" height="30" />
          <span className="gn-brand-text">
            <span className="gn-brand-name">GoXL <span>Ally</span></span>
            <span className="gn-brand-by">by GoXL Entrepreneurship</span>
          </span>
        </a>

        <div className="gn-center">
          <button className="gn-back" type="button" onClick={handleBack} aria-label="Go back" title="Go back">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <polyline points="15 18 9 12 15 6"/>
            </svg>
          </button>
          <span className="gn-stage">{meta.stage}</span>
          {meta.step && (
            <>
              <div className="gn-sep" />
              <span className="gn-step">{meta.step}</span>
              <div className="gn-track">
                <div className="gn-fill" style={{ width: `${meta.pct}%` }} />
              </div>
            </>
          )}
        </div>

        <button className="gn-exit" onClick={handleExit}>Exit</button>
      </nav>

      <main id="main-content" tabIndex={-1} className="view-wrap" style={{ position: 'relative', zIndex: 1, flex: 1, minHeight: 0 }}>
        <Outlet />
      </main>
    </div>
  );
}
