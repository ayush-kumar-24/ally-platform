# Deploying Ally

Frontend on Vercel today, moving to AWS S3 + CloudFront (section 3); backend on
a persistent host. **Backend first — the frontend is useless until the backend
has a URL.**

Last checked against the repo: 27 October 2026.

| | Today |
|---|---|
| Backend | Docker on one AWS EC2 instance, behind WAF + the ALB at `https://api.goxlally.ai`. Deployed by `.github/workflows/backend-deploy.yml` (ECR → SSM → EC2). Full detail: `backend/DEPLOY_AWS.md` |
| Frontend | `app.goxlally.ai` is served by **Vercel** (`go-xl1/ally-platform`, deployment `dpl_8j7zKJpRshJkdHmo529RLrKRroom`, commit `d866a6f`). Vercel blocks newer production deploys (Hobby plan; see section 3). Replacement prepared: S3 + CloudFront via `infra/frontend-hosting/template.yaml` and `.github/workflows/deploy-frontend.yml`, not live until the DNS cutover in section 3 |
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

## 2. Frontend on Vercel (current host; the rollback target after cutover)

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

## 3. Frontend on AWS (S3 + CloudFront) — replacing Vercel

**Status, 27 Oct 2026: prepared, not live.** Production is still Vercel
deployment `dpl_8j7zKJpRshJkdHmo529RLrKRroom` (commit `d866a6f`, PR #302). Until
the Route 53 record for `app.goxlally.ai` changes, nothing below affects what
visitors see.

### Why

Vercel blocks every production deploy from `main` merged by anyone other than
the Vercel account owner: the project is on **Hobby**, and Hobby does not allow
collaborators on private repositories. Every merge since 26 Oct (PRs #318–#323,
merged by `aarya-1424`) is `BLOCKED`. Hobby is also limited to personal,
non-commercial use, which a paid product does not fit. So the options were
Vercel Pro or AWS, and AWS is close to free at our traffic (see Cost).

*History, kept because it was wrong once:* a note here used to say the domain
was "probably S3". On 21 Oct the AWS team confirmed it is Vercel, with no
CloudFront in front of it. That conclusion had been drawn from the one Vercel
account the tooling could see; the real project was on another. Don't infer
the hosting from what you can see. Check DNS (`app` is a CNAME to
`*.vercel-dns-017.com` today) and the response's `server` header.

### What it is

| Piece | Where |
|---|---|
| Bucket, distribution, edge functions, security headers, certificate, deploy IAM policy | `infra/frontend-hosting/template.yaml` (CloudFormation, one stack) |
| Tests for the edge functions | `node infra/frontend-hosting/test-functions.mjs` |
| Build, test, upload, invalidate, verify | `.github/workflows/deploy-frontend.yml` (every push to `main` touching `frontend/`, or run by hand) |
| PR checks for the two above | `.github/workflows/frontend-hosting-ci.yml` |

The stack creates a **new** private bucket and a **new** distribution. It does
not touch the API, any CloudFront distribution in front of the API, or the
bucket the old workflow synced to. That bucket only ever held builds without
the Supabase keys, and it can be retired once this is live.

**`vercel.json`, route by route.** Everything it does has an equivalent:

| `vercel.json` | CloudFront | Notes |
|---|---|---|
| `/api/:path*` → `api.goxlally.ai/api/:path*` | Behavior `/api/*` → origin `api.goxlally.ai` | All methods. Authorization, cookies and query strings forwarded; nothing cached. `Host` is the API's own name, as with Vercel |
| `/aws-marketplace/register` → `/api/v1/aws-marketplace/register` | Behavior + function `marketplace-rewrite` | AWS's form POST and the backend's 303 pass through unchanged |
| `/r/:token` → `/api/v1/reports/shared/:token/view` | Behavior `/r/*` + function `shared-report-rewrite` | `/r/a/b` (not a token) is a plain 404 instead of the SPA |
| `/((?!.*\.).*)` → `/index.html` | Default behavior + function `spa-rewrite` | Not custom error pages, which would hide the API's own 403/404 |
| Security headers on `/(.*)` | Response headers policy | Same values. Backend-set headers win |
| Cache-Control per path | Written on each S3 object by the workflow | `/assets/*` one year immutable; png/svg/mp4/webmanifest one day; the rest, including `index.html`, revalidated every time |

**Sign-in:** unchanged. The Supabase URL and anon key are baked in at build
time from GitHub secrets, and the workflow refuses to deploy a bundle that
doesn't contain them. Supabase redirect URLs need no change because the domain
stays `app.goxlally.ai`. The refresh cookie is host-only
(`REFRESH_COOKIE_DOMAIN` empty) and goes through `/api` exactly as before.

**Client IPs:** CloudFront appends the visitor's address to `X-Forwarded-For`
and the ALB appends CloudFront's: two hops, the same shape Vercel's proxy
produces today. This matches the backend default `TRUSTED_PROXY_HOPS=2`. **If
`api.goxlally.ai` is itself behind a CloudFront distribution, there are three
hops, and rate limits would key on a CloudFront edge address.** The AWS team
confirms which (step A1).

### Who does what

**AWS administrator**

- **A1. Confirm before building.** Answers go in the cutover ticket.
  1. What `api.goxlally.ai` resolves to: the ALB directly, or a CloudFront
     distribution? This decides `TRUSTED_PROXY_HOPS` (above). Do not reuse or
     invalidate the API's distribution for the frontend.
  2. CAA records on `goxlally.ai`, if any, must allow `amazon.com`, or ACM
     cannot issue the certificate.
  3. The ALB/WAF must accept requests from CloudFront. If anything allow-lists
     Vercel's addresses, add the CloudFront origin-facing managed prefix list.
  4. Optional: an AWS Support quota increase for the origin response timeout
     (default limit 60 s, up to 180 s). See Risks.
- **A2. Deploy the stack.** It lands in us-east-1 because it creates the
  certificate, and CloudFront only accepts us-east-1 certificates:

  ```bash
  aws cloudformation deploy --region us-east-1 \
    --stack-name goxl-ally-frontend \
    --template-file infra/frontend-hosting/template.yaml \
    --capabilities CAPABILITY_IAM \
    --parameter-overrides HostedZoneId=<goxlally.ai hosted zone id>
  ```

  Route 53 only gets the ACM validation record (`_<hash>.app.goxlally.ai`).
  `app.goxlally.ai` keeps resolving to Vercel.
- **A3. Attach** the stack output `DeployPolicyArn` to the IAM user whose keys
  are in the `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` secrets. The policy
  allows List and Put on the new bucket, and Get, CreateInvalidation and
  GetInvalidation on the new distribution. Nothing else, and no delete.
- **A4. Hand over** the outputs `BucketName`, `BucketRegion`, `DistributionId`
  and `DistributionDomainName`. None of them is a credential.

**GitHub / Vercel owner**

- **G1. Set or update the repository secrets.** Values never go in the repo:

  | Secret | Value | Status |
  |---|---|---|
  | `S3_BUCKET_NAME` | stack output `BucketName` | update (points at the old bucket today) |
  | `AWS_REGION` | stack output `BucketRegion` (`us-east-1`) | update. Only this workflow uses it |
  | `CLOUDFRONT_DISTRIBUTION_ID` | stack output `DistributionId` | new |
  | `VITE_SUPABASE_URL` | same value as the Vercel project's | new |
  | `VITE_SUPABASE_ANON_KEY` | same value as the Vercel project's | new |
  | `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | unchanged | existing |

  Until all of these are set, the workflow fails at its first step, before it
  builds or uploads anything.
- **G2. Merge the PR.** The merge runs the workflow, which deploys
  `main` to CloudFront only and verifies it (below). The public site is still
  Vercel.
- **Vercel: change nothing.** Keep the project, the `app.goxlally.ai` domain
  and deployment `dpl_8j7z…` as they are. They are the rollback.

### What a deploy does, and what "green" means

1. Checks the secrets, then that the commit is on `main`. A manual run may
   name an older commit on `main`, which is how you roll back.
2. Runs `npm ci`, unit tests, lint, and a production build with the
   Supabase config and `VITE_BUILD_SHA`.
3. Checks the bundle contains the Supabase URL and the build SHA, and no
   Vercel `?dpl=` stamps. Writes `version.json` with the SHA.
4. Refuses to continue unless the distribution has the frontend bucket as an
   origin. A wrong ID, such as the API's distribution, stops here, before any
   upload or invalidation.
5. Uploads `/assets/*`, then other static files, then `index.html`, then
   `version.json`. **Nothing is deleted** (below).
6. Invalidates `/index.html`, `/` and `/version.json`, and waits. That covers
   every app route, because they are all rewritten to `/index.html` before
   the cache lookup.
7. Verifies against the distribution's own domain. Any failure turns the
   run red:
   - `version.json` reports this SHA
   - `index.html` is byte-identical to the build
   - every bundle it names returns 200
   - `/app/report` serves the app
   - `/api/v1/health` answers JSON from the backend
   - `/r/<made-up token>` reaches the backend
   - `/aws-marketplace/register` 303s to `/aws-marketplace/link`
   - security headers are present
8. Reports which build `app.goxlally.ai` serves. Before cutover that is
   informational. After cutover, set the repository **variable**
   `FRONTEND_REQUIRE_PUBLIC_DOMAIN=true` so a mismatch fails the run.

**Why no `--delete`.** The old workflow deleted the previous build's bundles
as soon as a new one landed. A tab opened before the deploy then 404s on its
next lazy-loaded page, which is the stale-chunk failure described under Skew
Protection above. Vercel prevents that with Skew Protection, and CloudFront has
no equivalent. Keeping old bundles gives the same result, and it means a
rollback has files to roll back to. The deploy policy has no delete permission
at all. Pruning, if it is ever worth it (about 4 MB per build), should be its
own reviewed job that keeps at least the last few releases.

### Staged cutover

| Stage | Who | Production impact |
|---|---|---|
| 0. Merge-ready PR (this change) | Claude / owner | none |
| 1. A1–A4: confirm, deploy stack, attach policy, hand over outputs | AWS | none: new resources only |
| 2. G1–G2: secrets, merge, first workflow run green | owner | none: CloudFront copy only |
| 3. Pre-cutover QA with the real hostname | owner + AWS | none |
| 4. DNS cutover | AWS, with owner present | **yes**: the switch |
| 5. Watch, then enforce | owner | none |

**Stage 3.** Test on the real hostname without changing DNS:

```bash
ip=$(dig +short <DistributionDomainName> | head -1)
curl -sS --resolve app.goxlally.ai:443:$ip https://app.goxlally.ai/version.json
```

For a browser, map that IP to `app.goxlally.ai` in your hosts file. The
certificate and alias are already on the distribution, so sign-in, cookies and
Google redirects behave exactly as they will after cutover. Plain
`*.cloudfront.net` cannot test Google sign-in, because Supabase only redirects
to listed URLs. Walk `MANUAL_QA_CHECKLIST.md`: email OTP and Google sign-in,
token refresh after reload, a chat stream, a shared `/r/<token>` link, the
admin bar build SHA, and an AWS Marketplace registration if one can be
triggered. Remove the hosts entry afterwards.

**Stage 4.**
1. At least one old-TTL ahead, lower the `app.goxlally.ai` record's TTL to
   60 s.
2. In one Route 53 change batch, delete the CNAME and create `A` + `AAAA`
   alias records: target `DistributionDomainName`, hosted zone
   `Z2FDTNDATAQYW2`.
3. Confirm:
   - `curl -sI https://app.goxlally.ai` shows `server: CloudFront` (or
     `x-cache` / `via ... cloudfront`)
   - `https://app.goxlally.ai/version.json` returns the expected SHA
   - a sign-in works

**Stage 5.**
- Set `FRONTEND_REQUIRE_PUBLIC_DOMAIN=true`.
- Watch `/frontend-errors` for `chunk_load` spikes and the API for 504s.
- Keep the Vercel project and domain for at least two weeks before
  disconnecting or pausing it.

### Rollback

| Situation | Action | Time |
|---|---|---|
| Before stage 4 | Nothing to undo. Vercel still serves | — |
| A bad build is live on CloudFront | Actions → *Deploy Frontend to AWS* → Run workflow, `ref` = last good SHA on `main`. Old bundles are still there | ~5 min |
| One file needs restoring | The bucket is versioned: restore the previous version of e.g. `index.html`, then invalidate it | minutes |
| CloudFront hosting itself is broken | Put the Route 53 record back to the Vercel CNAME `c346160e72170054.vercel-dns-017.com` | TTL (60 s if lowered) |

The last row serves Vercel's **current production**, which is `d866a6f`, the
build from before this migration. It is not `main`, because Vercel cannot
deploy aarya's merges. Vercel's certificate for the domain renews over HTTP
validation, so if DNS has pointed away for more than about two months, expect
a short certificate re-issue after rolling back.

### Cost (to be confirmed by the AWS administrator)

| Item | Expected |
|---|---|
| CloudFront | Always-free tier: 1 TB transfer, 10 M requests and 2 M function invocations a month. Beyond: roughly $0.085–0.11/GB and ~$0.01 per 10 k requests, varying by region. **API traffic through `/api` counts too** |
| Invalidations | First 1,000 paths a month free; a deploy uses 3 |
| S3 | A few MB per build plus 90 days of overwritten versions: cents a month |
| ACM certificate | Free |
| Route 53 | The zone already exists; alias queries to CloudFront are free |
| Not used, on purpose | Dedicated-IP TLS ($600/month: `sni-only` is set), CloudFront WAF, access logs. Add them deliberately if wanted |

Expected total at current traffic: **about $0/month**.

### Risks and known differences

- **Long requests: a decision is needed before stage 4.** CloudFront waits at
  most 60 s for the backend to respond (180 s with a quota increase). Admin
  *Regenerate report* runs synchronously for about 203 s
  (`frontend/src/services/admin.js`). Through CloudFront it will return a 504
  while the backend carries on and finishes, which is the same "it said it
  failed but it worked" bug that file documents. Everything else in the app
  times out at 20–45 s, and chat streams send data as they go, so they are
  unaffected. Options: make that endpoint asynchronous (backend change), or
  accept and document it for admins.
- **Client IPs:** see above. Settle `TRUSTED_PROXY_HOPS` in A1.
- **CAA / certificate:** if issuance stalls, check CAA first.
- **No Skew Protection.** Covered by retaining old bundles, and by
  `loadChunk.js` and `ErrorBoundary` for anything left.
- **Secrets are long-lived access keys**, as before. Moving this workflow to
  the OIDC role the backend uses (`ally-github-deploy`) is a recommended
  follow-up.
- **Manual runs** can only deploy commits on `main`, and only from `main`. A
  GitHub environment with required reviewers would add an approval gate if
  wanted.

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
- [ ] After the AWS cutover: `https://app.goxlally.ai/version.json` reports the
      commit you expect, and the response comes from CloudFront (section 3)
- [ ] The onboarding → diagnosis → report → tour → dashboard journey completes
- [ ] Sign out returns you to the landing page and a refresh does not restore
      the session
- [ ] 375px wide: no horizontal scroll on `/app`, `/app/report`, `/app/plan`
