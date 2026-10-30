/**
 * Product analytics events, sent to Google Analytics only.
 *
 * NOTHING LOADS OR SENDS UNLESS THE FOUNDER ALLOWED ANALYTICS. `window.gtag`
 * exists only after cookieUtils.initializeAnalytics() ran, which happens only
 * on an analytics "yes" in the cookie banner AND with VITE_GA_MEASUREMENT_ID
 * set. Without both, every call below is a no-op.
 *
 * No ad tag, ever (see the note at the top of cookieUtils.js). Ad conversions
 * -- signup and purchase only -- are reported server-side instead, by
 * backend/app/integrations/meta_capi.py, and only for founders who allowed
 * marketing.
 *
 * Never pass answers, names, emails or anything from a diagnosis as a
 * parameter: event names and small descriptive values only.
 */
export function track(eventName, params = {}) {
  try {
    if (typeof window === 'undefined' || typeof window.gtag !== 'function') return;
    window.gtag('event', eventName, params);
  } catch {
    // Analytics must never break the product.
  }
}

/** Rupees from paise, as GA4 expects a plain number for `value`. */
export function rupees(paise) {
  const n = Number(paise);
  return Number.isFinite(n) ? Math.round(n) / 100 : undefined;
}
