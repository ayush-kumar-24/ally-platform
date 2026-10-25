# Deploying the backend to AWS

For a ~200-300 user beta. This covers the backend only; see `../DEPLOY.md`
for the frontend and how the two connect.

Last checked against the repo: 18 October 2026.

**What runs has changed twice.** This document described App Runner and
Supabase until 2026-09-16, then ECS Fargate until October 2026. Neither is
what runs now: the backend runs in **Docker on a single EC2 instance**, and the
database is **RDS**. The ECS cluster, service, task definitions and old target
groups were deleted after the move (AWS team's Phase 1–5 completion report,
17 October 2026). The authority for anything about the deploy itself is
`.github/workflows/backend-deploy.yml`, which is the thing that actually does
it.

## What actually runs

| | |
|---|---|
| Compute | One EC2 instance, `i-0ef5472904c0a3491` (t3a.medium), running Docker. Backend container `ally-backend-test` on port `8000` |
| PDF renderer | Gotenberg container (`gotenberg/gotenberg:8`) on the same host, `127.0.0.1:3000`, Docker network `ally-test-net` |
| Region | `ap-south-1` |
| Image | ECR repo `ally-backend`, tagged with the deploy SHA |
| Database | **RDS Postgres** (`ally-postgres`). Not Supabase. |
| Public entry | `https://api.goxlally.ai` → AWS WAF → ALB `ally-backend-alb` → target group `ally-backend-ec2-tg-8000` → the instance on `8000`. TLS terminates ahead of the container |
| Runtime config | `/root/ally-backend-test.env` on the instance (`backend/scripts/deploy_ec2_runtime.sh`) |
| Deploy | `.github/workflows/backend-deploy.yml`: build → ECR → **SSM** → EC2 (OIDC, no long-lived keys) |
| Migrations | a **throwaway container on the EC2 host**, run over SSM before the live container is replaced |

The instance and container names are pinned in the workflow's `env:` block.
"test" in `ally-backend-test` is a leftover from the migration's test phase; it
is the production container.

**The live login provider is Amazon Cognito** (user pool
`ap-south-1_QideRXCEN`), set by `deploy_ec2_runtime.sh`'s deploy flags rather
than by hand in the env file, so it changes in the same merge as the frontend.
It was Supabase Auth until October 2026. Founders who signed up under Supabase
keep their account: their first Cognito sign-in is linked to the existing
founder row by verified email (`link_cognito_founder`), and their Ally
`user_id` stays the old Supabase UUID. The Supabase database is still kept
seeded as a second copy of the reference data; it is not what production reads.

## Migrations do NOT run when the container starts

This document previously said "the Dockerfile runs it on every start, so this
happens automatically". It does not. The container's `CMD` is uvicorn and
nothing else (the Dockerfile's comment about this still says "ECS task"; the
rule is unchanged on EC2).

Migrations run as a one-off job instead. `backend-deploy.yml` calls
`.github/scripts/ssm_run_job.sh`, which uses SSM to run
`backend/scripts/run_ec2_deploy_job.sh` on the instance. That script starts a
throwaway `docker run --rm` container **from the image about to be deployed**
and runs one job from a fixed whitelist: `migration-preflight`, `migrate`,
three embedding jobs, two verification jobs and `runtime-db-check`.

* Migration and embedding jobs get the privileged schema-owner
  `DATABASE_URL` from Secrets Manager (`ally/backend/migration`), overriding
  the env file's.
* Read-only checks use the env file untouched, i.e. the ordinary `ally_app`
  role, so they see what the application will see.

Any job failing stops the deploy before the live container is replaced. A
migration that has not been merged and deployed has not run.

*History:* until October 2026 these jobs ran as `aws ecs run-task` against
Fargate (`ally_backend_migration_task`). That was the last thing keeping ECS
alive after traffic moved to EC2.

`backend-deploy-preflight.yml` does a read-only Alembic state check against
production first, so a deploy whose migrations would not apply fails before it
touches anything.

## Connections: RDS, not a pooler

The old text here reasoned about Supabase's session pooler allowing **15
connections for the whole project**, and told you to move `DATABASE_URL` to
port 6543. Both are Supabase concepts and neither applies to RDS. Ignore any
6543 advice you find in older notes.

What carries over is the pool sizing, for a different reason. `app/db/session.py`
reads `DB_POOL_SIZE` / `DB_POOL_MAX_OVERFLOW` (default 2 + 3 = 5 per process),
so each backend container holds at most five connections. RDS's ceiling is
`max_connections`, which scales with instance class, and the live container,
every one-off deploy job, the rollback container while it runs, and every
developer's psql draws on the same number. Five per container leaves room; raising it is a decision to make against the
instance's actual `max_connections`, not by feel.

