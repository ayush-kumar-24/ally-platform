/**
 * The stubbed API these E2E tests run against.
 *
 * READ THIS BEFORE TRUSTING A GREEN RUN. Every request the app makes to
 * `/api/v1/**` is intercepted at the network layer and answered from the table
 * below. No backend is started, no database is touched, and nothing here
 * proves that the server persists anything. What these tests DO prove is the
 * half that unit tests cannot reach: that the real routes mount, the real
 * components render, the real services fire the calls they claim to, and the
 * journey state the server returns lands a founder on the right screen.
 *
 * Server-side behaviour -- that an answer is stored, that a session resumes
 * from the database, that exactly one conversation row exists afterwards --
 * belongs to the backend suite (`backend/tests/`), which runs against a real
 * PostgreSQL in Backend CI. Do not read a pass here as a statement about it.
 *
 * WHY A TABLE RATHER THAN PER-TEST MOCKS. The journey is decided by
 * `GET /dashboard/overview`, and nearly every screen reads several other
 * endpoints on mount. Stubbing them one test at a time produced tests that
 * passed for the wrong reason -- a screen rendering its error state while the
 * assertion only checked the URL. One table per journey state, shared by every
 * test, means a missing endpoint shows up as a visibly broken page.
 *
 * AN UNLISTED PATH IS ANSWERED `{}`, NOT LEFT TO FAIL. A 404 for an endpoint a
 * test does not care about would put the app into an error state and the
 * failure would be reported against whatever the test was actually checking.
 * A path mapped to `null` is answered 404 on purpose -- that is how
 * "no diagnosis session exists" is expressed, because `/diagnosis/current`
 * genuinely 404s in that case and the app's handling of it is under test.
 */

/** The five journey states `GET /dashboard/overview` can return. */
export const STATES = {
  NEW: 'new',
  PROFILE_DONE: 'profile_done',
  DIAGNOSIS_IN_PROGRESS: 'diagnosis_in_progress',
  REPORT_READY: 'report_ready',
  RETURNING: 'returning',
};

const PROFILE = (done) => ({
  founder_id: 1,
  full_name: 'Priya Raman',
  email: 'priya@example.com',
  profile_completed: done,
  plan_type: 'free',
  stage_name: done ? 'Early Traction' : null,
  building_summary: done ? 'Threadline' : null,
  problem_statement: done ? 'Weavers sell through middlemen.' : null,
});

/**
 * The response table for one journey state.
 *
 * @param {object}  opts
 * @param {string}  opts.state            one of STATES
 * @param {boolean} [opts.agreeDiagnosis] has diagnosis consent been given
 * @param {number}  [opts.answered]       answers on the live diagnosis session
 */
export function responseTable({ state, agreeDiagnosis = true, answered = 12 }) {
  const done = state !== STATES.NEW;
  const hasReport = state === STATES.REPORT_READY || state === STATES.RETURNING;

  return {
    '/dashboard/overview': {
      state,
      founder_name: 'Priya Raman',
      welcome: { profile_completed: done, show_tour: false, show_banner: false },
      stage: { available: done, stage_name: done ? 'Early Traction' : null },
      /* available:false, never a zero score. A founder with no diagnosis must
         not be shown a band, and "graded 0" is the bug this asserts against. */
      business_health: hasReport
        ? { available: true, band: 'amber', fill_pct: 55, red_flags: [], pillars: [] }
        : { available: false },
      latest_diagnosis: hasReport
        ? { available: true, report_id: 25, title: 'Clarity Report', summary: 'A concentration problem.' }
        : { available: false },
      metrics: {
        sessions_completed: hasReport ? 1 : 0, conversations: 0, reports: hasReport ? 1 : 0,
        root_causes_found: hasReport ? 1 : 0, actions_open: 0, actions_completed: 0,
        discovery_calls_booked: 0, discovery_calls_completed: 0,
      },
      upcoming_call: { available: false },
      recent_conversations: [],
      reports: [],
    },

    /* required_* are the only fields the Business Context percentage may be
       computed from -- see services/journey.js::businessContextPercent. */
    '/profile/progress': done
      ? { fields: [], filled: 9, total: 11, percent: 82, required_filled: 9, required_total: 9, profile_completed: true }
      : { fields: [], filled: 3, total: 11, percent: 27, required_filled: 3, required_total: 9, profile_completed: false },
    '/profile/validate': { valid: done, missing: [] },
    '/profile': PROFILE(done),
    '/consents': { current: { agree_terms: true, agree_diagnosis: agreeDiagnosis, age_confirmed: true } },
    '/impression': {
      available: done,
      impression: done
        ? {
          bullets: ['Placed you at Early Traction'],
          read: 'An early read.',
          instinct: 'Your instinct when growth stalls is to push harder on what already works.',
          source: 'derived',
          generated_at: '2026-10-20T10:00:00Z',
        }
        : null,
    },
    '/plans/me': { plan_type: 'free', diagnosis_usage: { used: 0, limit: 1 } },

    /* null -> answered 404, which is what the real endpoint does when there is
       no live session. The app must read that as "nothing to resume", not as
       "zero questions answered". */
    '/diagnosis/current': state === STATES.DIAGNOSIS_IN_PROGRESS
      ? {
        session: { session_id: 'abc', status: 'in_progress', questions_answered_count: answered },
        question: { question_id: 9, question_text: 'How are you finding customers today?', category: 'Sales Execution' },
        history: [
          {
            question_text: 'What changed last quarter?',
            category: 'Revenue & Growth',
            answer_text: 'Festival season, I assumed.',
            answered_at: '2026-10-25T09:40:00Z',
          },
        ],
      }
      : null,

    '/intelligence/summary': { sessions: 0, reports: hasReport ? 1 : 0 },
    '/notifications': { items: [], unread: 0 },

    /* HomeGate ("/") restores the session before it decides where to send a
       founder, so the destination rule cannot be exercised without this. */
    '/auth/resume': {
      access_token: 'e2e-access-token',
      refresh_token: 'e2e-refresh-token',
      token_type: 'bearer',
      expires_in: 1800,
      founder: { founder_id: 1, email: 'priya@example.com', provider: 'dev' },
    },
    '/auth/me': { founder_id: 1, email: 'priya@example.com' },

    '/chat/conversations': { conversations: [], total: 0, has_more: false },
    '/chat/suggestions': { suggestions: [] },
    '/achievements/engagement': { unlocked: hasReport },
    '/vision': { available: false },
    '/goals': { items: [] },
  };
}

const json = (route, body, status = 200) => route.fulfill({
  status, contentType: 'application/json', body: JSON.stringify(body),
});

/**
 * Point a browser context's `/api/v1/**` traffic at the table for one state.
 *
 * `extra` lets a test override or add a handler without rebuilding the table:
 * it is consulted first and should return true once it has answered the route.
 */
export async function stubApi(context, opts, extra = null) {
  const table = responseTable(opts);
  await context.route('**/api/v1/**', async (route) => {
    const path = new URL(route.request().url()).pathname.replace('/api/v1', '');
    if (extra && await extra(route, path)) return undefined;
    const listed = Object.prototype.hasOwnProperty.call(table, path);
    const body = listed ? table[path] : undefined;
    if (body === null) return json(route, { detail: 'none' }, 404);
    return json(route, body ?? {});
  });
  return { json };
}

export { json };
