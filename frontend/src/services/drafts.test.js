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
import { clearAllDrafts, clearDraft, DRAFT, readDraft, writeDraft } from './drafts';

/** A minimal sessionStorage, installed on globalThis for one test.
 *  `length`/`key(i)` are part of the real Storage interface and are what
 *  clearAllDrafts walks, so the stub carries them too -- without them a
 *  sign-out clear-down would silently find nothing to clear and the test
 *  would pass for the wrong reason. */
function installStorage() {
  const map = new Map();
  const store = {
    getItem: (k) => (map.has(k) ? map.get(k) : null),
    setItem: (k, v) => map.set(k, String(v)),
    removeItem: (k) => map.delete(k),
    get length() { return map.size; },
    key: (i) => [...map.keys()][i] ?? null,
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

describe('clearing every draft, for sign-out', () => {
  it('leaves no draft behind for the next founder in this tab', () => {
    const store = installStorage();
    writeDraft(DRAFT.DIAGNOSIS, 'one founder half-written answer');
    writeDraft(DRAFT.ONBOARDING, 'and their onboarding one');

    clearAllDrafts();

    // THE POINT. sessionStorage outlives an SPA navigation, and both
    // sign-out paths navigate rather than reload -- so without this the next
    // founder to sign in in this tab met the previous one's unsent words
    // sitting in their composer.
    expect(readDraft(DRAFT.DIAGNOSIS)).toBe('');
    expect(readDraft(DRAFT.ONBOARDING)).toBe('');
    expect(store.size).toBe(0);
  });

  it('clears BOTH surfaces, not every other one', () => {
    const store = installStorage();
    writeDraft(DRAFT.DIAGNOSIS, 'a');
    writeDraft(DRAFT.ONBOARDING, 'b');

    clearAllDrafts();

    // Removing while walking the key index shifts every later key down one
    // and skips alternate entries. With exactly two draft surfaces that bug
    // leaves precisely one behind, and `size` is what catches it.
    expect(store.size).toBe(0);
  });

  it('leaves everything that is not a draft alone', () => {
    const store = installStorage();
    writeDraft(DRAFT.DIAGNOSIS, 'mine');
    // Device-level and unrelated-feature keys share this storage. A
    // sign-out clear-down that took the lot would log the founder out of
    // things nobody asked it to touch.
    store.setItem('splashShown', 'true');
    store.setItem('ally.reconsent_snoozed', '1');

    clearAllDrafts();

    expect(readDraft(DRAFT.DIAGNOSIS)).toBe('');
    expect(store.getItem('splashShown')).toBe('true');
    expect(store.getItem('ally.reconsent_snoozed')).toBe('1');
  });

  it('is a no-op rather than a throw when there is nothing stored', () => {
    installStorage();
    expect(() => clearAllDrafts()).not.toThrow();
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

  it('does not throw on the sign-out clear-down either', () => {
    // This one runs INSIDE logout(). An exception here would leave a founder
    // who pressed Sign Out still signed in -- the one outcome a sign-out
    // path may never produce.
    expect(() => clearAllDrafts()).not.toThrow();

    vi.stubGlobal('sessionStorage', {
      get length() { throw new Error('denied'); },
      key() { throw new Error('denied'); },
      removeItem() { throw new Error('denied'); },
    });
    expect(() => clearAllDrafts()).not.toThrow();
  });
});
