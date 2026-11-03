/**
 * When does a 403 mean "this account is closed"?
 *
 * WHY THIS MATTERS ENOUGH TO TEST. The answer drives a non-dismissible modal
 * that tells a founder they cannot use their account and offers only a sign
 * out. Both directions of error are visible:
 *
 *   missed    -> the state this was built to end: `require_account_access`
 *                refuses every authenticated route with a bare 403, each page
 *                shows its own "couldn't reach the server", and a suspended
 *                founder is left looking at an app that appears broken rather
 *                than closed.
 *   overeager -> a founder with a perfectly good account is locked out of it
 *                by an ordinary plan refusal. EVERY plan gate, consent gate
 *                and admin check in this product also answers 403, which is
 *                why a bare status check is not enough and the error class
 *                name is what counts.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('axios', () => {
  const instance = {
    interceptors: { request: { use: vi.fn() }, response: { use: vi.fn() } },
    get: vi.fn(), post: vi.fn(), put: vi.fn(), patch: vi.fn(), delete: vi.fn(),
  };
  return { default: { create: () => instance, post: vi.fn(), get: vi.fn() } };
});

const ACCESS_KEY = 'ally.access_token';

let api;
let store;

function installStorage() {
  const map = new Map();
  store = {
    getItem: (k) => (map.has(k) ? map.get(k) : null),
    setItem: (k, v) => map.set(k, String(v)),
    removeItem: (k) => map.delete(k),
  };
  vi.stubGlobal('localStorage', store);
}

/** A failure shaped exactly as the response interceptor builds it. */
const refusal = (status, errorClass) =>
  new api.ApiError(status, 'message from the server', { error: errorClass });

beforeEach(async () => {
  installStorage();
  api = await import('./api');
  // A live session, which is the case this rule is about.
  store.setItem(ACCESS_KEY, 'a-token');
});

afterEach(() => { vi.unstubAllGlobals(); });

describe('the two refusals a fresh token cannot fix', () => {
  it('recognises a suspended account', () => {
    expect(api.isBlockedAccountRefusal(refusal(403, 'AccountSuspendedError'))).toBe(true);
  });

  it('recognises an erased account', () => {
    expect(api.isBlockedAccountRefusal(refusal(403, 'AccountErasedError'))).toBe(true);
  });
});

describe('what it must NOT claim', () => {
  it('leaves a pending deletion to the gate that can undo it', () => {
    // A subclass of the suspended error on the backend, but it serialises
    // under its own name and DeletionPendingGate offers the cancel. Treating
    // it as a suspension would replace a reversible, explained state with
    // "email support".
    expect(api.isBlockedAccountRefusal(refusal(403, 'AccountDeletionPendingError'))).toBe(false);
  });

  it('leaves an ordinary plan refusal alone', () => {
    // THE OVEREAGER CASE. This 403 is the plan gate doing its job on a
    // perfectly good account; the pages that raise it explain it themselves.
    expect(api.isBlockedAccountRefusal(refusal(403, 'FeatureNotInPlanError'))).toBe(false);
  });

  it('ignores a 403 with no error class at all', () => {
    expect(api.isBlockedAccountRefusal(new api.ApiError(403, 'forbidden'))).toBe(false);
  });

  it('ignores a 401, which means log in again', () => {
    // Handled by the refresh-and-retry path, and a recoverable session must
    // never surface as a closed account.
    expect(api.isBlockedAccountRefusal(refusal(401, 'AuthError'))).toBe(false);
  });

  it('ignores a 500 that happens to name a suspension', () => {
    expect(api.isBlockedAccountRefusal(refusal(500, 'AccountSuspendedError'))).toBe(false);
  });

  it('ignores a network failure', () => {
    expect(api.isBlockedAccountRefusal(new api.ApiError(null, 'Network error'))).toBe(false);
  });

  it('does not throw on a null or undefined error', () => {
    expect(api.isBlockedAccountRefusal(null)).toBe(false);
    expect(api.isBlockedAccountRefusal(undefined)).toBe(false);
  });
});

describe('sign-in, which explains itself', () => {
  it('stays quiet when there is no session, so the login form speaks', () => {
    // /auth/session refuses a suspended founder too, and Login.jsx already
    // renders the server's message. A modal over the login form would be the
    // second telling. Sign-in clears any stored token before exchanging,
    // which is what makes "no token" a reliable discriminator.
    store.removeItem(ACCESS_KEY);
    expect(api.isBlockedAccountRefusal(refusal(403, 'AccountSuspendedError'))).toBe(false);
  });
});
