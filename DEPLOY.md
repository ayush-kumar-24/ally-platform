# Deploying Ally

Frontend on Vercel, backend on a persistent host. **In that order — the frontend
is useless until the backend has a URL.**

Last checked against the repo: 18 October 2026.

| | Today |
|---|---|
| Backend | Docker on one AWS EC2 instance, behind WAF + the ALB at `https://api.goxlally.ai`. Deployed by `.github/workflows/backend-deploy.yml` (ECR → SSM → EC2). Full detail: `backend/DEPLOY_AWS.md` |
| Frontend | `app.goxlally.ai`, served through **Vercel** using `frontend/vercel.json` (updated 16 October 2026). `.github/workflows/deploy-frontend.yml` **also** builds the app and syncs it to an S3 bucket on every push to `main`. Which of the two the domain actually serves should be confirmed by the AWS team; see "The existing S3 workflow" below |
| Login | Supabase Auth |
| Database | AWS RDS PostgreSQL (not Supabase) |

## Why not both on Vercel

The API holds a long-lived SQLAlchemy connection pool. Vercel is serverless:
every cold start opens a fresh pool, so concurrent invocations exhaust the
database's connection limit. That failure happened once in development, back
when the database was Supabase's pooler (15 connections, `(EMAXCONNSESSION) max
clients reached`) with only two processes running. Production is now RDS
(`max_connections` 81 on `db.t3.micro`), and the same rule applies.

Use a persistent container for the API, never a serverless one.

---

## 1. Backend first

**Docker on one EC2 instance** — see `backend/DEPLOY_AWS.md` for the full
walkthrough (Dockerfile, ECR, the EC2 runtime, env vars, RDS). Every merge to
`main` that passes Backend CI is deployed by `backend-deploy.yml`; you do not
deploy by hand.

Once it's live, confirm: `GET https://api.goxlally.ai/` returns
`{"status": "running", ...}`, `GET https://api.goxlally.ai/api/v1/health`
returns healthy, and the migrations have run against the production database.

**Migrations do NOT run when the container starts.** The container's `CMD` is
uvicorn only. The deploy workflow runs `alembic upgrade head` once, as the
`migrate` job, in a throwaway container on the EC2 host, over SSM
(`.github/scripts/ssm_run_job.sh` → `backend/scripts/run_ec2_deploy_job.sh`),
from the image about to be deployed, and with the privileged migration
`DATABASE_URL` from Secrets Manager. Only if that succeeds is the live
container replaced. A migration that has not been merged and deployed has not
run.

Other one-offs against production (for instance
`scripts/reset_diagnosis_data.py`) need the same route: a container on the EC2
host, started over SSM. RDS is not reachable from outside the VPC (private
address, 5432 closed). `run_ec2_deploy_job.sh` only runs its fixed whitelist of
deploy jobs, so anything else has to be run by someone with SSM access to the
instance, i.e. the AWS team.

*History:* this section used to describe AWS App Runner, and then
`aws ecs run-task` one-off tasks on ECS Fargate. Both are gone; the ECS
cluster and task definitions were deleted in October 2026. The lesson from
that era still holds: never put `alembic upgrade head` in the container's
startup command, or every container that starts will race the same
migration.

## 2. Frontend on Vercel

1. **Import the repo** in Vercel → New Project.
2. Set **Root Directory** to `frontend`. Everything else is read from
   `frontend/vercel.json`.
3. `frontend/vercel.json` already points its rewrites at
   `https://api.goxlally.ai`. Change it only if the API domain changes.
4. Add environment variables (Project → Settings → Environment Variables):

| Variable | Value |
|---|---|
| `VITE_SUPABASE_URL` | Supabase → Settings → API → Project URL |
| `VITE_SUPABASE_ANON_KEY` | same page, anon/public key |

**Do not set `VITE_API_BASE_URL`.** Leaving it unset keeps
`services/api.js` on its relative `/api/v1` default, which the rewrite in
`vercel.json` proxies to the backend. That keeps the browser same-origin, so no
CORS entry is needed and no third-party-cookie rules apply.

**Do not set `VITE_DEV_FOUNDER_TOKEN`.** It exists so local development can mint
a session without Supabase. In production it would be a way to sign in as an
arbitrary founder by id.

5. Add the Vercel domain as a redirect URL in Supabase → Authentication →
   URL Configuration: `https://<your-domain>/guided/login`. Without it Google
   sign-in returns to a URL Supabase refuses.
6. **Turn on Skew Protection** (Project → Settings → Advanced → Skew
   Protection). Do not skip this — see below.

## Skew Protection — required, and it is a manual toggle

The app is code-split: every route is a separate hashed chunk
(`assets/ProfileBuild-a1b2c3.js`), and a deploy changes every one of those
names. A browser tab that loaded `index.html` **before** a deploy is still
holding the old names, so the next lazy route it navigates to 404s.

