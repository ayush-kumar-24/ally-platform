/**
 * services/consents.js — consent persistence.
 *
 * Wraps POST/GET /consents. Pages import from here, never from api.js directly,
 * so the wire format and the "what version is current" rule live in one place.
 *
 * The versions below MUST match app/consents/defaults.py on the backend and the
 * version tag rendered next to the checkbox. Bump all three together when the
 * Terms or Privacy Policy materially changes — the backend then reports
 * `needs_reconsent: true` for everyone who agreed to the older text.
 */

import { get, post } from './api';

export const CURRENT_VERSIONS = {
  terms: '1.1',
  privacy: '1.2',
};

/** Consent captured before an authenticated identity exists, awaiting flush. */
const PENDING_KEY = 'ally.pending_consent';

/**
 * Persist a consent record for the signed-in founder.
 *
 * @param {{ agreeTerms: boolean, agreeDiagnosis: boolean, ageConfirmed: boolean }} choices
 * @returns {Promise<object>} the stored consent record
 * @throws {ApiError} 422 if terms weren't accepted or a version is malformed
 */
export function recordConsent({ agreeTerms, agreeDiagnosis, ageConfirmed }) {
  return post('/consents', {
    terms_version: CURRENT_VERSIONS.terms,
    privacy_version: CURRENT_VERSIONS.privacy,
    agree_terms: agreeTerms,
    agree_diagnosis: agreeDiagnosis,
    // Stored alongside the consent so the attestation carries the same
    // timestamp and document versions as the rest of it.
    age_confirmed: ageConfirmed,
  });
}

/** Current consent + full history + whether re-consent is due. */
export function getConsents() {
  return get('/consents');
}

/**
 * Re-accept the CURRENT documents, carrying the founder's existing choices
 * forward.
 *
 * Called when `needs_reconsent` is true -- the founder agreed to an older
 * version of the Terms or Privacy Policy and has now been shown the new one.
 *
 * WHAT THIS MUST NOT DO is quietly reset anything. A new ledger row is a
 * complete statement of what the founder agrees to, so posting defaults here
 * would revoke the optional diagnosis consent of everyone who re-accepts a
 * wording change -- a silent opt-out nobody asked for. Their existing
 * `agree_diagnosis` is read back and carried across.
 *
 * `age_confirmed` is passed through AS IS, including null. Null means the
 * question was never put to them, and sending `true` would manufacture an
 * attestation they never made -- the one thing a consent record exists to
 * rule out.
 */
export async function acceptUpdatedPolicies() {
  const status = await getConsents();
  const current = status?.current ?? {};
  return recordConsent({
    agreeTerms: true,
    agreeDiagnosis: Boolean(current.agree_diagnosis),
    ageConfirmed: current.age_confirmed ?? null,
  });
}

/**
 * Record diagnosis consent for a founder who is giving it AFTER signup.
 *
 * Why this exists: the Welcome screen asks for diagnosis consent again when
 * the founder did not tick it at signup, and it used to answer its own
 * question -- it set `diagnosisConsent: true` on the in-memory user and
 * navigated on, without ever posting to /consents. The founder saw consent
 * given; the ledger never heard about it. Nothing noticed until
 * POST /diagnosis/start, the one route gated by `require_diagnosis_consent`,
 * refused with 403 -- after the founder had answered the whole Founder DNA
 * interview and the current-problem phase, because neither of those is gated
 * by it.
 *
 * Reads the stored record first and carries its other fields across, for the
 * same reason `acceptUpdatedPolicies` does: a ledger row is a complete
 * statement of what the founder agrees to, so posting defaults would revoke
 * or manufacture the rest of it. `age_confirmed` passes through AS IS,
 * including null.
 *
 * @returns {Promise<object>} the stored consent record
 */
export async function grantDiagnosisConsent() {
  const status = await getConsents();
  const current = status?.current ?? {};
  return recordConsent({
    // Always true, and it has to be: the service refuses to store a record
    // with `agree_terms` false (TermsNotAcceptedError), so every record that
    // exists already has it true -- and when NO record exists, which is the
    // state this function exists to repair, there is nothing to carry across.
    // Reading it back with Boolean(current.agree_terms) therefore sent false
    // for precisely the founders who need this, and the write 422'd.
    //
    // True is also the accurate value, not a convenience: the terms checkbox
    // is required to create an account at all, which is why signup posts
    // `agreeTerms: true` unconditionally (Login.jsx).
    agreeTerms: true,
    agreeDiagnosis: true,
    // Still carried across AS IS, including null -- unlike the terms, nothing
    // about having an account attests to this one, and sending true would
    // manufacture a statement the founder never made.
    ageConfirmed: current.age_confirmed ?? null,
  });
}

// ── Deferred capture ─────────────────────────────────────────────────────────
// Consent is collected on the login screen — i.e. potentially before the backend
// knows who the founder is. Rather than drop it, we hold it locally and flush it
// once a session exists. This keeps the moment of consent truthful: what the user
// actually ticked, at the time they ticked it.

