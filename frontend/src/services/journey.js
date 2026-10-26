/**
 * services/journey.js — where a founder actually is, and what to show them.
 *
 * ONE SOURCE OF TRUTH, AND IT IS THE SERVER'S. `GET /dashboard/overview`
 * already computes the founder's journey state from the database (profile
 * completeness, in-progress sessions, reports) -- see
 * backend/app/api/v1/dashboard/service.py::_state. Nothing here re-derives
 * that; it only translates the answer into the three milestones the chat-first
 * workspace shows, and into the next place to send someone.
 *
 * WHY THAT MATTERS. The milestone rail is a progress claim, and a progress
 * claim a founder can catch out is worse than no rail at all. Every number
 * below comes from a real count the API returns -- the required-field tally
 * from `/profile/progress`, the answered count from the diagnosis session --
 * and where there is no honest number there is no number. The diagnosis
 * engine picks questions adaptively and stops when it has enough, so there is
 * no denominator to show against the answered count and none is invented.
 * (The guided Resume screen's hardcoded "64%" is the failure this avoids.)
 *
 * NOTHING HERE DECIDES ACCESS. RequireAuth, RequireProfile and the API's own
 * gates do that. A wrong answer here sends a founder to a screen that explains
 * itself; it never opens one that should have been shut.
 */

import { get } from './api';

/** The founder's journey state, as DashboardState names it on the server. */
export const STATE = {
  NEW: 'new',                                 // profile not finished
  PROFILE_DONE: 'profile_done',               // profile done, no diagnosis yet
  DIAGNOSIS_IN_PROGRESS: 'diagnosis_in_progress',
  REPORT_READY: 'report_ready',               // a first report exists
  RETURNING: 'returning',                     // a report plus prior history
};

/** Ally's journey home: onboarding, and the entry to the diagnosis. */
export const CHAT_FIRST_HOME = '/app/start';

/** The existing Founder's Compass dashboard. */
export const DASHBOARD_HOME = '/app';

/** The states in which a report exists. */
const HAS_REPORT = new Set([STATE.REPORT_READY, STATE.RETURNING]);

/**
 * How much of the profile's REQUIRED set is filled, 0-100, or null when the
 * answer isn't known.
 *
 * Required fields only, and deliberately: `/profile/progress` also counts
 * optional ones, so counting everything would show a founder 80% while the
 * diagnosis is still refused for a missing required answer.
 */
export function businessContextPercent(progress) {
  const total = progress?.required_total;
  const filled = progress?.required_filled;
  if (typeof total !== 'number' || typeof filled !== 'number' || total <= 0) return null;
  return Math.round((Math.min(filled, total) / total) * 100);
}

/**
 * What to say about a diagnosis that has begun but is not finished.
 *
 * A count when there is one, and only then -- "0 answered" and "Not started
 * yet" are different claims, and a session the server says is in progress is
 * not one nobody has started. With no count in hand it says so vaguely rather
 * than wrongly.
 */
function answeredDetail(answered) {
  if (typeof answered !== 'number' || answered <= 0) return 'Underway';
  return `${answered} question${answered === 1 ? '' : 's'} answered`;
}

/**
 * Business Context -> Key Challenges -> Clarity Report.
 *
 * `status` is one of 'todo' | 'active' | 'done'. `percent` is a number only
 * where one can be computed from real state; it is null everywhere else and
 * the rail renders words instead.
 *
 * @param {object}  input
 * @param {string}  input.state     DashboardState from /dashboard/overview
 * @param {object} [input.progress] /profile/progress, for the required tally
 * @param {number} [input.answered] answered count of the live diagnosis session
 */
