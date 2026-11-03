/**
 * Whose consent is it? — the pending-consent store.
 *
 * WHAT THIS LOCKS DOWN. Consent is captured on the LOGIN SCREEN, before anyone
 * is authenticated: `recordConsent()` there has no session to send, so it fails
 * and the choices are held in localStorage until a session exists. That is the
 * normal path for essentially every new sign-up, not an edge case.
 *
 * The record used to carry no idea of whose consent it was, and the flush sent
 * it on behalf of whoever signed in next on that browser. So a founder whose
 * flush failed (offline, a 500) left their choices -- and their original
 * `capturedAt` -- to be written into the NEXT founder's consent ledger and
 * shown back as that founder's own attestation. These tests pin the three
 * outcomes that fix it, and the asymmetry between them is the whole design:
 *
 *   mine      -> send it
 *   not mine  -> leave it alone (not sent, and NOT deleted -- it is still a
 *                real statement that founder made)
 *   unstamped -> discard it (cannot be attributed, and a false attestation is
 *                worse than a missing one)
 *
 * The backend is stubbed, so these are about attribution only -- never about
 * whether the POST works.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const post = vi.fn();
vi.mock('./api', () => ({ post, get: vi.fn() }));

const PENDING_KEY = 'ally.pending_consent';
const CHOICES = { agreeTerms: true, agreeDiagnosis: true, ageConfirmed: true };

let store;

/** A minimal localStorage, installed for each test. */
function installStorage() {
  const map = new Map();
  store = {
    getItem: (k) => (map.has(k) ? map.get(k) : null),
    setItem: (k, v) => map.set(k, String(v)),
    removeItem: (k) => map.delete(k),
  };
  vi.stubGlobal('localStorage', store);
}

const pendingRecord = () => JSON.parse(store.getItem(PENDING_KEY) || 'null');

let consents;

beforeEach(async () => {
  installStorage();
  post.mockReset();
  post.mockResolvedValue({ terms_version: '1.1' });
  consents = await import('./consents');
});

afterEach(() => { vi.unstubAllGlobals(); });

describe('capture', () => {
  it('stamps the consent with the address that gave it', () => {
    consents.savePendingConsent(CHOICES, 'founder@example.com');
    expect(pendingRecord().email).toBe('founder@example.com');
  });

  it('normalises the address, so a capital letter cannot orphan a consent', () => {
    // The login form is free-text; auth normalises the same way before
    // sending it. Without this, "Founder@Example.com" at capture would never
    // match "founder@example.com" at flush and a founder's own consent would
    // read as someone else's -- silently never recorded.
    consents.savePendingConsent(CHOICES, '  Founder@Example.COM ');
    expect(pendingRecord().email).toBe('founder@example.com');
  });

  it('records when it was given, not when it was sent', () => {
    // The ledger's whole value is the moment of consent. A flush that happens
    // minutes (or a sign-in) later must not restamp it.
    consents.savePendingConsent(CHOICES, 'founder@example.com');
    expect(pendingRecord().capturedAt).toBeTruthy();
  });
});

describe('flush', () => {
  it('sends a consent to the founder who gave it', async () => {
    consents.savePendingConsent(CHOICES, 'founder@example.com');

    const record = await consents.flushPendingConsent('founder@example.com');

    expect(post).toHaveBeenCalledOnce();
    expect(record).toBeTruthy();
    // Sent once and cleared: the backend is idempotent, but a record left
    // pending would be re-sent on every app start forever.
    expect(pendingRecord()).toBeNull();
  });

  it('matches regardless of how the signing-in address was typed', async () => {
    consents.savePendingConsent(CHOICES, 'founder@example.com');
    await consents.flushPendingConsent('FOUNDER@example.com ');
    expect(post).toHaveBeenCalledOnce();
  });

  it('NEVER writes one founder consent into another ledger', async () => {
    // THE BUG. Founder A ticked the boxes and the flush failed. Founder B
    // signs in on the same browser.
    consents.savePendingConsent(CHOICES, 'first@example.com');

    const record = await consents.flushPendingConsent('second@example.com');

    expect(post).not.toHaveBeenCalled();
    expect(record).toBeNull();
  });

  it('keeps someone else consent pending rather than destroying it', async () => {
    consents.savePendingConsent(CHOICES, 'first@example.com');

    await consents.flushPendingConsent('second@example.com');

    // Not deleted: it is a statement that founder actually made, and it
    // flushes correctly if they sign in on this browser again. Discarding it
    // would be the other way of getting the ledger wrong.
    expect(pendingRecord().email).toBe('first@example.com');
  });

  it('then flushes for the right founder when they do come back', async () => {
    consents.savePendingConsent(CHOICES, 'first@example.com');
    await consents.flushPendingConsent('second@example.com');

    const record = await consents.flushPendingConsent('first@example.com');

    expect(post).toHaveBeenCalledOnce();
    expect(record).toBeTruthy();
    expect(pendingRecord()).toBeNull();
  });

  it('discards an unstamped record instead of guessing whose it is', async () => {
    // Only records written before stamping existed look like this. There is
    // no way left to attribute one, and a consent attributed to the wrong
    // person is a compliance claim nobody made; a missing one is re-asked by
    // the onboarding form or ReconsentGate.
    store.setItem(PENDING_KEY, JSON.stringify({ ...CHOICES, capturedAt: '2026-10-01T00:00:00Z' }));

    const record = await consents.flushPendingConsent('founder@example.com');

    expect(post).not.toHaveBeenCalled();
    expect(record).toBeNull();
    expect(pendingRecord()).toBeNull();
  });

  it('no-ops when there is nothing pending, which is most sign-ins', async () => {
    expect(await consents.flushPendingConsent('founder@example.com')).toBeNull();
    expect(post).not.toHaveBeenCalled();
  });

  it('keeps the consent pending when the backend refuses it', async () => {
    consents.savePendingConsent(CHOICES, 'founder@example.com');
    post.mockRejectedValue(new Error('500'));

    await expect(consents.flushPendingConsent('founder@example.com')).rejects.toThrow();

    // Still ours, still pending, still stamped -- retried on the next start
    // rather than lost to a bad moment on the server.
    expect(pendingRecord().email).toBe('founder@example.com');
  });

  it('does not flush to a founder with no address to compare', async () => {
    // `founder.email` can be a synthesized "<token>@ally.local" placeholder,
    // or absent. A caller that passes nothing must not be treated as a match.
    consents.savePendingConsent(CHOICES, 'founder@example.com');

    expect(await consents.flushPendingConsent(undefined)).toBeNull();
    expect(post).not.toHaveBeenCalled();
    expect(pendingRecord().email).toBe('founder@example.com');
  });
});
