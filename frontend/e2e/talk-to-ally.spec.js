/**
 * Talk to Ally: a separate conversation, available immediately, created once.
 *
 * WHAT THIS COUNTS AND WHAT IT DOES NOT. These tests intercept
 * `POST /chat/conversations` and count the calls, so they prove the FRONTEND's
 * call pattern: nothing is created on mount, reload or navigation, and the
 * first send creates exactly one which the second send reuses. They do not
 * prove that one conversation ROW exists afterwards -- that is server-side and
 * belongs to backend/tests/test_sql_conversation_repository.py, which runs
 * against a real PostgreSQL.
 *
 * Lazy creation is the product decision: an abandoned "New chat" click must not
 * leave an empty thread in a founder's history. What makes it safe is that the
 * count stays at zero until the founder actually sends something, which is
 * exactly what is asserted below.
 */

import { expect, test } from '@playwright/test';
import { json, STATES, stubApi } from './fixtures/api.js';

test.describe('Talk to Ally', () => {
  test.skip(({ viewport }) => viewport.width < 1024, 'conversation lifecycle is not viewport-dependent');

  /** Stub the state table plus counted chat handlers. */
  async function setup(context) {
    const counts = { creates: 0, sends: 0 };
    await stubApi(context, { state: STATES.REPORT_READY }, async (route, path) => {
      const method = route.request().method();
      if (method === 'POST' && path === '/chat/conversations') {
        counts.creates += 1;
        await json(route, {
          conversation_id: 'conv-1', title: 'First message', message_count: 0, unread_count: 0,
        });
        return true;
      }
      if (method === 'POST' && path === '/chat/message') {
        counts.sends += 1;
        await json(route, {
          conversation_id: 'conv-1', answer: 'Noted.',
          assistant_message_id: 'm2', user_message_id: 'm1',
        });
        return true;
      }
      if (path === '/chat/conversations/conv-1/messages') {
        await json(route, { messages: [], total: 0, offset: 0, has_more: false });
        return true;
      }
      return false;
    });
    return counts;
  }

  test('the entry point is visible once a report exists', async ({ context, page }) => {
    await setup(context);
    await page.goto('/app');
    await expect(page.locator('#main-content')).toBeVisible();

    await expect(page.locator('.nav-item .lbl').filter({ hasText: /^Talk to Ally$/ })).toHaveCount(1);
    await expect(page.locator('#main-content')).toContainText(/Talk to Ally|Continue with Ally|Ask Ally/);
  });

  test('opening, reloading and navigating away creates nothing', async ({ context, page }) => {
    const counts = await setup(context);

    await page.goto('/app/ally-chat');
    await expect(page.locator('#ac-input')).toBeVisible();
    await expect(page.locator('#main-content')).toContainText(/How can I help/i);

    await page.reload();
    await expect(page.locator('#ac-input')).toBeVisible();
    await page.goto('/app');
    await expect(page.locator('#main-content')).toBeVisible();
    await page.goto('/app/ally-chat');
    await expect(page.locator('#ac-input')).toBeVisible();

    expect(counts.creates, 'a conversation was created without the founder sending anything').toBe(0);
  });

  test('the first send creates one conversation and the second reuses it', async ({ context, page }) => {
    const counts = await setup(context);

    await page.goto('/app/ally-chat');
    const composer = page.locator('#ac-input');
    await expect(composer).toBeVisible();

    await composer.fill('What should I focus on this week?');
    await composer.press('Enter');
    await expect.poll(() => counts.sends, { message: 'first message never sent' }).toBe(1);
    expect(counts.creates, 'the first send should create exactly one conversation').toBe(1);

    await expect(composer).toBeEnabled();
    await composer.fill('And after that?');
    await composer.press('Enter');
    await expect.poll(() => counts.sends, { message: 'second message never sent' }).toBe(2);

    /* The one that matters. A second create here is the duplicate-conversation
       bug: it would split a founder's thread in two and leave the first half
       unreachable from the one the reply landed in. */
    expect(counts.creates, 'the second send created a second conversation').toBe(1);
  });
});