That is not theoretical. Guided onboarding is a ~20-minute single-tab session —
by far the longest-lived tab in the product — so it is the one most likely to be
open when a deploy lands, and a founder mid-sign-up was the one who paid for it.
`/guided/login` is in the entry chunk and never goes stale, which is why the
front door can look perfectly healthy while people in the middle of the flow hit
an error card.

With Skew Protection on, Vercel exposes `VERCEL_DEPLOYMENT_ID` to the build,
`vite.config.js` stamps every asset URL with `?dpl=<id>`, and Vercel routes
those requests back to the deployment they came from. The tab finishes its
session on the build it started on; the next full page load picks up the new
one. Nobody sees anything.

Until the toggle is on, the variable is absent, the stamping is skipped, and the
build is byte-for-byte what it was before — so the code side is safe to ship
ahead of it, it simply does nothing. **The toggle is the part that actually
prevents the bug.**

Two layers behind it catch what is left (a deploy landing in the same second, a
dropped connection):

- `src/utils/loadChunk.js` retries once, then reloads the tab into the current
  build. It stamps the attempt in *both* sessionStorage and a URL parameter, so
  browsers that refuse storage get the recovery too — they used to be the only
  ones that never did.
- `src/components/ErrorBoundary.jsx` recognises a stale-chunk failure and says
  "A new version is ready" with Reload as the primary button, instead of
  "Something went wrong", which reads as a broken product.

Crash reports separate the two: `source: 'chunk_load'` in the `/frontend-errors`
log means a deploy caught someone mid-flow; `source: 'error_boundary'` means a
real bug. If `chunk_load` is still appearing after the toggle is on, something
is wrong with the stamping — check that asset URLs in `dist/index.html` carry
`?dpl=`.

## What the rewrite does

`vercel.json` has four rewrites, and the order matters:

1. `/api/:path*` → the backend. Same-origin API calls, no CORS.
2. `/aws-marketplace/register` → the backend's AWS Marketplace registration
   endpoint (added 16 October 2026; see `backend/docs/AWS_MARKETPLACE.md`).
3. `/r/:token` → the backend's public shared-report view.
4. `/((?!.*\.).*)` → `/index.html`. The SPA catch-all. Without it every deep
   link 404s on refresh — react-router owns `/app/report`, but Vercel looks for
   a file there and finds none. The negative lookahead leaves anything
   containing a dot alone so real assets still resolve.

The cost of routing API traffic through Vercel is one extra network hop and the
bandwidth counting against your Vercel plan. The alternative is pointing
`VITE_API_BASE_URL` at the backend directly and adding the Vercel domain to
`CORS_ORIGINS` — fewer hops, more moving parts.

## Which one actually serves the domain

**21 Oct 2026 — VERCEL. Confirmed by the AWS team.** `app.goxlally.ai` is
served by the Vercel project `go-xl1/ally-platform`. There is no CloudFront in
front of it.

The S3 workflow therefore publishes a copy nobody serves, and should be deleted
or disabled -- see "The existing S3 workflow" below, which has been asking this
since 16 October.

An earlier note here said "probably S3". That was wrong, and worth recording
why: it was inferred from the Vercel account this repo's tooling could see,
which holds one unrelated project. The real project lives on a different Vercel
account, which only became visible later from a commit status URL. Inferring
from what you can see, when you cannot see everything, is how that happens.

What prompted the check: a new admin page shipped, the S3 workflow went green,
and the page still returned the app's own 404 -- because `index.html` was served
from cache and still named the previous JS bundle. The workflow had no cache
invalidation step at all. It has one now (`CLOUDFRONT_DISTRIBUTION_ID`, which
warns and carries on when unset), but the underlying question -- whether a CDN
sits in front of the bucket, and which distribution -- is still the AWS team's
to answer.

## The existing S3 workflow

`.github/workflows/deploy-frontend.yml` pushes `frontend/dist` to S3 on every
push to `main` that touches `frontend/`. It passes only `NODE_ENV`, so its
builds have no Supabase keys and no API URL — a site that loads and does
nothing — and it signs in to AWS with stored access keys rather than OIDC.

Vercel (above) and this workflow are both still in the repo. **Confirm with
the AWS team which one `app.goxlally.ai` serves.** If it is Vercel, delete this
workflow or it will keep publishing a broken copy alongside. If it is S3, the
workflow needs the `VITE_*` variables, and the Vercel-only parts of this file
(rewrites, Skew Protection) need replacing.

It also gates on nothing but a successful build. If you keep any CI, add:

```yaml
      - run: npm ci && npm run lint
        working-directory: frontend
```

Several bugs found in development built cleanly and failed at runtime — a
missing import, buttons with no handler. `no-undef` is enabled in
`.oxlintrc.json` and catches the first class.

