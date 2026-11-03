/**
 * services/founderScope.js — everything about ONE founder that this tab is
 * holding, and the single function that lets go of it.
 *
 * WHY THIS EXISTS. Signing out used to be two different acts depending on how
 * it happened. The Sign Out button called `logout()`, which cleared the tokens,
 * `ally_founder` and the plan-name cache. An expired session took App.jsx's
 * `onAuthFailure` path, which cleared the tokens and `ally_founder` and nothing
 * else. Neither cleared three further founder-scoped things, and both finish
 * with an SPA `navigate()` -- no page reload -- so module-level state survives
 * into whoever signs in next in that tab:
 *
 *   - the profile-complete verdict (services/onboarding.js). THE SHARP ONE:
 *     RequireProfile gates on it, so a founder with an unfinished profile was
 *     waved straight past onboarding on the PREVIOUS founder's cached
 *     `valid: true`. A stale gate decision, not merely a stale label.
 *   - the discovery-call quote (hooks/useCallAccess.js) -- the previous
 *     founder's price and remaining allowance, shown as the new one's.
 *   - the half-written composer drafts (services/drafts.js) -- one founder's
 *     unsent paragraph appearing in another's composer.
 *   - the re-consent snooze -- "I'll read them first" from one founder
 *     silencing the policy prompt for the next.
 *
 * Both `forgetProfileComplete()` and `refreshCallAccess()` already existed for
 * exactly this. Nothing called them on the way out.
 *
 * So: ONE function, called by BOTH paths, and the only place that has to know
 * the full list. Anything added later that caches something founder-shaped
 * belongs here too -- that is the whole point of it being a list in one file
 * rather than a habit spread across two sign-out handlers.
 *
 * NOT CLEARED HERE, deliberately:
 *
 *   `ally.pending_consent` is a consent the founder gave that has not reached
 *   the server yet. Dropping it on sign-out would destroy the record of a
 *   statement they actually made. It was mis-attributable -- it is captured on
 *   the login screen before anyone is authenticated, and was flushed by
 *   whoever signed in next -- and that is fixed where it belongs, by stamping
 *   it with the email that gave it (services/consents.js), not by throwing it
 *   away.
 *
 *   Cookie and device preferences (`ally_cookie_consent`, `ally_sb_collapsed`,
 *   sidebar/history layout) describe the BROWSER, not the founder. They
 *   outlive a sign-out on purpose.
 *
 * Every storage access is wrapped: localStorage and sessionStorage throw
 * outright in Safari's Lock Mode and wherever site data is blocked, and a
 * sign-out that raises would leave a founder stuck inside a session they asked
 * to leave -- far worse than a cache that outlives it.
 */

import { forgetProfileComplete } from './onboarding';
import { clearAllDrafts } from './drafts';
import { refreshCallAccess } from '../hooks/useCallAccess';
import { refreshPlanName } from '../hooks/usePlanName';

/** The founder identity cache used for first paint (see AppContext). */
const FOUNDER_KEY = 'ally_founder';

/* Session-scoped on purpose: localStorage would mean "later" silently became
   "never" on that device. Lives here, with the clearing, rather than in
   ReconsentGate -- which imports it from here -- so that this module can be
   pulled into the sign-out path without dragging a React component, a modal
   and AppContext along with it. */
export const RECONSENT_SNOOZE_KEY = 'ally.reconsent_snoozed';

/**
 * Forget everything this tab knows about the founder who was signed in.
 *
 * Tokens are NOT cleared here -- `clearTokens()` in services/api.js owns those,
 * including the cross-tab refresh lock, and both callers already do it. This is
 * the rest: the caches and the per-founder scraps that a page reload would have
 * taken care of and an SPA navigation does not.
 *
 * Never throws.
 */
export function clearFounderScopedState() {
  try {
    localStorage.removeItem(FOUNDER_KEY);
  } catch { /* storage blocked; nothing to remove from */ }

  try {
    sessionStorage.removeItem(RECONSENT_SNOOZE_KEY);
  } catch { /* as above */ }

  clearAllDrafts();

  // Module state, not storage, so clearing localStorage above does not touch
  // these. Each is a plain assignment behind a named function; none can throw.
  forgetProfileComplete();
  refreshCallAccess();
  refreshPlanName();
}