```sql
-- what the instance actually allows, and what is in use right now
show max_connections;
select count(*) from pg_stat_activity;
```

Three behaviours worth knowing, all in `app/db/session.py`:

* **The Supabase pooler rewrite does not touch RDS.** A `*.pooler.supabase.com`
  host on port 5432 is moved to 6543 automatically; any other host, RDS
  included, is left exactly as written. An RDS endpoint on 5432 is correct and
  nothing will rewrite it.
* **Prepared statements stay ON.** `prepare_threshold` is disabled only for
  port 6543, where a transaction pooler cannot carry them. Against RDS they are
  a straight win and are left alone.
* **`pool_timeout=10`** means connection starvation surfaces as an error
  somebody can act on rather than a request hanging for thirty seconds.

If connection count ever becomes the constraint, the RDS answer is **RDS
Proxy**, not a smaller pool.

### The instance — confirmed 2026-09-16

Everything below was unrecorded until an infrastructure review answered it.
The instance was not changed by the move to EC2 (only compute moved):

| | |
| --- | --- |
| Instance | `ally-postgres` |
| Class | `db.t3.micro` |
| Publicly accessible | **No** — reached inside the VPC |
| RDS Proxy | Not configured |
| Multi-AZ | **No** |
| Automated backups | **On, 7-day retention** |
| `max_connections` | **81** |
| In use at the time of the review | 13 (68 free, ~84% headroom) |

Two things follow from those numbers and are worth keeping in view:

**The connection ceiling is ~13 backend processes.** Each container holds at
most five connections (`DB_POOL_SIZE` 2 + `DB_POOL_MAX_OVERFLOW` 3), and every
one-off deploy job and every developer's psql session draws on the same 81. At 13
in use there is plenty of room today; `db.t3.micro` is what sets the ceiling,
so raising the pool is a decision against that number and not a free one. If
connections ever become the constraint the answer is RDS Proxy, not a bigger
pool.

**Multi-AZ is off, so an AZ failure is downtime.** Not data loss -- the 7-day
automated backups cover that -- but recovery means restoring, and restoring
takes as long as it takes. That is a reasonable trade at this stage; it should
be a decision someone has made rather than one nobody noticed.

- [ ] **Whether the `ally_app` role exists.** The one item here that can have
      failed silently and permanently. The role itself is confirmed present
      (the runtime container connects as it, and the post-migration compatibility
      check passes), but the four conditional RLS policies below have not been
      queried yet.

### The `ally_app` role, and the policies that depend on it

Eighteen migrations create RLS policies and function grants for a role named
`ally_app`. Each one checks whether the role exists and, when it does not,
logs a warning and **skips that step**:

```
WARNING [f7a3d5b1ef52]: role 'ally_app' does not exist on this database --
SKIPPING the founder-isolation RLS policy for founder_goals. EXPECTED on
Supabase (native RLS handles this instead ...). NOT expected on RDS.
```

That is the migrations' own wording, and the reason for it is that Supabase
has its own RLS machinery while RDS does not: on RDS these policies *are* the
founder-isolation boundary. Skipping is the right behaviour — creating a
policy for a role that does not exist would deny all access to the table —
but it is a warning in a log, not a failure, so a deploy where the role was
missing succeeded and looked fine.

Production is RDS. Run this against it:

```sql
select rolname from pg_roles where rolname = 'ally_app';

-- and, for the tables whose policies are conditional on it:
select tablename, policyname
  from pg_policies
 where schemaname = 'public'
   and tablename in ('founder_goals', 'achievements', 'vision',
                     'framework_usage')
 order by tablename;
```

Two further steps skip on the same condition and are worth checking in the
same pass: `8f6c2a1d9b7e` grants `ally_app` runtime access after the RLS
hardening in `4aa14aee3a4e` switched RLS on across thirty tables, and
`3c7e91b40d52` gives it unfiltered read of the two question banks. On RDS,
without the role, the first of those is the difference between the
application being able to read its own tables and not.

If the role is absent, those policies were never created, and every table
they cover is relying on application-level founder filtering alone. Create
the role, then re-run the migrations that reference it — they are written to
be idempotent, so a re-run creates what the first run skipped.

This was found by replaying every migration against an empty Postgres, which
is what `docs/RESTORE.md` does. It has not been checked against RDS, because
this session had no credentials for it.

