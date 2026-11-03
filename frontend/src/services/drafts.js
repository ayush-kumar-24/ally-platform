/**
 * services/drafts.js — the half-written answer, kept across a view switch.
 *
 * WHY THIS EXISTS. The workspace is two destinations now: Ally's conversation
 * and the Compass. A founder is meant to be able to look at one while
 * part-way through the other. React unmounts the page they leave, so the text
 * sitting in the composer -- typed, not yet sent -- went with it. Everything
 * they had ALREADY sent was safe (the session lives on the server, which is
 * what makes resume work at all); the paragraph they were still writing was
 * not. Losing that is losing their work, whatever the server thinks.
 *
 * SESSION STORAGE, AND THAT IS THE HONEST SCOPE. This is a convenience for
 * one tab, not persistence:
 *
 *   - it survives a route change and a reload, which is what it is for
 *   - it does NOT survive closing the tab, and does not reach another device
 *   - nothing here is sent to the server, so nothing here is "saved" in the
 *     sense the product uses that word anywhere else
 *
 * So no UI built on this may tell a founder their draft is saved. The
 * composers say "saved as you go" about ANSWERS, which is true and is the
 * server's doing; they say nothing about drafts.
 *
 * WRAPPED IN TRY/CATCH, every call. Storage access does not return null in
 * Safari's Lock Mode or in a blocked third-party context -- it throws. At
 * module scope or in a render path that exception takes the whole screen
 * down, which is a far worse outcome than losing a draft.
 */

const PREFIX = 'ally_draft:';

/** Distinct surfaces, so the diagnosis composer and the onboarding composer
 *  never hand each other a half-written answer to a different question. */
export const DRAFT = {
  DIAGNOSIS: 'diagnosis',
  ONBOARDING: 'onboarding',
};

/** The stored draft for `key`, or '' when there is none (or storage is shut). */
export function readDraft(key) {
  try {
    return sessionStorage.getItem(PREFIX + key) || '';
  } catch {
    return '';
  }
}

/**
 * Keep `text` for `key`. Empty text REMOVES the entry rather than storing an
 * empty string, so a founder who clears the box does not come back to find
 * the composer insisting it has something for them.
 */
export function writeDraft(key, text) {
  try {
    if (text) sessionStorage.setItem(PREFIX + key, text);
    else sessionStorage.removeItem(PREFIX + key);
  } catch {
    /* The draft is not kept. The composer still works; nothing is broken. */
  }
}

/** Drop the draft once its answer has actually been sent. */
export function clearDraft(key) {
  writeDraft(key, '');
}

/**
 * Drop EVERY draft in this tab, whatever surface it belongs to.
 *
 * For sign-out. A draft is one founder's unsent words, and sessionStorage
 * outlives an SPA navigation, so without this the next founder to sign in in
 * the same tab met the previous one's half-written answer sitting in their
 * composer. Called from services/founderScope.js, which owns the full list of
 * what a sign-out has to forget.
 *
 * Keys are collected before anything is removed: removing during the index
 * walk shifts every key after the one removed, which silently skips alternate
 * entries -- the classic mutate-while-iterating bug, and with two draft
 * surfaces it would have left exactly one of them behind.
 */
export function clearAllDrafts() {
  try {
    const keys = [];
    for (let i = 0; i < sessionStorage.length; i += 1) {
      const key = sessionStorage.key(i);
      if (key?.startsWith(PREFIX)) keys.push(key);
    }
    keys.forEach((key) => sessionStorage.removeItem(key));
  } catch {
    /* Storage blocked or unavailable: there is nothing stored to clear. */
  }
}