## Report PDFs need a second container

The report PDF is rendered by **Gotenberg** (headless Chromium), which renders
the exact HTML document the founder reads on screen. That is the whole reason
the PDF matches the page — there is one builder, not two.

Gotenberg is **not optional and not bundled**. Without it, every
`POST /reports/{id}/export` returns 503 with "still being prepared…" *forever*,
because nothing will ever render it. The message is written for a momentary
outage; a permanently missing sidecar makes it a lie.

It runs as a **second Docker container on the same EC2 host** as the backend,
on the Docker network `ally-test-net`, published only on `127.0.0.1:3000`:

| | |
|---|---|
| Image | `gotenberg/gotenberg:8` |
| Container port | `3000` |
| Backend env `GOTENBERG_URL` | the address the backend container reaches it at on that network, set in the EC2 env file (`backend/DEPLOY_AWS.md` §3a) |

Do NOT put Gotenberg behind a load balancer or a public route — it converts
arbitrary HTML to PDF for anyone who can reach it. (On ECS it was a sidecar in
the backend's task definition, reached at `localhost`; that setup is gone.)

Two related settings:

- **`ATTACHMENT_S3_BUCKET`** also stores rendered PDFs. Empty means storage
  no-ops and every download re-renders (~2–4s of Chromium per click). It works,
  it is just wasteful.
- **`PUBLIC_APP_URL`** (`https://app.goxlally.ai`, per
  `backend/docs/SHARE-LINKS-AND-APP-URL.md`) — **set this.** It is the
  origin used to build share links. `/r/<token>` is a *rewrite on the Vercel
  frontend*, not a backend route, so it only resolves against the site's own
  domain. Without this setting, share links fall back to the API's own
  `/api/v1/reports/shared/<token>/view`, which works but is an ugly thing to
  send an investor.

Verify after deploy: `GET /reports/{id}/document` returns HTML, then
`POST /reports/{id}/export` returns `application/pdf` with header
`X-PDF-Renderer: gotenberg`. Anything else in that header means a second
renderer has grown back.

## Google Calendar sync (Plan Your Day)

Dated tasks become events on the founder's own Google Calendar, with a popup
reminder 30 minutes before. That popup comes from Google Calendar itself; it is
separate from Ally's own email and in-app notifications.

**Unset means the feature is invisible, not broken.** The Connect button does
not render, tasks save exactly as before, and nothing errors. Configure it only
when you want it live.

Three settings, all on the backend:

| Setting | Value |
|---|---|
| `GOOGLE_OAUTH_CLIENT_ID` | From a **Web application** OAuth client in Google Cloud Console |
| `GOOGLE_OAUTH_CLIENT_SECRET` | Same client |
| `GOOGLE_OAUTH_REDIRECT_URI` | `https://api.goxlally.ai/api/v1/calendar/callback` — must match the console entry **exactly** |
| `CALENDAR_TOKEN_KEY` | Fernet key encrypting stored tokens (below) |
| `PUBLIC_APP_URL` | Already needed for share links; the OAuth callback redirects here too |

Generate the encryption key once and treat it like `SECRET_KEY`:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

**Rotating `CALENDAR_TOKEN_KEY` invalidates every stored connection** — existing
tokens can no longer be decrypted and every founder has to reconnect. There is
no silent fallback to plaintext: a missing or malformed key disables the feature
rather than writing refresh tokens to the database in the clear.

In Google Cloud Console the OAuth client needs the **Google Calendar API**
enabled and the scope `.../auth/calendar.events` on its consent screen. That
scope is narrower than the `calendar` scope the discovery-booking service
account uses — it permits managing events, not reading every calendar the
founder can see. While the consent screen is in "Testing", only accounts listed
as test users can connect; publishing it is what opens it to everyone.

This is entirely separate from the `GOOGLE_CALENDAR_*` service-account settings
above, which act on GoXL's own calendar for discovery calls. Different account,
different calendar, different auth model — do not reuse credentials between them.

## Before you call it done

- [ ] `GET https://api.goxlally.ai/api/v1/health` returns healthy (`/openapi.json`
      and `/docs` are switched off in production, so do not use them as a check)
- [ ] The Gotenberg container is running on the EC2 host, and
      `POST /reports/{id}/export` returns a real PDF (not 503)
- [ ] A share link (`/r/<token>`) opens the report for a signed-OUT browser
- [ ] The deploy run's `migrate` job succeeded (see §1 — migrations never run
      on container start)
- [ ] Google sign-in completes and lands on `/guided/welcome`
- [ ] A deep link (`/app/report`) survives a hard refresh
- [ ] The onboarding → diagnosis → report → tour → dashboard journey completes
- [ ] Sign out returns you to the landing page and a refresh does not restore
      the session
- [ ] 375px wide: no horizontal scroll on `/app`, `/app/report`, `/app/plan`