## 1. Building and shipping the image

`backend-deploy.yml` does this on every merge to `main` that passes Backend
CI: builds `backend/Dockerfile`, tags it with the deploy SHA, and pushes to the
`ally-backend` ECR repo in `ap-south-1`. The EC2 host pulls that exact image
when it is deployed (§2). The manual commands
below are for a first-time setup or a break-glass deploy only -- the workflow
is the normal path, and it tags by SHA rather than `latest` so a rollback has
something to roll back to.

```bash
aws ecr get-login-password --region ap-south-1 \
  | docker login --username AWS --password-stdin <account-id>.dkr.ecr.ap-south-1.amazonaws.com

cd backend
docker build -t ally-backend .
docker tag ally-backend:latest <account-id>.dkr.ecr.ap-south-1.amazonaws.com/ally-backend:<sha>
docker push <account-id>.dkr.ecr.ap-south-1.amazonaws.com/ally-backend:<sha>
```

`ap-south-1` (Mumbai) matches the beta's users and the app's own
`DISCOVERY_TIMEZONE=Asia/Kolkata` default.

## 2. The EC2 runtime

**Not ECS, not App Runner.** One EC2 instance (`i-0ef5472904c0a3491`,
t3a.medium, `ap-south-1a`) runs the backend and Gotenberg as Docker containers
on the network `ally-test-net`. The ALB `ally-backend-alb` sends traffic to it
through the target group `ally-backend-ec2-tg-8000`.

The workflow deploys over SSM: it installs `backend/scripts/deploy_ec2_runtime.sh`
on the host as `/usr/local/sbin/ally-deploy-backend` and runs it with the new
image. That script:

1. builds the runtime env from `/root/ally-backend-test.env` and forces the
   deploy-controlled feature flags listed in the script;
2. starts the candidate image on `127.0.0.1:18000` and waits for
   `/api/v1/health` to pass;
3. only then renames the live container to a `…-rollback-<timestamp>` copy and
   starts the new one as `ally-backend-test` on port `8000`.

| Setting | Value |
|---|---|
| Container port | `8000` |
| Health check path | `/api/v1/health` — checks database connectivity and returns 503 when it is unreachable, so a broken container stops receiving traffic. `/` always returns 200 and checks nothing; pointing the health check there means a container with a dead database keeps serving. |
| Rollout | after the switch, the workflow health-checks `https://api.goxlally.ai/api/v1/health` (12 tries, 10 s apart). If that fails it runs `ally-deploy-backend rollback`, which restores the previous container. Migrations are not reversed, so they must stay backward-compatible with the previous image. |

Changing the instance, ports or deploy flags means editing the workflow and
`deploy_ec2_runtime.sh`, not clicking in a console -- otherwise the next
deploy overwrites it.

### Recurring jobs

Per the AWS team's completion report (17 October 2026), the recurring sweeps
run as **systemd timers on the EC2 host**, through `/usr/local/sbin/ally-run-job`:

| Job | Schedule |
|---|---|
| Discovery-call reminders | every 15 minutes |
| Notification sweep | every 4 hours |
| Account deletion sweep | daily, 02:30 UTC |

The task-reminder sweep stays on **EventBridge**: rule `ally-task-reminders`,
`rate(1 minute)`, API destination to
`https://api.goxlally.ai/api/v1/internal/jobs/send-task-reminders`.
`.github/workflows/internal-job-sweeps.yml` also calls the sweeps every ten
minutes as a backstop. The timer units themselves are not in this repository;
the AWS team holds them.

## 3. Environment variables

The running container reads its settings from **`/root/ally-backend-test.env`**
on the EC2 instance (`deploy_ec2_runtime.sh`). Keep that file root-only. The
privileged migration `DATABASE_URL` is not in it: deploy jobs fetch it from
Secrets Manager (`ally/backend/migration`) at run time. How each value in the
env file is sourced and rotated (copied from Secrets Manager, or set by hand)
is not recorded in this repository; the AWS team should write it down here.

Values that must differ from `backend/.env.example`'s development defaults:

