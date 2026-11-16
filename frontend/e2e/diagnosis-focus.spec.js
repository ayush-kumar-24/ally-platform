/**
 * Focus mode on the diagnosis -- the current question on its own card, the
 * earlier answers in a trail, and "What Ally has heard" beside them.
 *
 * What these pin down is the part a layout change can silently break: that a
 * declined answer stays on the card with Ally's nudge and is NOT listed as
 * heard (the server kept nothing), that the panel groups real answers by the
 * category each question came from, and that a save which failed outright
 * can be resent in one click with the founder's own words.
 */

import { expect, test } from '@playwright/test';
import { STATES, json, stubApi } from './fixtures/api.js';

const session = (answered) => ({ session_id: 'abc', status: 'in_progress', questions_answered_count: answered });
const SALES_Q = { question_id: 9, question_text: 'How are you finding customers today?', category: 'Sales Execution' };

test.describe('diagnosis focus mode', () => {
  test.beforeEach(async ({ context }) => {
    await context.addInitScript(() => {
      localStorage.setItem('ally_cookie_consent', JSON.stringify({ necessary: true, analytics: false, marketing: false }));
    });
  });

  test('puts the current question on the card and the earlier answer in the panel', async ({ context, page }) => {
    await stubApi(context, { state: STATES.DIAGNOSIS_IN_PROGRESS });
    await page.goto('/app/diagnosis');

    await expect(page.locator('.iv-card .iv-q')).toHaveText(SALES_Q.question_text);
    await expect(page.locator('.iv-card .iv-area')).toHaveText('Sales Execution');
    await expect(page.locator('.iv-pair')).toHaveCount(1);
    await expect(page.locator('.iv-step[aria-current="step"]')).toContainText('Business diagnosis');

    /* The stub's one history row is in Revenue & Growth. On mobile the panel
       is a sheet behind a header button, so open it there first. */
    const toggle = page.getByRole('button', { name: /Your answers/ });
    if (await toggle.isVisible()) await toggle.click();
    const group = page.locator('.iv-group', { hasText: 'Revenue & Growth' });
    await expect(group).toBeVisible();
    await expect(group).toContainText('Festival season, I assumed.');
  });

  test('keeps a declined answer on the card and out of what Ally has heard', async ({ context, page }) => {
    await stubApi(context, { state: STATES.DIAGNOSIS_IN_PROGRESS }, async (route, path) => {
      if (path !== '/diagnosis/answer') return false;
      await json(route, {
        accepted: false, is_complete: false, reprompt: 'Where do most of them come from?',
        session: session(12), next_question: SALES_Q,
      });
      return true;
    });
    await page.goto('/app/diagnosis');
    await page.locator('#dg-answer').fill('Not sure, they just turn up.');
    await page.keyboard.press('Enter');

    const card = page.locator('.iv-card');
    await expect(card.locator('.iv-nudge')).toHaveText('Where do most of them come from?');
    await expect(card.locator('.iv-mine')).toContainText('Not sure, they just turn up.');
    // Still the same question -- not re-asked as a second card.
    await expect(card.locator('.iv-q')).toHaveText(SALES_Q.question_text);
    await expect(page.locator('.iv-heard-a', { hasText: 'they just turn up' })).toHaveCount(0);
  });

  test('offers to resend an answer whose save failed, with the same words', async ({ context, page }) => {
    const sent = [];
    await stubApi(context, { state: STATES.DIAGNOSIS_IN_PROGRESS }, async (route, path) => {
      if (path === '/diagnosis/answer') {
        sent.push(route.request().postDataJSON().answer_text);
        if (sent.length === 1) { await route.abort(); return true; }
        await json(route, {
          accepted: true, is_complete: false, session: session(13),
          next_question: { question_id: 10, question_text: 'What does a lost deal usually come down to?', category: 'Sales Execution' },
        });
        return true;
      }
      /* The reconciliation read after the failure must find the server still
         on the same question -- that is what makes it a real "didn't save". */
      if (path === '/diagnosis/current' && sent.length >= 1) {
        await json(route, { session: session(12), question: SALES_Q, history: [] });
        return true;
      }
      return false;
    });

    await page.goto('/app/diagnosis');
    await page.locator('#dg-answer').fill('Referrals, mostly.');
    await page.keyboard.press('Enter');

    await expect(page.locator('.iv-card .iv-err')).toContainText("That didn't save");
    await page.getByRole('button', { name: 'Send it again' }).click();

    await expect(page.locator('.iv-card .iv-q')).toHaveText('What does a lost deal usually come down to?');
    expect(sent).toEqual(['Referrals, mostly.', 'Referrals, mostly.']);
  });
});
