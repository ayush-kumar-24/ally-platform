# Security runbooks

Part of the security programme (Days 1–5). This file is for whoever **operates** production: what to do, in what order, and how to check it worked. Design reasons live in the other documents in this folder, which are linked from each section.

Every query below is read-only unless it says otherwise. Run them as a role that can see across founders (the migration role, or `ally_app` after `SELECT set_config('app.current_admin','true',false)`). Never paste query output that contains founder data into a ticket or chat.

## R1. Secrets: inventory and owners

`[PRODUCT DECISION]` Every secret needs a named owner, meaning a person, not a team alias. The owner column is left blank on purpose: assigning owners is the deployment team's decision, and a made-up name would be worse than a gap.

| Secret | Used for | Rotation | If it leaks | Owner |
|---|---|---|---|---|
| `SECRET_KEY` | Signs Ally's own access and refresh JWTs | Manual. Rotating it signs every founder out. | Anyone can mint a session for any founder. Rotate at once. | |
| `DATABASE_URL` | RDS connection as `ally_app` | RDS / Secrets Manager rotation | Direct DB access, still bound by RLS as `ally_app` | |
| `SUPABASE_SERVICE_ROLE_KEY` | Waitlist approval (create user); **erasure (delete user)** | Supabase dashboard | Full control of every Supabase identity | |
| `SUPABASE_JWT_SECRET` | Legacy HS256 login tokens only | Supabase dashboard | Forge legacy logins. The issuer check (D-61) limits this to tokens shaped like this project's. | |
| `SUPABASE_WEBHOOK_SECRET` | `user.deleted` webhook | Change in Supabase and ECS together | Schedule deletion of any founder by identity | |
| `INTERNAL_JOBS_SECRET` | Every `/internal/jobs/*` call | Change in EventBridge and ECS together | Run any sweep, including `purge-legacy-memory?confirm=true` and `purge-raw-chat?include_legacy_deleted=true` | |
| `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET` | Payments | Razorpay dashboard | Payment forgery | |
| `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY` | LLM calls | Vendor dashboards | Cost; no founder data is readable through the key | |
| `GOOGLE_OAUTH_CLIENT_SECRET`, `GOOGLE_CALENDAR_CREDENTIALS_JSON` | Calendar | Google Cloud console | Impersonation of the OAuth client or service account | |
| `EMAIL_PASSWORD` | SMTP | Mail provider | Mail sent as Ally | |
| `CALENDAR_TOKEN_KEY` | Legacy Fernet calendar tokens only | Retire it, don't rotate it (R4) | Decrypts legacy refresh tokens that are still Fernet | |
| `ALLY_KMS_*_KEY_ARN`, `ALLY_INDEX_KEYS_WRAPPED` | KMS key references and wrapped index keys | Not secrets: ARNs and ciphertext | — | |
| `SENTRY_DSN` | Error reporting, if used (P-11) | Sentry | Event injection only | |

**Check.** In the ECS task definition, every row above except the ARNs comes from `secrets[]`, never from `environment` (J-7).

## R2. Suspected key compromise

The design is in [KEY_MANAGEMENT_DESIGN.md](KEY_MANAGEMENT_DESIGN.md) §4 and §10. Two key types are involved:

- A **data key** (DEK): one per founder per domain. It is stored wrapped in `founder_data_keys`.
- A **master key**: a KMS CMK, or the local master key outside production.

### A master key (CMK) may be exposed

1. **Contain.** Disable the CMK, or remove the task role's `kms:Decrypt` grant on it. Data encrypted under it now fails closed with `KeyUnwrapError`. Reads that hit encrypted rows fail; nothing falls back to plaintext. This is an outage by design.
2. **Create** a new CMK. Point `ALLY_KMS_DATA_KEY_ARN` (or the INTEGRATION/INDEX ARN) at it.
3. **Re-enable** the old CMK for **decrypt only**: a key policy that allows `kms:Decrypt` and denies `kms:Encrypt` and `kms:GenerateDataKey`. Existing DEKs can then be unwrapped again.
4. **Rotate every founder's DEK** in the affected domain:

   ```python
   CryptoService.rotate_founder_key(domain, founder_id, actor="admin:<your founder_id>", reason="CMK compromise <ticket>")
   ```

   New writes use the new version. Old versions become `decrypt_only`.
