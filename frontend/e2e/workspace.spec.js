/**
 * The workspace shell: what is reachable, what is never fabricated, and what
 * survives moving between Ally and the Compass.
 *
 * Runs at both viewports. The sidebar is the desktop navigation and the
 * Ally/Compass switch is the mobile one, so the tests that are specific to one
 * width say so with `test.skip` rather than asserting something vague that
 * holds at both.
 */

import { expect, test } from '@playwright/test';
import { STATES, stubApi } from './fixtures/api.js';

/** Navigate by sidebar row, opening the drawer first on a narrow viewport. */
async function navigateBySidebar(page, path, mobile) {
  if (mobile) {
    await page.click('.tb-burger');
    await expect(page.locator('.sb-nav')).toBeVisible();
  }
  await page.click(`.sb-nav [data-nav="${path}"]`);
}

test.describe('the Compass is reachable before any diagnosis', () => {
  test('renders without grading a founder who has answered nothing', async ({ context, page }) => {
    await stubApi(context, { state: STATES.NEW });
    const pageErrors = [];
    page.on('pageerror', (e) => pageErrors.push(String(e)));

    await page.goto('/app');
    await expect(page).toHaveURL(/\/app$/);

    const main = page.locator('#main-content');
    await expect(main).toBeVisible();
    /* The real assertion: no band, no score, no 0%. `business_health
       .available: false` means "not known yet", and showing it as a zero tells
       a founder they failed an assessment they have not taken. */
    await expect(main).not.toContainText(/\b0\s*%/);
    await expect(main).not.toContainText(/\bRed\b/);
    expect(pageErrors).toEqual([]);
  });
});

test.describe('navigation', () => {
  /* Ally (the journey home) and Talk to Ally (the ongoing conversation) are two
     different pages. Exactly one row each, in every state -- hiding either is
     the bug, and an earlier revision of this feature hid Talk to Ally until a
     report existed, which was a regression against main.

     Checked at both viewports: on a phone the same rows live behind the burger,
     and "the row exists in the DOM" is not the claim -- a founder has to be
     able to see it. */
  for (const state of [STATES.NEW, STATES.DIAGNOSIS_IN_PROGRESS, STATES.REPORT_READY]) {
    test(`both Ally rows are present and distinct in state=${state}`, async ({ context, page, viewport }) => {
      await stubApi(context, { state });
      await page.goto('/app/start');

      if (viewport.width < 1024) {
        await page.click('.tb-burger');
        await expect(page.locator('.sb-nav')).toBeVisible();
      }

      const labels = page.locator('.nav-item .lbl');
      await expect(labels.first()).toBeVisible();
      await expect(labels.filter({ hasText: /^Ally$/ })).toHaveCount(1);
      await expect(labels.filter({ hasText: /^Talk to Ally$/ })).toHaveCount(1);
      await expect(page.locator('.nav-item.active .lbl')).toHaveText('Ally');
    });
  }
});

test.describe('Talk to Ally is never gated behind a report', () => {
  test('opens for a founder with nothing started', async ({ context, page, viewport }) => {
    await stubApi(context, { state: STATES.NEW });
    const pageErrors = [];
    page.on('pageerror', (e) => pageErrors.push(String(e)));

    await page.goto('/app/start');
    await expect(page.locator('.nav-item .lbl').first()).toBeVisible();
    await navigateBySidebar(page, '/app/ally-chat', viewport.width < 1024);

    await expect(page).toHaveURL(/\/app\/ally-chat$/);
    await expect(page.locator('#main-content')).toBeVisible();
    await expect(page.locator('.nav-item.locked [data-nav="/app/ally-chat"]')).toHaveCount(0);
    expect(pageErrors).toEqual([]);
  });
});

test.describe('the early-read verdict stays removed', () => {
  /* It was built, then removed on a product decision: nothing in the backend
     stores a verdict on an impression, so a founder's confirmation could only
     ever have lived in one browser. GET /impression still returns one (the
     stub table serves it) -- this asserts the journey home does not surface
     it, so re-adding the card cannot pass unnoticed. */
  test('no verdict card on the journey home', async ({ context, page }) => {
    await stubApi(context, { state: STATES.DIAGNOSIS_IN_PROGRESS });
    await page.goto('/app/start');
    await expect(page.locator('#main-content')).toBeVisible();
    await expect(page.locator('body')).not.toContainText(/early read|about right|Not quite/i);
  });
});

