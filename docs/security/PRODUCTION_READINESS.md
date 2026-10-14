# Production readiness: encryption, privacy and memory

This file closes the five-day security programme:

| Day | Work |
|---|---|
| 1 | Design |
| 2 | Crypto foundation |
| 3 | Encryption integration |
| 4 | Lifecycle and security tests |
| 5 | Hardening and runbooks |

Nothing in the programme was deployed, no AWS resource was configured, no plaintext column was dropped, and no backfill was run. This checklist is what has to be true **before** those happen.

Tags as in [DATA_CLASSIFICATION.md](DATA_CLASSIFICATION.md). `[UNKNOWN]` means the repo cannot answer it; someone has to check, and record the answer and the date here.

## 1. Before deploying this branch

| # | Check | Why | Status |
|---|---|---|---|
| 1 | `ENVIRONMENT` in every task definition is one of `local`, `development`, `test`, `staging`, `production`. Case and surrounding spaces don't matter. | Any other value now **refuses to boot** (D-61) | `[UNKNOWN]` (J-1) |
| 2 | `AUTH_PROVIDER` is not `dev` in staging or production | `dev` is now refused there (D-61) | `[UNKNOWN]` (J-1) |
| 3 | `SUPABASE_URL` is the URL whose `/auth/v1` issues founder tokens, or `SUPABASE_JWT_ISSUER` is set | Supabase tokens must carry that `iss`. A mismatch refuses **every login.** | `[UNKNOWN]` (J-13) |
| 4 | Migrations apply in order: `c4e7a2d91f30` → `d8a3f1c05b42` → `e2b7c4d9a161` → `f3c8a5d2e714`. Single head. | All additive. `f3c8a5d2e714` is required by the public share routes. | CI checks the graph |
| 5 | `ally_app` exists, is `NOBYPASSRLS`, and does not own founder tables | RLS is only real if the runtime role is bound by it | `[UNKNOWN]` (J-2) |
| 6 | `ally_app` has DELETE and UPDATE on every erasure DELETE/SCRUB table ([RETENTION_AND_ERASURE_POLICY.md](RETENTION_AND_ERASURE_POLICY.md) §3) | A missing grant makes erasure fail; it is retried, never skipped | `[UNKNOWN]` (J-2) |
| 7 | `TRUSTED_PROXY_HOPS` matches the proxy chain (ALB = 1, CloudFront + ALB = 2) | Rate-limit keys and audit IPs (D-108) | `[UNKNOWN]` (J-15) |
| 8 | Leave `ALLY_KEY_PROVIDER` unset until KMS exists. Once encrypted data exists, **never unset it again**: encrypted rows would become unreadable. | Encryption is off by default ([KEY_MANAGEMENT_DESIGN.md](KEY_MANAGEMENT_DESIGN.md) §10) | Decision for the deployer |

## 2. Before enabling the erasure sweep in production

| # | Check | Status |
|---|---|---|
| 1 | `SUPABASE_SERVICE_ROLE_KEY` and `SUPABASE_URL` are set. Otherwise every erasure fails (`ExternalErasureError`). | `[UNKNOWN]` (J-13) |
| 2 | The task role has `s3:ListBucket` on the `attachments/` and `reports/` prefixes, and `s3:DeleteObject` on both | `[UNKNOWN]` (J-6) |
| 3 | EventBridge schedule plus the absence alarm (`backend/docs/DELETION-SCHEDULE.md`); alarms on `failed_count` and `pending_storage_count` | `[UNKNOWN]` (J-14) |
| 4 | Legal sign-off on what is RETAINED and for how long (P-3), and on the grace period (P-2) | `[PRODUCT/LEGAL DECISION]` |

## 3. Before enabling application encryption (`ALLY_KEY_PROVIDER=kms`)

| # | Check | Status |
|---|---|---|
| 1 | Three CMKs (data, integration, index) per environment, in separate accounts (D-77) | `[UNKNOWN]` (J-20) |
| 2 | Task role: `kms:GenerateDataKey`, `kms:Decrypt` with the encryption-context condition (D-76) | `[UNKNOWN]` (J-6) |
| 3 | Index keys wrapped and set ([KEY_MANAGEMENT_DESIGN.md](KEY_MANAGEMENT_DESIGN.md) §10) | Not done |
| 4 | Staging soak: encrypted writes, legacy reads, erasure crypto-shred, and the Postgres CI suites green | Not done |
| 5 | **Plaintext columns are dropped only after a verified backfill.** Neither the backfill nor the drop exists yet. | Not built (by instruction) |

## 4. Decision status after Day 5