5. **Re-encrypt.** `CryptoService.reencrypt` re-encrypts one value under the current version. **There is no bulk re-encryption job yet** `[UNKNOWN until built]`. Until one exists, old ciphertext stays readable through the old CMK in decrypt-only mode.
6. Rotate the index key if it may be exposed. The runbook is in [KEY_MANAGEMENT_DESIGN.md](KEY_MANAGEMENT_DESIGN.md) §10.

**Check:**

```sql
SELECT domain, status, count(*) FROM founder_data_keys GROUP BY 1, 2 ORDER BY 1, 2;
```

### One founder's data key may be exposed

`rotate_founder_key` for that founder and domain. If the founder has asked to be erased, run the erasure (R5); it destroys every key the founder has.

### `SECRET_KEY` may be exposed

Rotate it. Every session ends, and founders sign in again. While Ally's tokens are still checked against `iss`/`aud` only when present (R7), a forged token without them is accepted. After the R7 flip, it is not.

## R3. Index keys

The runbook is in [KEY_MANAGEMENT_DESIGN.md](KEY_MANAGEMENT_DESIGN.md) §10.

## R4. Retiring the legacy calendar key (`CALENDAR_TOKEN_KEY`)

Legacy Fernet refresh tokens are upgraded to the central service one at a time, when they are next refreshed (Day 2).

1. Count what is left:

   ```sql
   SELECT count(*) FROM calendar_connections WHERE refresh_token_encrypted LIKE 'gAAAAA%';
   ```

2. When the count is 0 **and has stayed 0 for a full refresh cycle**, remove `CALENDAR_TOKEN_KEY` from the task definition. Then remove `LegacyFernetProvider` in a follow-up change.
3. If the count stalls above 0, those connections are dormant: their tokens are never refreshed. Disconnecting them (founder notice first) is a product call. Removing the key early makes them unreadable, so the founder has to reconnect.

## R5. Erasure sweep: reading it and fixing it

The design is in [RETENTION_AND_ERASURE_POLICY.md](RETENTION_AND_ERASURE_POLICY.md) §1 and §6. The schedule is in `backend/docs/DELETION-SCHEDULE.md`.

`POST /internal/jobs/process-deletions` returns one result per due founder:

| `status` | Meaning | Action |
|---|---|---|
| `executed` | Erased and stamped | None |
| `pending_storage` | The database erasure is committed, but stored objects remain. The founder is **not** stamped and stays due. | See "objects remaining" below. |
| `failed` + `error_type` | Nothing changed. Retried next sweep. | See the table below. |

| `error_type` | Usual cause | Fix |
|---|---|---|
| `ExternalErasureError` | Supabase admin key missing or wrong; Supabase or Google unreachable | Set `SUPABASE_SERVICE_ROLE_KEY` and `SUPABASE_URL`. A transient outage clears itself. |
| `ErasureIncomplete` | A table still has rows for the founder after the deletes; usually a new table missing from the policy lists | Add the table to `deletion_executor.py`. `tests/test_erasure_policy.py` should already have failed CI. |
| `ErasureError` "NOT NULL without a default" | A new `founders` column nobody classified | Classify it (keep, or give it a default) |
| `ErasureError` "founder not found" | The sweep ran without the admin RLS context | A code bug: the sweep must use `authorise_internal_job` |
| `ProgrammingError` / `InsufficientPrivilege` | `ally_app` lacks DELETE or UPDATE on a table (J-2) | `GRANT DELETE ON <table> TO ally_app` |

**Objects remaining.** These are rows in `pending_object_deletions`. Check which error is holding them:

```sql
SELECT kind, last_error_type, count(*), max(attempts)
  FROM pending_object_deletions GROUP BY 1, 2;
```

