/**
 * The draft store behind "switching views does not lose your unsent answer".
 *
 * WHAT THESE LOCK DOWN. Two properties, and both are about not lying to a
 * founder:
 *
 *   1. A draft survives the round trip to the Compass and back. That is the
 *      whole feature.
 *   2. Storage being unavailable NEVER throws. Safari's Lock Mode and any
 *      blocked third-party context make sessionStorage access raise rather
 *      than return null, and an exception on a render path takes the chat
 *      screen down with it. Losing a draft is a nuisance; losing the
 *      conversation is a bug report.
 *
 * jsdom is NOT pulled in for these. vitest runs in node, where
 * `sessionStorage` is simply absent -- which is exactly the hostile case
 * worth testing by default. The happy path installs a minimal stub, so the
 * two paths are tested deliberately rather than by accident of environment.
 */

import { afterEach, describe, expect, it, vi } from 'vitest';
import { clearDraft, DRAFT, readDraft, writeDraft } from './drafts';

/** A minimal sessionStorage, installed on globalThis for one test. */
function installStorage() {
  const map = new Map();
  const store = {
    getItem: (k) => (map.has(k) ? map.get(k) : null),
    setItem: (k, v) => map.set(k, String(v)),
    removeItem: (k) => map.delete(k),
    get size() { return map.size; },
  };
  vi.stubGlobal('sessionStorage', store);
  return store;
}

afterEach(() => { vi.unstubAllGlobals(); });

describe('with storage available', () => {
  it('gives back what was written, which is the whole feature', () => {
    installStorage();
    writeDraft(DRAFT.DIAGNOSIS, 'Half a sentence I have not sent');
    expect(readDraft(DRAFT.DIAGNOSIS)).toBe('Half a sentence I have not sent');
  });

  it('keeps the two composers apart', () => {
    installStorage();
    writeDraft(DRAFT.DIAGNOSIS, 'answer to a diagnosis question');
    writeDraft(DRAFT.ONBOARDING, 'answer to an onboarding question');
    // An onboarding draft must never surface in the diagnosis composer: that
    // is how an answer gets scored against the wrong question.
    expect(readDraft(DRAFT.DIAGNOSIS)).toBe('answer to a diagnosis question');
    expect(readDraft(DRAFT.ONBOARDING)).toBe('answer to an onboarding question');
  });

  it('is empty, not undefined, when nothing was ever written', () => {
    installStorage();
    // The composer binds this straight to a controlled <textarea>; undefined
    // would flip it to uncontrolled and React would warn on first keystroke.
    expect(readDraft(DRAFT.DIAGNOSIS)).toBe('');
  });

  it('removes the entry when the founder clears the box', () => {
    const store = installStorage();
    writeDraft(DRAFT.DIAGNOSIS, 'something');
    writeDraft(DRAFT.DIAGNOSIS, '');
    expect(readDraft(DRAFT.DIAGNOSIS)).toBe('');
    // Removed rather than stored as '' -- an empty entry is still an entry,
    // and it would keep answering "yes, I have a draft for you".
    expect(store.size).toBe(0);
  });

  it('clears a draft once its answer has been sent', () => {
    installStorage();
    writeDraft(DRAFT.ONBOARDING, 'sent in a moment');
    clearDraft(DRAFT.ONBOARDING);
    expect(readDraft(DRAFT.ONBOARDING)).toBe('');
  });
});

describe('with storage unavailable', () => {
  it('reads empty instead of throwing when there is no sessionStorage', () => {
    // No stub installed: `sessionStorage` is not defined in node at all.
    expect(() => readDraft(DRAFT.DIAGNOSIS)).not.toThrow();
    expect(readDraft(DRAFT.DIAGNOSIS)).toBe('');
  });

  it('swallows a write when there is no sessionStorage', () => {
    expect(() => writeDraft(DRAFT.DIAGNOSIS, 'x')).not.toThrow();
  });

  it('survives storage that throws on every access', () => {
    // Lock Mode / blocked cookies: the property exists and raises on use.
    vi.stubGlobal('sessionStorage', {
      getItem() { throw new Error('denied'); },
      setItem() { throw new Error('denied'); },
      removeItem() { throw new Error('denied'); },
    });
    expect(() => writeDraft(DRAFT.DIAGNOSIS, 'x')).not.toThrow();
    expect(() => clearDraft(DRAFT.DIAGNOSIS)).not.toThrow();
    expect(readDraft(DRAFT.DIAGNOSIS)).toBe('');
  });
});
