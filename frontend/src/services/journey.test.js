/**
 * The journey logic behind the chat-first workspace.
 *
 * WHAT THESE LOCK DOWN is one property above all: the milestone rail never
 * shows a number it cannot justify. That is not a style preference -- the
 * screen this replaces showed every founder a hardcoded "64% of the way to
 * your Founder Report", and the diagnosis milestone has no denominator at all
 * (the engine asks adaptively and stops when its confidence threshold is met).
 * So the tests below assert the ABSENCE of a percentage as deliberately as
 * they assert its presence.
 *
 * Pure functions only. `loadJourney` is the one thing here that touches the
 * network, and it is a thin Promise.all over two endpoints the rest of the app
 * already exercises -- mocking it would test the mock.
 */

import { describe, expect, it } from 'vitest';
import {
  businessContextPercent, CHAT_FIRST_HOME, DASHBOARD_HOME,
  landingPath, milestones, nextStep, STATE,
} from './journey';

const byKey = (items, key) => items.find((m) => m.key === key);

describe('businessContextPercent', () => {
  it('is the share of REQUIRED fields that are filled', () => {
    expect(businessContextPercent({ required_filled: 5, required_total: 10 })).toBe(50);
    // Rounded, not floored: 2/3 is 67%, not 66%.
    expect(businessContextPercent({ required_filled: 2, required_total: 3 })).toBe(67);
  });

  it('ignores the optional-field counts alongside it', () => {
    // `filled`/`total` count optional fields too. Reading those would show a
    // founder 80% while the diagnosis is still refused for a missing required
    // answer -- which is the disagreement this function exists to prevent.
    const progress = { filled: 8, total: 10, required_filled: 1, required_total: 4 };
    expect(businessContextPercent(progress)).toBe(25);
  });

  it('is null rather than 0 when the answer is not known', () => {
    expect(businessContextPercent(null)).toBeNull();
    expect(businessContextPercent({})).toBeNull();
    expect(businessContextPercent({ required_filled: 3 })).toBeNull();
    // A zero denominator is "nothing is required", not "nothing is done".
    expect(businessContextPercent({ required_filled: 0, required_total: 0 })).toBeNull();
  });
});

describe('milestones', () => {
  it('walks Business Context -> Key Challenges -> Clarity Report, in order', () => {
    expect(milestones({ state: STATE.NEW }).map((m) => m.key))
      .toEqual(['context', 'challenges', 'report']);
  });

  it('opens on business context, with the real required-field percentage', () => {
    const items = milestones({
      state: STATE.NEW,
      progress: { required_filled: 3, required_total: 9 },
    });
    expect(byKey(items, 'context')).toMatchObject({ status: 'active', percent: 33 });
    expect(byKey(items, 'challenges').status).toBe('todo');
    expect(byKey(items, 'report').status).toBe('todo');
  });

  it('shows no percentage for business context when none can be computed', () => {
    const items = milestones({ state: STATE.NEW, progress: null });
    expect(byKey(items, 'context').percent).toBeNull();
    expect(byKey(items, 'context').detail).not.toMatch(/\d/);
  });

  it('NEVER puts a percentage on the diagnosis, in any state', () => {
    // The engine stops when it has enough evidence, so there is no total to
    // divide by and there never will be. Any number here would be invented.
    for (const state of Object.values(STATE)) {
      const challenges = byKey(milestones({ state, answered: 12 }), 'challenges');
      expect(challenges.percent).toBeNull();
    }
  });

  it('reports the real answered count once the diagnosis is underway', () => {
    const items = milestones({ state: STATE.DIAGNOSIS_IN_PROGRESS, answered: 12 });
    expect(byKey(items, 'context').status).toBe('done');
    expect(byKey(items, 'challenges')).toMatchObject({
      status: 'active',
      detail: '12 questions answered',
    });
  });

  it('singularises a count of one', () => {
    const items = milestones({ state: STATE.DIAGNOSIS_IN_PROGRESS, answered: 1 });
    expect(byKey(items, 'challenges').detail).toBe('1 question answered');
  });

  it('does not call an in-progress diagnosis unstarted when the count is missing', () => {
    // The server says a session is in progress; not having its answered count
    // in hand is our gap, not the founder's. "0 answered" and "not started"
    // are different claims and only one of them is true here.
    const items = milestones({ state: STATE.DIAGNOSIS_IN_PROGRESS });
    expect(byKey(items, 'challenges').detail).toBe('Underway');
  });

  it('separates "profile done, nothing started" from "underway"', () => {
    const items = milestones({ state: STATE.PROFILE_DONE, answered: 7 });
    // The answered count belongs to no live session in this state, so it is
    // not borrowed to describe one.
    expect(byKey(items, 'challenges').detail).toBe('Not started yet');
  });

  it('completes every milestone once a report exists', () => {
    for (const state of [STATE.REPORT_READY, STATE.RETURNING]) {
      const items = milestones({ state });
      expect(items.map((m) => m.status)).toEqual(['done', 'done', 'done']);
    }
  });

  it('never claims the report is ready before it is', () => {
    for (const state of [STATE.NEW, STATE.PROFILE_DONE, STATE.DIAGNOSIS_IN_PROGRESS]) {
      expect(byKey(milestones({ state }), 'report').status).toBe('todo');
    }
  });

  it('treats an unknown state as the very beginning, not as progress', () => {
    const items = milestones({});
    expect(byKey(items, 'context').status).toBe('active');
    expect(byKey(items, 'challenges').status).toBe('todo');
    expect(byKey(items, 'report').status).toBe('todo');
  });
});