/**
 * Hold a consent locally until a session exists to attach it to.
 *
 * `email` IS NOT OPTIONAL IN PRACTICE, and is the whole fix for a real
 * mis-attribution: this record is captured on the login screen, before anyone
 * is authenticated, and it survives both sign-out and a closed tab. It used to
 * carry no idea of WHOSE consent it was, and `flushPendingConsent()` sent it on
 * behalf of whoever signed in next on that browser. So a founder whose flush
 * failed (offline, a 500) left their choices -- and their original
 * `capturedAt` -- to be written into the NEXT founder's consent ledger and
 * displayed back as that founder's own attestation. A consent record naming
 * someone who never gave it is the one thing this ledger exists to prevent.
 *
 * Stamping it with the address that gave it means the flush can check rather
 * than assume. Normalised the same way every auth call normalises an email
 * (trim + lowercase), so a capital letter on the login form cannot make a
 * founder's own consent look like someone else's.
 */
export function savePendingConsent(choices, email) {
  localStorage.setItem(PENDING_KEY, JSON.stringify({
    ...choices,
    email: normalizeEmail(email),
    capturedAt: new Date().toISOString(),
  }));
}

export function getPendingConsent() {
  try {
    return JSON.parse(localStorage.getItem(PENDING_KEY) || 'null');
  } catch {
    return null;
  }
}

export function clearPendingConsent() {
  localStorage.removeItem(PENDING_KEY);
}

function normalizeEmail(value) {
  return typeof value === 'string' ? value.trim().toLowerCase() : null;
}

/**
 * Send a locally-held consent to the backend, but only if it belongs to the
 * founder who just signed in. Safe to call on every app start and after
 * sign-in: it no-ops when there is nothing pending, and the backend is
 * idempotent, so a re-send can't create a duplicate ledger entry.
 *
 * `signedInEmail` is the address the founder just authenticated with -- taken
 * from the login form, not from `founder.email`, which can itself be a
 * synthesized "<raw token>@ally.local" placeholder for a founder who has not
 * provisioned yet (see Login.jsx) and would never match anything.
 *
 * THREE OUTCOMES, and the two that are not "send it" both matter:
 *
 *   - stamped with this founder's address -> flush it. The normal path: nearly
 *     every new sign-up lands here, because recordConsent() on the login
 *     screen has no session to authenticate with and is expected to fail.
 *   - stamped with SOMEONE ELSE's address -> leave it exactly where it is.
 *     Not sent, and not deleted either: it is still a real statement that
 *     founder made, and they may well sign in on this browser again, at which
 *     point it flushes correctly. Writing it here would be the mis-attribution
 *     described on savePendingConsent().
 *   - no stamp at all -> discard it. Only records written before this stamping
 *     existed can look like this, and there is no way left to tell whose they
 *     are. Between losing a consent record and manufacturing a false one, the
 *     false one is worse: the founder is re-prompted by the onboarding form or
 *     ReconsentGate and can give it again, whereas an attestation attributed
 *     to the wrong person is a compliance claim nobody made and nothing would
 *     ever correct.
 *
 * @returns {Promise<object|null>} the stored record, or null if nothing was sent
 */
export async function flushPendingConsent(signedInEmail) {
  const pending = getPendingConsent();
  if (!pending) return null;

  if (!pending.email) {
    clearPendingConsent();
    return null;
  }
  if (pending.email !== normalizeEmail(signedInEmail)) return null;

  const record = await recordConsent(pending); // throws → keep it pending, retry later
  clearPendingConsent();
  return record;
}

// ── Cookie choice ────────────────────────────────────────────────────────────
// The banner ENFORCES the choice immediately and locally -- that part never
// depended on the server and still does not. What this adds is the RECORD:
// localStorage is per-device and vanishes when someone clears site data, so it
// cannot answer "what did this founder choose, and when". DPDP expects a Data
// Fiduciary to be able to demonstrate consent.
//
// Deferred for the same reason the terms consent is: the banner can be answered
// before anyone signs in, and the row is founder-scoped. Held locally, flushed
// when a session exists, with the ORIGINAL timestamp preserved.

const PENDING_COOKIES_KEY = 'ally_pending_cookie_choice';

/** Post one cookie choice. Requires a session. */
export function recordCookieChoice({ analytics, marketing, functional, bannerAction, chosenAt }) {
  return post('/cookie-preferences', {
    analytics: Boolean(analytics),
    marketing: Boolean(marketing),
    functional: Boolean(functional),
    banner_action: bannerAction,
    chosen_at: chosenAt,
  });
}

/**
 * Record the choice if we can, hold it if we cannot.
 *
 * Never throws and never blocks the banner closing: enforcement already
 * happened client-side, and a founder must not be stuck behind a consent
 * dialog because our API had a bad moment.
 */
export async function syncCookieChoice(choice) {
  const payload = { ...choice, chosenAt: choice.chosenAt || new Date().toISOString() };
  try {
    await recordCookieChoice(payload);
    localStorage.removeItem(PENDING_COOKIES_KEY);
  } catch {
    try {
      localStorage.setItem(PENDING_COOKIES_KEY, JSON.stringify(payload));
    } catch { /* private mode, quota -- the local choice still stands */ }
  }
}

/** Send a held cookie choice once a session exists. Safe to call on every start. */
export async function flushPendingCookieChoice() {
  let pending = null;
  try {
    pending = JSON.parse(localStorage.getItem(PENDING_COOKIES_KEY) || 'null');
  } catch { return null; }
  if (!pending) return null;
  try {
    const saved = await recordCookieChoice(pending);
    localStorage.removeItem(PENDING_COOKIES_KEY);
    return saved;
  } catch {
    return null;      // keep it pending, try again next start
  }
}