| Variable | Value | Why |
|---|---|---|
| `ENVIRONMENT` | `production` | `factory.py` refuses `AUTH_PROVIDER=dev` unless this is set |
| `AUTH_PROVIDER` | `cognito` | **Forced by the deploy script** together with `COGNITO_REGION`, `COGNITO_USER_POOL_ID` and `COGNITO_CLIENT_ID`; a value in the env file is overwritten on every deploy. Never `dev`: dev auth accepts any bearer as a founder id |
| `SUPABASE_URL` | `https://<project-ref>.supabase.co` | **The database move did not change the identity provider.** Supabase Auth and Supabase Postgres are separate services; the app reads RDS and still verifies logins against Supabase. This is the setting that matters: user tokens are ES256 and are verified against the JWKS at `{SUPABASE_URL}/auth/v1/.well-known/jwks.json`. |
| `SUPABASE_JWT_SECRET` | Supabase → Settings → API → JWT Secret | The LEGACY shared HS256 secret, kept as a fallback. A project on asymmetric signing never uses it for logins — verifying the anon key against it proves the secret is right and proves nothing about user tokens. |
| `SECRET_KEY` | `python -c "import secrets; print(secrets.token_urlsafe(48))"` | signs this app's own tokens |
| `DATABASE_URL` | the RDS endpoint, `postgresql+psycopg://...@<rds-endpoint>:5432/<db>` | **Not a Supabase pooler URI.** 5432 is correct here and nothing rewrites it — the 6543 move in `app/db/session.py` fires only for `*.pooler.supabase.com`. This is the `ally_app` URL; migration jobs use a separate, more privileged entry from Secrets Manager. |
| `CORS_ORIGINS` | `https://goxlally.ai,https://www.goxlally.ai` | belt-and-suspenders: the Vercel rewrite keeps normal browser traffic same-origin so this shouldn't matter day to day, but anything that calls the API directly (not through the rewrite) needs these two allowed |
| `ANTHROPIC_API_KEY` | | diagnosis reasoning + the founder's first impression |
| `OPENAI_API_KEY` | | chat + voice transcription |
| `SENTRY_DSN` | Sentry → Settings → Client Keys (DSN) | `app/main.py` only initializes Sentry `if settings.SENTRY_DSN` — leaving this unset means production error tracking is silently off with no other signal. Required for beta, not optional. |
| `PLAN_ENFORCEMENT_ENABLED` | `true` (now the code default too, as of 2026-08-16 — this row is a "don't override it to false" reminder, not an action item) | with it off, chat LLM usage is unbounded per user — see cost-controls note below |
| `ADAPTIVE_QUESTIONS` | `true` | **This table previously omitted this row and the one below, and that omission was the bug.** These two flags are coupled: `ADAPTIVE_QUESTIONS=true` is the only thing that writes `answers.score_label`, and `ANSWER_CLASSIFIER=llm` is the only thing that derives a band at report time. Set to `false` alongside `ANSWER_CLASSIFIER=stored` — which is what `.env.example` used to ship — and *every answer reaches the reasoning pipeline unscored*, every one is skipped, and each diagnosis produces a report with no root causes in it. Silently: 200 response, no error, a founder reading an empty report after thirty questions. |
| `ANSWER_CLASSIFIER` | `stored` | Keep it `stored` **with `ADAPTIVE_QUESTIONS=true`** — the advisor already scored each answer at submit time and the pipeline reuses the label. Setting this to `llm` as well is not broken, just wasteful: it re-derives all 30 labels from scratch, which measured as 161s of a 203s pipeline. |
| `GOTENBERG_URL` | the address of the Gotenberg container (see §3a) | Report PDFs are rendered by a **separate** Gotenberg container. Leave this at its `http://localhost:3000` default and nothing is listening there, so every export silently falls back to a plain reportlab PDF — 200 OK, a real file, and none of the founder's report design. See §3a; this is the single most invisible misconfiguration in this table. |

### Verifying the scoring pair is right

Two checks, both cheap:

- **On boot** — `app/main.py` logs `diagnosis_scoring_disabled` at ERROR if neither flag scores answers. Grep the startup log for it; absence is the pass.
- **After a real diagnosis** — the report should have non-empty `detected_root_causes`. If the pair is wrong the pipeline now raises `NoClassifiableAnswersError` and refuses to persist an empty report, so you get a missing report and a loud log rather than a hollow one.

### Reconciliation sweep (required)

`POST /api/v1/internal/jobs/reconcile-reports` — same shared-secret auth as
`process-deletions` (`X-Internal-Secret` / `INTERNAL_JOBS_SECRET`). **Schedule it
every 5–10 minutes.**

Reasoning no longer runs inside the founder's final `POST /diagnosis/answer` — it
was a 203-second pipeline on a request the load balancer cuts off long before
that, which left `COMPLETED` sessions with no report and no way back short of an
admin. It now runs as a background task after the response is sent. A background
task still dies with its container (a redeploy replaces it), so **this sweep is the durability
guarantee**, not the background task. It finds completed sessions with no active
report and re-runs them; idempotent, so running it often costs a lookup.

