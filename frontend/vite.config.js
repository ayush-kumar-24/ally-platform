import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

/* Version-stamp every built asset so a tab opened before a deploy can still
   fetch the chunks it is holding names for.
 *
 * This is the CURE for the stale-chunk error card (utils/loadChunk.js and
 * ErrorBoundary handle the symptom). The app is code-split, chunk file names
 * carry a content hash, and the moment a new build goes live the old names
 * stop resolving -- so a founder who opened onboarding before the deploy and
 * clicks "Continue" after it asks for a file that no longer exists.
 *
 * With `?dpl=<deployment id>` on every asset URL and Vercel's Skew Protection
 * enabled, Vercel routes that request back to the deployment it came from, and
 * the old chunk is still served. The tab finishes its session on the build it
 * started on; the next full page load picks up the new one.
 *
 * IMPORTANT: this only takes effect once Skew Protection is switched on for
 * the project (Vercel -> Project -> Settings -> Advanced). That toggle is also
 * what exposes VERCEL_DEPLOYMENT_ID to the build -- so until it is on, the
 * variable is absent, `experimental` stays undefined, and the build is byte-
 * for-byte what it is today. Landing this ahead of the toggle is safe; it just
 * does nothing yet.
 */
const deploymentId = process.env.VERCEL_DEPLOYMENT_ID

/**
 * Stamp the chunk-to-chunk import specifiers too.
 *
 * `renderBuiltUrl` below does NOT reach these, and that gap is the whole
 * reason this plugin exists. Vite routes ASSET references through it -- the
 * <script> in index.html, url() in CSS, and the preload list inside
 * __vite__mapDeps -- but the ES module specifier that actually fetches a lazy
 * chunk is emitted by Rollup as a plain relative path and never passes
 * through. A production build therefore came out mixed:
 *
 *     <script src="/assets/index-Cyqje68V.js?dpl=dpl_8FePn...">   stamped
 *     import("./PlatformLayout-DfhBTNec.js")                       NOT stamped
 *
 * which is exactly what a founder's crash report showed. Two consequences,
 * both bad:
 *
 * 1. SKEW. The stamp is what pins a request to the deployment the tab was
 *    loaded from. Unstamped, every lazily-loaded chunk is served by whatever
 *    deployment is CURRENT instead -- so a tab opened before a deploy runs
 *    the old entry bundle and then pulls new chunks into it. Two builds in
 *    one page, which breaks in whatever way their differences happen to
 *    break. The entry point was pinned and everything behind it was not,
 *    which is close to the worst of both: the failure only appears after a
 *    deploy, on pages a founder had already opened.
 *
 * 2. DOUBLE FETCH. The preload says /assets/X.js?dpl=... and the import says
 *    ./X.js. Different URLs, so the browser never matches them up: the
 *    modulepreload is wasted and the chunk is fetched a second time. Every
 *    lazy chunk, every navigation.
 *
 * Rewriting is deliberately conservative: a specifier is only touched when
 * the file it names is actually a chunk in this bundle. The names carry a
 * content hash, so matching one by accident inside unrelated string data is
 * not a realistic risk, and anything already stamped cannot match (the
 * pattern requires the closing quote immediately after `.js`).
 *
 * generateBundle rather than renderChunk: every filename is final by then, so
 * the set of real chunk names is exact. No sourcemaps are emitted in this
 * build, so editing the code here invalidates nothing. It has to be the LAST
 * generateBundle to run, though -- see the hook below.
 */