export function milestones({ state, progress, answered } = {}) {
  const profileDone = Boolean(state) && state !== STATE.NEW;
  const reportReady = HAS_REPORT.has(state);
  const diagnosing = state === STATE.DIAGNOSIS_IN_PROGRESS;
  const pct = businessContextPercent(progress);

  return [
    {
      key: 'context',
      label: 'Business Context',
      status: profileDone ? 'done' : 'active',
      // Only while it is the live milestone: once it is done the percentage is
      // 100 by definition and the tick says so better than a number does.
      percent: profileDone ? null : pct,
      detail: profileDone
        ? 'Ally has what it needs about you'
        : (pct === null ? 'Telling Ally about your business' : `${pct}% of what Ally needs`),
    },
    {
      key: 'challenges',
      label: 'Key Challenges',
      status: reportReady ? 'done' : (profileDone ? 'active' : 'todo'),
      // No percentage, ever. The engine stops when it has enough, so there is
      // no total to divide by -- see the file note.
      percent: null,
      detail: reportReady
        ? 'Diagnosed'
        : !profileDone
          ? 'After your business context'
          : diagnosing
            ? answeredDetail(answered)
            : 'Not started yet',
    },
    {
      key: 'report',
      label: 'Clarity Report',
      status: reportReady ? 'done' : 'todo',
      percent: null,
      detail: reportReady ? 'Ready to read' : 'Once the diagnosis is complete',
    },
  ];
}

/**
 * Where a founder lands after signing in.
 *
 * THE RULE, AND WHY IT IS NOT SIMPLY "ALWAYS THE CONVERSATION":
 *
 *   nothing started yet  -> Ally's journey home. A founder who has not begun
 *                           needs Ally to explain itself and start them off;
 *                           a dashboard with nothing on it explains nothing.
 *   diagnosis underway   -> the dashboard, which carries the Resume
 *                           Diagnosis action. They have already met Ally. What
 *                           they need on the way back in is the rest of the
 *                           product plus an obvious way to pick the
 *                           assessment back up -- not to be dropped straight
 *                           into the questions they walked away from.
 *   report exists        -> the dashboard, which is what the report is for.
 *
 * PROFILE_DONE COUNTS AS NOT STARTED. The profile is finished but no
 * diagnosis session exists yet, so there is nothing to resume and nothing to
 * read: the journey home is still the useful destination.
 *
 * An unknown state falls back to the journey home rather than the dashboard.
 * It is the one destination that renders sensibly for every state -- it reads
 * the journey itself and offers whatever is actually next -- so a failed
 * lookup costs a founder one extra click, never an empty screen.
 */
export function landingPath(state) {
  if (state === STATE.DIAGNOSIS_IN_PROGRESS || HAS_REPORT.has(state)) return DASHBOARD_HOME;
  return CHAT_FIRST_HOME;
}

/**
 * The same answer, read from the server.
 *
 * `/dashboard/overview` is the authority on where a founder is -- it derives
 * the state from the database (profile completeness, live sessions, reports),
 * which is exactly what must NOT be inferred from a frontend flag. A failed
 * read returns the journey home for the reason given above.
 */
export async function resolveLandingPath() {
  const overview = await get('/dashboard/overview').catch(() => null);
  return landingPath(overview?.state ?? null);
}

/**
 * The one thing to offer next, by state. `to` is an existing route in every
 * case -- this introduces no screen of its own.
 *
 * `/app/founder-dna-journey` is the single entry point into the three
 * diagnosis phases, the same one PlatformLayout's "Adaptive diagnosis" uses:
 * each phase forwards to the next when it is already complete, so this never
 * has to know which of the three a founder is actually on.
 */
export function nextStep(state) {
  if (HAS_REPORT.has(state)) {
    return { label: 'Read your Clarity Report', to: '/app/report' };
  }
  if (state === STATE.DIAGNOSIS_IN_PROGRESS) {
    return { label: 'Continue your diagnosis', to: '/app/founder-dna-journey' };
  }
  if (state === STATE.PROFILE_DONE) {
    return { label: 'Start your diagnosis', to: '/app/founder-dna-journey' };
  }
  // STATE.NEW, or no state at all: the conversation on this page is the next
  // step, so there is nothing to send them away to.
  return null;
}

/**
 * Everything the chat-first home needs, in one call each, failing
 * independently.
 *
 * A founder with no diagnosis yet still has a profile, and the page has to
 * render for them -- so a failure on either side resolves to null and the
 * caller can tell "nothing yet" from "could not load".
 */
export async function loadJourney() {
  const [overview, progress] = await Promise.all([
    get('/dashboard/overview').catch(() => null),
    get('/profile/progress').catch(() => null),
  ]);
  return { overview, progress, state: overview?.state ?? null };
}