Without it scheduled, the P0 is only half fixed.

Everything else can keep its `.env.example` default.

### Cost controls (LLM spend)

Two different mechanisms bound per-founder LLM cost, deliberately different
because chat and diagnosis have different shapes:

- **Chat** — token-metered via `PLAN_ENFORCEMENT_ENABLED` (see above): a
  daily token ceiling per plan tier plus a credit balance check, both
  enforced pre-flight by `chat_gate` (`app/api/v1/plans/dependencies.py`).
- **Diagnosis** — deliberately NOT token-metered (`app/plans/catalog.py`'s
  own docstring: "a founder must never hit a wall mid-assessment"). Bounded
  instead by (a) `diagnosis_lifetime_limit` — how many diagnoses a founder
  may ever *complete* — and (b) a fixed 30-question cap per session
  (`MAX_DIAGNOSIS_QUESTIONS`). This is a deliberate product decision, not a
  gap to "fix" by bolting token-metering onto it.
- **Both** are additionally backstopped by the per-founder request-rate
  limiter (`app/middleware/rate_limit.py`, wired on `/chat/message`,
  `/chat/stream`, `/diagnosis/start`, `/diagnosis/answer`) — this is what
  actually closes the "unbounded" gap the pre-beta audit flagged: without
  it, nothing stopped a script from hammering `/diagnosis/answer` far faster
  than a real founder ever would, racking up real LLM calls regardless of
  the count-based lifetime cap (which only checks once, at session start).

## 3a. Gotenberg (report PDFs)

`POST /reports/{id}/export` renders the founder's clarity report twice over:

```
print HTML (app/api/v1/reports/print_html.py) -> Gotenberg (headless Chromium) -> PDF
        |
        +-- GotenbergError -> reportlab (app/api/v1/reports/pdf.py)
```

The first path is the one that matches what the founder saw on screen: the
forest palette, the band cards, the embedded Montserrat/Inter/Fraunces, five
pages.

**There is no longer a substitute document.** This section used to describe a
plain reportlab fallback that returned `200` with a real `application/pdf`
body whenever Gotenberg was unreachable -- so a founder who downloaded during
a blip got the wrong document, nothing retried, and nothing alerted. It was
the quietest failure in the product.

`app/api/v1/reports/pdf_delivery.py` replaced it: a rendered PDF is stored, and
when the renderer is down the export answers **503** and records that someone
is waiting, which `backfill_pending_pdfs` picks up later. A founder gets their
real report or an honest "not yet" -- never a lookalike.

### Where it runs: a second container on the EC2 host