| Decision | Status | Where |
|---|---|---|
| D-14 projections, D-15 sibling columns | Done | Day 3 |
| D-20 raw chat retention | Mechanism done; period P-1 open | `purge-raw-chat` |
| D-21/D-23 hard delete, no restore after delete | Done | `app/lifecycle/raw_chat.py` |
| D-25 attachment hard delete | `?mode=delete` done; the default flip waits on the frontend | RUNBOOKS R7 |
| D-26 titles encrypted; active-only listings | Done | Day 3 and Day 4 |
| D-28 "Don't Remember This" | Message and conversation levels done (Day 3). Post-hoc forget and the account level are **open**. | |
| D-29 / D-105 admin chat reads audited | Reads audited. The mandatory reason is behind `ADMIN_REQUIRE_CHAT_READ_REASON`. | RUNBOOKS R7 |
| D-29b support access model | **Open** | P-5 |
| D-30 no raw chat to memory | Done for every live path (Day 3). `app/api/v1/ally/orchestrator` still contains a WORKING-memory writer, but no route or job reaches it. Deleting it (M5) is deferred. | |
| D-31 share tokens stored as a hash | **Open**: needs a migration plus a backfill of existing tokens | |
| D-34 minimised webhook payloads | **Open**. Erasure clears payloads per founder (Day 4). | |
| D-35 authenticated or signed media | **Open**: needs a frontend change | |
| D-36 no email in audit rows | Partial. Erasure strips them. `admin_audit_log.admin_email` (the admin's own address) remains. | |
| D-40 report versioning | **Open** | |
| D-50…D-55 memory contract | M0 and M1 (job) done. **M2, M3, M4 and M5 open.** | |
| D-60 admin identity by `user_id` | **Open**: changes the `GOXL_ADMIN_PANEL_USERS` format | |
| D-61 auth fails closed | Done: ENVIRONMENT allowlist, dev gate, Supabase `iss`, Ally `iss`/`aud` (transitional) | Day 5 |
| D-62 logging contract | Done except the strict allowlist: `error_fields`, redaction, `hide_parameters`, frontend-errors scrubbing and rate limit | Day 4 and Day 5 |
| D-64 no tokens in request logs | Done (route templates) | Day 4 |
| D-65 Sentry | Done (scrubber hooks). Whether to use Sentry at all is P-11. | Day 5 |
| D-66 CloudWatch retention and KMS | **Infrastructure** | `[UNKNOWN]` (J-8) |
| D-70…D-78 key management | Built (Day 2). Infrastructure and the bulk re-encryption job **open**. | |
| D-90…D-95 erasure | Done in code (Day 4). Restore replay documented (Day 5). | RUNBOOKS R5, R9 |
| D-100 404 for foreign ids | Done and tested on all 48 founder routes | Day 4 |
| D-101 constant-time secrets | Done. Per-job or signed internal-job secrets **open**. | |
| D-102 RLS second layer; shares without admin context | Share lookup is a `SECURITY DEFINER` function (Day 5). The production role checks are `[UNKNOWN]` (J-2). | |
| D-103 repositories filter by `founder_id` | Partial (the touched paths) | |
| D-104 cross-founder CI | Done | `test_cross_founder_pg.py` |
| D-106 public surfaces rate-limited | Frontend errors done. Share view: **open**. | |
| D-107 calendar OAuth state bound to the browser | **Open**: needs a cookie flow change across domains | |
| D-108 client IP | Done in code. `--forwarded-allow-ips` still `"*"` until the CIDR is known. | |

## 5. Tests that hold these properties

| Test | Proves | CI job |
|---|---|---|
| `test_crypto_*`, `test_calendar_crypto_migration` | Envelope, service, KMS provider, Fernet migration | backend-safety |
| `test_crypto_repository_pg`, `test_day3_encryption_pg` | Key store; every encrypted field fails closed; RLS | crypto-postgres |
| `test_erasure_pg`, `test_erasure_policy`, `test_erasure_external` | Erasure order, coverage, abort-on-any-error, crypto-shred | both |
| `test_account_lifecycle_pg`, `test_auth_fail_closed` | D-91, D-61 | both |
| `test_raw_chat_lifecycle_pg`, `test_retention_pg` | Hard delete, retention | crypto-postgres |
| `test_cross_founder_pg`, `test_share_lookup_pg` | Isolation as `ally_app` on 61 tables and 48 routes; shares without admin context | crypto-postgres |
| `test_log_redaction`, `test_client_ip` | D-62/D-64/D-65, D-108 | backend-safety |

The Postgres suites rebuild the schema from the ORM and run the **real** RLS migrations. They prove row isolation and behaviour. They **cannot** prove production's grants, table ownership or `FORCE ROW LEVEL SECURITY` (J-2); only the queries in RUNBOOKS R8 can.