test.describe('leaving the diagnosis and coming back', () => {
  test('keeps the transcript, the count and the unsent draft', async ({ context, page }) => {
    await stubApi(context, { state: STATES.DIAGNOSIS_IN_PROGRESS });
    const pageErrors = [];
    page.on('pageerror', (e) => pageErrors.push(String(e)));

    await page.goto('/app/diagnosis');
    const answerBox = page.locator('#dg-answer');
    await expect(answerBox).toBeVisible();
    await expect(page.locator('.msg').first()).toBeVisible();

    const before = {
      messages: await page.locator('.msg').count(),
      progress: await page.locator('.dg-progress').innerText(),
      lastQuestion: await page.locator('.msg.ally .bubble').last().innerText(),
    };
    const draft = 'A paragraph I have not sent yet';
    await answerBox.fill(draft);

    // Out to the Compass and back -- which unmounts the page entirely.
    await page.goto('/app');
    await expect(page.locator('#main-content')).toBeVisible();
    await page.goto('/app/diagnosis');
    await expect(page.locator('#dg-answer')).toBeVisible();
    await expect(page.locator('.msg').first()).toBeVisible();

    /* Everything already SENT was always safe -- it lives on the server, which
       is what makes resume work. The draft is the part that was not, and
       services/drafts.js is what keeps it (sessionStorage, per tab, documented
       as a convenience and never as persistence). */
    await expect(page.locator('#dg-answer')).toHaveValue(draft);
    await expect(page.locator('.msg')).toHaveCount(before.messages);
    await expect(page.locator('.dg-progress')).toHaveText(before.progress);
    await expect(page.locator('.msg.ally .bubble').last()).toHaveText(before.lastQuestion);
    expect(pageErrors).toEqual([]);
  });

  test('survives a full page reload on a direct route', async ({ context, page }) => {
    await stubApi(context, { state: STATES.DIAGNOSIS_IN_PROGRESS });
    await page.goto('/app/diagnosis');
    await expect(page.locator('#dg-answer')).toBeVisible();

    await page.locator('#dg-answer').fill('survives a reload');
    await page.reload();

    await expect(page).toHaveURL(/\/app\/diagnosis$/);
    await expect(page.locator('.msg').first()).toBeVisible();
    await expect(page.locator('#dg-answer')).toHaveValue('survives a reload');
  });
});

test.describe('the Ally / Compass switch', () => {
  test('is present on mobile only, and never covers the composer', async ({ context, page, viewport }) => {
    await stubApi(context, { state: STATES.DIAGNOSIS_IN_PROGRESS });
    await page.goto('/app/diagnosis');
    await expect(page.locator('#dg-answer')).toBeVisible();

    const mobile = viewport.width < 1024;
    const layout = await page.evaluate(() => {
      const overlaps = (a, b) => !!(a && b
        && !(a.right < b.left || a.left > b.right || a.bottom < b.top || a.top > b.bottom));
      const sw = document.querySelector('.wk-switch');
      const visible = !!(sw && getComputedStyle(sw).display !== 'none');
      const composer = document.querySelector('.ci-row')?.getBoundingClientRect() || null;
      const segs = [...document.querySelectorAll('.wk-seg')];
      return {
        visible,
        segmentHeights: segs.map((e) => Math.round(e.getBoundingClientRect().height)),
        overComposer: visible ? overlaps(sw.getBoundingClientRect(), composer) : false,
        composerInView: composer ? composer.bottom <= window.innerHeight + 1 : null,
        overflowX: document.documentElement.scrollWidth > document.documentElement.clientWidth + 1,
      };
    });

    expect(layout.visible).toBe(mobile);
    /* A floating bottom bar is the one position where this control would sit
       on top of the thing a founder is typing into. That it does not is the
       whole reason it lives under the header. */
    expect(layout.overComposer).toBe(false);
    expect(layout.composerInView).toBe(true);
    expect(layout.overflowX).toBe(false);
    if (mobile) {
      // 44px is the floor for a touch target; an earlier revision shipped 38.
      for (const h of layout.segmentHeights) expect(h).toBeGreaterThanOrEqual(44);
    }
  });

  test('actually navigates between the two homes', async ({ context, page, viewport }) => {
    // Boolean form, not the predicate form -- the predicate form is only valid
    // at describe level, and this is the one test in the group that is mobile-only.
    test.skip(viewport.width >= 1024, 'the switch only exists on mobile');
    await stubApi(context, { state: STATES.DIAGNOSIS_IN_PROGRESS });
    await page.goto('/app/diagnosis');
    await expect(page.locator('.wk-switch')).toBeVisible();

    await page.locator('.wk-seg').nth(1).click();
    await expect(page).toHaveURL(/\/app$/);
    await page.locator('.wk-seg').nth(0).click();
    await expect(page).toHaveURL(/\/app\/start$/);
  });
});
