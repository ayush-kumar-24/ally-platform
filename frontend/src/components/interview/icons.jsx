/**
 * components/interview/icons.jsx — line icons for phase notices and final cards.
 */

/** Line icons for notices and the final card -- emoji rendered differently on
    every platform and clashed with the rest of the product's line iconography. */
const svg = (d) => <svg viewBox="0 0 24 24" aria-hidden="true">{d}</svg>;
export const ICONS = {
  check: svg(<path d="M5 12.5l4.2 4.2L19 7" />),
  target: svg(<><circle cx="12" cy="12" r="8.5" /><circle cx="12" cy="12" r="4.5" /><circle cx="12" cy="12" r="1" /></>),
  dna: svg(<path d="M7 3c0 6 10 6 10 12M17 3c0 6-10 6-10 12M7 21c0-2 1.5-3.5 3.5-4.5M17 21c0-2-1.5-3.5-3.5-4.5M8.5 7h7M8.5 11h7" />),
  report: svg(<><path d="M7 3h7l4 4v14H7z" /><path d="M14 3v4h4M10 12h5M10 16h5" /></>),
  compass: svg(<><circle cx="12" cy="12" r="9" /><path d="M15.5 8.5l-2 5-5 2 2-5z" /></>),
  lock: svg(<><rect x="5" y="11" width="14" height="10" rx="2" /><path d="M8 11V8a4 4 0 018 0v3" /></>),
  pause: svg(<><circle cx="12" cy="12" r="9" /><path d="M10 9v6M14 9v6" /></>),
};