| `last_error_type` | Meaning |
|---|---|
| `StorageNotConfigured` | This process has no `ATTACHMENT_S3_BUCKET` |
| `ObjectStorageError` on `s3_prefix` | The task role lacks `s3:ListBucket` on the prefix (J-6) |
| `ObjectStorageError` on `s3_object` | The task role lacks `s3:DeleteObject` |

After fixing permissions, run `POST /internal/jobs/drain-object-deletions`, then let the next sweep stamp the founders.

**Alarms.** `deletion sweep completed` absent for 48 hours. `failed_count > 0` or `pending_storage_count > 0` on three consecutive days.

## R6. Turning on retention

The periods are product/legal decisions: P-1 and P-3 in [DAY1_SECURITY_DECISIONS.md](DAY1_SECURITY_DECISIONS.md). Until they are set, the jobs answer `not_configured` and delete nothing.

1. Set the decided values (`RAW_CHAT_RETENTION_DAYS`, `TELEMETRY_RETENTION_DAYS`, `USAGE_COUNTER_RETENTION_DAYS`, `WEBHOOK_LOG_RETENTION_DAYS`) and deploy.
2. Before scheduling anything, call each job once by hand and read the counts it reports.
3. Schedule them daily: `purge-raw-chat`, `purge-memory`, `purge-telemetry`, `purge-webhook-logs`, `drain-object-deletions`. Alarm on a missing `retention job completed` line per job.

**One-off backfills.** Each is run deliberately, once, after review. Never schedule them.

| Backfill | Procedure |
|---|---|
| Legacy WORKING/SESSION memory (M1) | `POST /internal/jobs/purge-legacy-memory` with no parameter is a dry run and reports `would_delete_count`. Then call it with `?confirm=true`. `remaining_count` must be 0. |
| Conversations soft-deleted before hard delete existed (RC-4) | `POST /internal/jobs/purge-raw-chat?include_legacy_deleted=true`. Repeat while `more` is true. |

## R7. Switches to flip later, and when

| Setting | Flip when | Effect |
|---|---|---|
| `JWT_REQUIRE_ISS_AUD=true` | `REFRESH_TOKEN_EXPIRE_DAYS` (30) after the Day 5 deploy | Ally tokens without `iss`/`aud` (minted before Day 5) are refused |
| `ADMIN_REQUIRE_CHAT_READ_REASON=true` | The admin frontend sends `X-Admin-Reason` | A raw-chat read without a reason of at least 10 characters is refused (RC-10) |
| Attachment DELETE default to hard delete (RC-6) | The composer stops relying on undoing a remove | A code change in `chat/router.py` |
| `TRUSTED_PROXY_HOPS` | Production's proxy chain is confirmed (J-15) | 1 for an ALB alone; 2 for CloudFront plus an ALB (the default) |
| uvicorn `--forwarded-allow-ips` | The VPC or load-balancer CIDR is known | Replace `"*"` in the `Dockerfile` (D-108) |

## R8. Suspected cross-founder exposure

1. **Scope it.**
   - Which route or job?
   - Does `admin_audit_log` show an admin read (`user.view`, `chat.view`, …) for the affected founder? Every single-founder admin read writes a row (D-105).
   - Do the request logs show the route? They hold route templates and founder ids only, never content.
2. **Check RLS is in force on the live database (J-2):**

   ```sql
   SELECT rolname, rolbypassrls FROM pg_roles WHERE rolname = 'ally_app';  -- expect false
   SELECT relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname = 'public' AND c.relkind IN ('r','p') AND NOT c.relrowsecurity
      AND EXISTS (SELECT 1 FROM information_schema.columns
                   WHERE table_name = c.relname AND column_name = 'founder_id');  -- expect no rows
   ```

3. Run `tests/test_cross_founder_pg.py` against a **copy of the schema**, never against production data. It fails if any founder table lacks isolation, or if any founder route serves another founder's id.
4. **Notification duties.** DPDP/GDPR timelines are a legal decision. Escalate early.

## R9. Restoring a backup

Before a restored database serves traffic, **erasures done after the snapshot must be replayed**. The procedure is in `backend/docs/RESTORE.md`, "Erasure replay".
