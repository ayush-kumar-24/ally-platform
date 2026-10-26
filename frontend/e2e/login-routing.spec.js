/**
 * The destination rule: where a founder lands after signing in.
 *
 * Driven through "/" (HomeGate), which applies the same rule sign-in does --
 * both call services/journey.js::resolveLandingPath, so this exercises the
 * shared decision rather than one of its three call sites.
 *
 * `profile_done` is the case worth keeping: the profile is finished so it LOOKS
 * like a returning founder, but no session exists to resume and no report to
 * read, so the journey home is still the useful destination.
 */

import { expect, test } from '@playwright/test';
import { STATES, stubApi } from './fixtures/api.js';

const DESTINATIONS = [
  [STATES.NEW, '/app/start'],
  [STATES.PROFILE_DONE, '/app/start'],
  [STATES.DIAGNOSIS_IN_PROGRESS, '/app'],
  [STATES.REPORT_READY, '/app'],
  [STATES.RETURNING, '/app'],
];

test.describe('login routing', () => {
  // The rule is viewport-independent; running it twice would only slow the suite.
  test.skip(({ viewport }) => viewport.width < 1024, 'destination rule is not viewport-dependent');

  for (const [state, expected] of DESTINATIONS) {
    test(`state=${state} lands on ${expected}`, async ({ context, page }) => {
      await stubApi(context, { state });

      const pageErrors = [];
      page.on('pageerror', (e) => pageErrors.push(String(e)));

      await page.goto('/');
      await expect(page).toHaveURL(new RegExp(`${expected.replace(/\//g, '\\/')}$`));
      expect(pageErrors, 'the landing page threw').toEqual([]);
    });
  }
});
