/**
 * The app scales with the screen, as one piece -- the website's rule.
 *
 * Every screen in /app was drawn at 1440 x 900 in fixed pixels, so a 1280 x 720
 * laptop got the same 15px text, 248px sidebar and 80px card padding as a
 * 1920 x 1080 monitor: cramped on one, lost in empty space on the other.
 * Rewriting twenty stylesheets into a fluid unit would take weeks and miss the
 * pixel values in inline styles; scaling the whole app does the same job in
 * one place.
 *
 *   scale = min(width / 1440, height / 900), held between 0.875 and 1.3125
 *
 * -- the same numbers the home page uses for its root font size (14px..21px
 * around 16px), so the site and the app grow and shrink together. Whichever of
 * width and height is tighter wins, so a short wide laptop still fits its
 * height. Below 1101px wide the scale is 1: tablets and phones have their own
 * layouts, which are not this file's business.
 *
 * Applied as CSS `zoom` on <html> while the app is mounted (PlatformLayout),
 * with the number also kept in --app-z for the few rules that size things from
 * the viewport (100svh and friends), which have to be divided back out or the
 * shell would come up short on a small screen and spill on a large one.
 */
export const FIT = { width: 1440, height: 900, min: 0.875, max: 1.3125, from: 1101 };

export function fitScale(w = window.innerWidth, h = window.innerHeight) {
  if (w < FIT.from) return 1;
  const s = Math.min(w / FIT.width, h / FIT.height);
  return Math.round(Math.min(FIT.max, Math.max(FIT.min, s)) * 1000) / 1000;
}

/** The zoom currently on the page (1 when none). Code that positions things
 *  with getBoundingClientRect() / innerWidth -- which report screen pixels --
 *  divides by this to get back to the page's own CSS pixels. */
export function appZoom() {
  if (typeof document === 'undefined') return 1;
  const z = parseFloat(document.documentElement.style.getPropertyValue('--app-z'));
  return z > 0 ? z : 1;
}

/** Turns the scaling on for as long as the returned function is not called. */
export function startAppFit() {
  const root = document.documentElement;
  let raf = 0;
  const apply = () => {
    raf = 0;
    const z = fitScale();
    root.style.setProperty('--app-z', String(z));
    root.style.zoom = z === 1 ? '' : String(z);
  };
  const onResize = () => { if (!raf) raf = requestAnimationFrame(apply); };
  root.classList.add('app-fit');
  apply();
  window.addEventListener('resize', onResize);
  return () => {
    window.removeEventListener('resize', onResize);
    if (raf) cancelAnimationFrame(raf);
    root.classList.remove('app-fit');
    root.style.removeProperty('--app-z');
    root.style.zoom = '';
  };
}