function stampChunkImports(id) {
  return {
    name: 'ally-stamp-chunk-imports',
    enforce: 'post',
    // `order: 'post'` is load-bearing, not tidiness. Vite's own
    // build-import-analysis rewrites the `__vite__preload` markers in
    // generateBundle too, and it resolves each lazy chunk's dependency list --
    // crucially the CSS it imports -- by looking the import specifier up in the
    // bundle by name. Stamp the specifiers before it runs and every lookup
    // misses: `assets/AdminLayout-BR6WVO2B.js?dpl=...` is not a key in the
    // bundle, so the dep list comes out `[]` and the route's stylesheet is
    // never emitted into the page. That is what took the admin panel down to
    // unstyled HTML in production while it looked perfect locally, where no
    // deployment id is set and this plugin never loads.
    generateBundle: {
      order: 'post',
      handler(_options, bundle) {
        const chunkNames = new Set(
          Object.keys(bundle)
            .filter((file) => file.endsWith('.js'))
            .map((file) => file.split('/').pop()),
        )
        let stamped = 0
        for (const file of Object.values(bundle)) {
          if (file.type !== 'chunk') continue
          file.code = file.code.replace(
            /(["'`])(\.{1,2}\/)([A-Za-z0-9_.-]+\.js)\1/g,
            (whole, quote, prefix, name) => {
              if (!chunkNames.has(name)) return whole
              stamped += 1
              return `${quote}${prefix}${name}?dpl=${id}${quote}`
            },
          )
        }
        this.info(`stamped ${stamped} chunk import specifiers with ?dpl=${id}`)
      },
    },
  }
}

/* WHAT IS ACTUALLY LIVE.
 *
 * Yesterday a new admin page returned "page not found" on a deploy the
 * workflow had marked SUCCESS -- the files were in the bucket and the browser
 * was running an older build. Nobody could tell which build was live, so the
 * first ten minutes went on "is it deployed?" rather than on the cause.
 *
 * Baked in at build time, so it describes the build the viewer is holding
 * rather than whatever the server last pushed. Unknown locally and in any
 * build where the CI does not pass these through -- "unknown" being the
 * honest answer there, not a guess.
 */
// VERCEL_GIT_COMMIT_SHA FIRST, because Vercel is what builds the live site.
// This originally read only the two below -- VITE_BUILD_SHA, set by our S3
// workflow, and GITHUB_SHA, set by Actions -- which meant the stamp would have
// been blank on production and present on a copy nobody serves. Exactly the
// wrong way round, and a stamp that is blank where you need it is worse than
// no stamp, because it reads as "no build info" rather than "wrong plumbing".
const buildSha = process.env.VERCEL_GIT_COMMIT_SHA
  || process.env.VITE_BUILD_SHA
  || process.env.GITHUB_SHA
  || ''
const buildTime = new Date().toISOString()

export default defineConfig({
  define: {
    __BUILD_SHA__: JSON.stringify(buildSha.slice(0, 7)),
    __BUILD_TIME__: JSON.stringify(buildTime),
  },
  plugins: [
    react(),
    tailwindcss(),
    // Only when Vercel gives us a deployment id -- same condition as the
    // `experimental` block below, so a local build stays byte-for-byte what
    // it is today.
    ...(deploymentId ? [stampChunkImports(deploymentId)] : []),
  ],
  ...(deploymentId
    ? {
        experimental: {
          // `filename` is the asset's path inside dist ("assets/Foo-a1b2.js").
          // An absolute URL is correct here because base is "/" -- and it has
          // to be absolute, since the same stamped URL is emitted into CSS and
          // into nested chunks, which resolve relative paths differently.
          renderBuiltUrl(filename) {
            return `/${filename}?dpl=${deploymentId}`
          },
        },
      }
    : {}),
  /* Vitest's scope, stated rather than inherited.
   *
   * Its default include is `**​/*.{test,spec}.?(c|m)[jt]s?(x)`, which also
   * matches the Playwright specs in ./e2e -- and those import
   * `@playwright/test`, so `npm test` collected them and failed four files
   * before running a single unit test. Pinning the include to src/ keeps the
   * two runners from reaching into each other: `npm test` is the fast unit
   * suite, `npm run test:e2e` drives a browser (see e2e/README.md).
   */
  test: {
    include: ['src/**/*.{test,spec}.{js,jsx,ts,tsx}'],
  },
  server: {
    // Proxy API calls to the FastAPI backend so the browser talks same-origin
    // (no CORS in dev). With this, VITE_API_URL can be the relative "/api/v1".
    proxy: {
      // Target is env-driven so the port can move without editing this file
      // (port 8000 is taken by another local project on some machines).
      //
      // 127.0.0.1 rather than localhost, deliberately. Node 18+ resolves
      // localhost to ::1 first, uvicorn binds IPv4 only unless told otherwise,
      // and the proxy then answers every /api call with a 502 that looks like
      // the backend is down when it is running perfectly.
      '/api': {
        target: process.env.VITE_BACKEND_URL || 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      // The dev twin of vercel.json's AWS Marketplace rewrite: AWS form-POSTs
      // the buyer here, and only the API can read a form body.
      '/aws-marketplace/register': {
        target: process.env.VITE_BACKEND_URL || 'http://127.0.0.1:8000',
        changeOrigin: true,
        rewrite: () => '/api/v1/aws-marketplace/register',
      },
    },
  },
})
