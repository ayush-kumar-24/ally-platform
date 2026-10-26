/**
 * Resume Diagnosis on the Compass.
 *
 * Sign-in lands a founder mid-diagnosis on the dashboard rather than back in
 * the questions they walked away from, so the dashboard has to carry the way
 * back in. These tests check the banner appears in exactly the one state that
 * has something to resume, shows the real answered count, and leads somewhere.
 */

import { expect, test } from '@playwright/test';
import { STATES, stubApi } from './fixtures/api.js';

test.describe('resume banner', () => {
  test.skip(({ viewport }) => viewport.width < 1024, 'banner content is not viewport-dependent');

  const CASES = [
    [STATES.DIAGNOSIS_IN_PROGRESS, true],
    [STATES.PROFILE_DONE, false],   // profile done, but no session exists to resume
    [STATES.REPORT_READY, false],   // finished; the report is the thing to offer
  ];

  for (const [state, shouldShow] of CASES) {
    test(`state=${state} ${shouldShow ? 'shows' : 'does not show'} Resume Diagnosis`, async ({ context, page }) => {
      await stubApi(context, { state, answered: 12 });
      await page.goto('/app');
      await expect(page.locator('#main-content')).toBeVisible();

      const resume = page.getByRole('button', { name: /Resume Diagnosis/i });
      await expect(resume).toHaveCount(shouldShow ? 1 : 0);

      if (shouldShow) {
        /* The real count from GET /diagnosis/current, not a guess. The stub
           says 12; if the component ever falls back to a hardcoded number or a
           zero, this is what catches it. */
        await expect(page.locator('#main-content')).toContainText('answered 12 questions');
        /* And the bottleneck CTA must stop saying "Start", which reads as
           throwing away everything already answered. */
        await expect(page.locator('#main-content')).not.toContainText(/Start Founder Diagnosis/i);
      }
    });
  }

  test('resuming leaves the dashboard for the diagnosis', async ({ context, page }) => {
    await stubApi(context, { state: STATES.DIAGNOSIS_IN_PROGRESS });
    await page.goto('/app');

    await page.getByRole('button', { name: /Resume Diagnosis/i }).click();

    /* /app/founder-dna-journey is the single entry point into the three
       phases; each forwards to the next when it is already complete, so the
       landing path is whichever phase is actually next -- asserting a specific
       one of the three would be asserting the forwarding, not the resume. */
    await expect(page).not.toHaveURL(/\/app$/);
    await expect(page).toHaveURL(/\/app\/.+/);
  });
});