`backend/Dockerfile` deliberately does not ship Chromium (it would roughly
triple the image and put a browser inside the API's blast radius), so
Gotenberg is a separate container. On EC2 it runs on the same host as the
backend, on the Docker network `ally-test-net`, published only on
`127.0.0.1:3000` (completion report, 17 October 2026). Set `GOTENBERG_URL` in
the env file to wherever the backend container reaches it on that network.

It must **not** be publicly reachable: Gotenberg converts arbitrary HTML that
is POSTed to it, so an open instance is a free rendering service and an SSRF
surface. Binding to `127.0.0.1` and the instance security group admitting only
`8000` from the ALB keep it private.

| Image | `gotenberg/gotenberg:8` |
| Port | `3000` |
| Health check path | `/health` |

Gotenberg runs headless Chromium per request; starved of memory it starts
failing conversions under any concurrency. On a shared t3a.medium it competes
with the backend for the same memory, so watch both if export volume grows.

*History:* on ECS, Gotenberg ran as a sidecar in the backend's task
definition (1 vCPU / 2 GB). On App Runner it could not run alongside the API at
all.

### Confirming it actually works

`GET /api/v1/health` reports the renderer:

* **`gotenberg`** -- exports work and match the on-screen report.
* **`unavailable`** -- exports do NOT work: the endpoint answers 503 and queues
  a backfill rather than substituting a different document.

There is no `reportlab-fallback` value any more; leaving that label in place
would tell whoever is on call that founders are getting a simpler PDF, when in
fact they are getting none, and that is the difference between "fix it this
week" and "fix it now".

```bash
curl -s https://api.goxlally.ai/api/v1/health | grep -i pdf_renderer
```

### Alert on it — DONE (2026-09-16)

Two CloudWatch metric filters and an alarm are in place:

| | |
| --- | --- |
| Metric filter | `ally-gotenberg-unreachable` -> `GotenbergUnreachable` |
| Metric filter | `ally-gotenberg-render-failure` -> `GotenbergPdfFailure` |
| Alarm | `Ally-Gotenberg-PDF-Failure`, threshold **any occurrence (>= 1)** |
| Topic | `ally-prod-alerts` (email: Info@goxlally.ai) |
| State at setup | OK |

These watch for "no PDF produced", which is the real failure now that there is
no fallback to detect.

## 4. Vercel

Already done and committed. `frontend/vercel.json` rewrites
`/api/:path*` to `https://api.goxlally.ai/api/:path*`, so browser calls to the
API are same-origin. It also rewrites `/aws-marketplace/register` and the
share-token route `/r/:token` to the backend.

What still needs checking after a domain or load-balancer change: that every
rewrite destination in `vercel.json` still resolves, especially `/r/:token`
(the public report view), which is the route people outside the product hit.
See `../DEPLOY.md` for the S3 frontend workflow that also exists.

## 5. The API domain

`api.goxlally.ai` is live and reaches the EC2 container through WAF and the
ALB; TLS terminates in front of the container, not in it — which is why it runs
uvicorn with `--proxy-headers`, and why a trailing-slash redirect once came
back pointing at `http://origin-api.goxlally.ai` (the Dockerfile records that
incident).

**Whoever set up the current DNS and certificate should write the real
arrangement down here** — which record points where, where the certificate
lives, and what has to change if the service moves. (An older note here
described adding a custom domain through the App Runner console; App Runner
was never the final setup, so ignore it.)

## Before you call it done

- [ ] The **`migrate` job** ran and succeeded in this deploy's workflow run.
      It is a one-off container run over SSM, not something a starting
      container does — a healthy API does not mean the migrations applied
- [ ] `backend-deploy-preflight.yml` passed its read-only Alembic state check
- [ ] `DATABASE_URL` is the **RDS endpoint on 5432**. Any 6543 pooler URI here
      is left over from Supabase and points at the wrong database
- [ ] `GET https://api.goxlally.ai/` returns `{"status": "running", ...}`
- [ ] `GET https://api.goxlally.ai/api/v1/health` returns
      `{"status": "healthy", "database": "connected"}` — 503 + `"degraded"`
      when the database is unreachable. Confirm the load balancer's health
      check points here and not at `/`, which checks nothing
- [ ] `SENTRY_DSN` is set and a manually-triggered test error reaches Sentry
- [ ] `GET /api/v1/health` reports `pdf_renderer: gotenberg`, not
      `unavailable` (see §3a). A report export that returns 503 means the
      renderer is down and a backfill has been queued — not that the request
      failed
- [ ] **The Gotenberg container is not reachable from the public internet** —
      on EC2 it is published on `127.0.0.1:3000` only, and the instance
      security group should admit only port 8000 from the ALB's security
      group. (Confirmed for the old ECS sidecar on 2026-09-16; re-confirm for
      the EC2 host's security group.)
- [ ] `frontend/vercel.json`'s rewrite destination matches `api.goxlally.ai`,
      committed and pushed
- [ ] Full journey works end to end through `app.goxlally.ai`: sign in →
      onboarding → diagnosis → report → tour → dashboard
- [x] **`select count(*) from pg_stat_activity` is comfortably under the
      instance's `max_connections`** — confirmed 2026-09-16: 13 of 81. The old
      `EMAXCONNSESSION` check on this list was a Supabase pooler error and
      cannot occur on RDS — this is its replacement
- [x] **RDS automated backups are on, with a retention window someone has
      actually chosen** — confirmed 2026-09-16: 7 days. `data/reference/` can
      rebuild the product's content; nothing but backups can rebuild a
      founder's answers

## Rebuilding the database from nothing

`docs/RESTORE.md`. Tested end to end: empty Postgres, five steps, every
reference table back at production's row count and the reasoning engine
booting on the result.

Two things it depends on staying true:

* `data/reference/` is a snapshot, not a live mirror. Re-run
  `python -m scripts.dump_reference_data --database-url "$DATABASE_URL" --write`
  whenever the question bank, root causes, weights or scoring rules change,
  and commit the diff. `--check` exits non-zero when the committed dump and
  the database disagree, which is a cheap thing for CI to run.
* The snapshot was generated from the Supabase copy. If Supabase and RDS ever
  diverge, `--check` against RDS is what will say so.