describe('nextStep', () => {
  it('offers nothing to send a new founder away to — the page IS the next step', () => {
    expect(nextStep(STATE.NEW)).toBeNull();
    expect(nextStep(null)).toBeNull();
  });

  it('routes both diagnosis states through the single existing entry point', () => {
    // /app/founder-dna-journey is the one door into the three phases; each
    // forwards to the next when it is already complete, so this never has to
    // know which phase a founder is actually on.
    expect(nextStep(STATE.PROFILE_DONE).to).toBe('/app/founder-dna-journey');
    expect(nextStep(STATE.DIAGNOSIS_IN_PROGRESS).to).toBe('/app/founder-dna-journey');
  });

  it('sends a founder with a report to the report', () => {
    expect(nextStep(STATE.REPORT_READY).to).toBe('/app/report');
    expect(nextStep(STATE.RETURNING).to).toBe('/app/report');
  });
});

describe('landingPath', () => {
  it('sends a founder with nothing started to the journey home', () => {
    // Nothing to resume and nothing to read: a dashboard would be empty, and
    // an empty dashboard explains nothing to someone who has not met Ally.
    expect(landingPath(STATE.NEW)).toBe(CHAT_FIRST_HOME);
  });

  it('treats a finished profile with no diagnosis as not started', () => {
    // PROFILE_DONE is the trap: the profile is complete, so it LOOKS like a
    // returning founder, but no session exists to resume.
    expect(landingPath(STATE.PROFILE_DONE)).toBe(CHAT_FIRST_HOME);
  });

  it('sends a founder mid-diagnosis to the dashboard, not back into the questions', () => {
    // The dashboard is where Resume Diagnosis lives. Dropping them straight
    // into the question they walked away from is the behaviour this replaced.
    expect(landingPath(STATE.DIAGNOSIS_IN_PROGRESS)).toBe(DASHBOARD_HOME);
  });

  it('sends a founder with a report to the dashboard', () => {
    for (const state of [STATE.REPORT_READY, STATE.RETURNING]) {
      expect(landingPath(state)).toBe(DASHBOARD_HOME);
    }
  });

  it('falls back to the journey home when the state is unknown', () => {
    // The journey home is the one destination that renders sensibly for every
    // state -- it reads the journey itself. A failed lookup costs a click,
    // never an empty screen.
    expect(landingPath(null)).toBe(CHAT_FIRST_HOME);
    expect(landingPath(undefined)).toBe(CHAT_FIRST_HOME);
    expect(landingPath('something_the_server_added_later')).toBe(CHAT_FIRST_HOME);
  });
});
