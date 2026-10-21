# Retention and Erasure Policy

Part of the Day 1 security design package. Tags are defined in [DATA_CLASSIFICATION.md](DATA_CLASSIFICATION.md).

## 1. Erasure flow (target) `[DECISION D-90]`

`[CODE]` today: `DELETE /privacy/account` sets `deletion_scheduled_at = now + 30d` (`app/privacy/service.py:388-402`). Then `POST /internal/jobs/process-deletions` runs `AccountDeletionExecutor.run` (`app/privacy/deletion_executor.py`). That executor:

- hard-deletes 35 tables;
- scrubs IP addresses on 3 tables;
- retains 5 tables;
- anonymises 11 `founders` columns;
- makes no S3, IdP or OAuth calls;
- skips non-FK errors.

Target order, all inside `AccountDeletionExecutor`, one founder at a time:

1. **Lock and gate.** Set `deletion_in_progress`. Block login for any founder with `deletion_requested_at` set (except cancel during the grace period) or `deletion_executed_at` set (D-91; `app/core/auth/dependencies.py`).
2. **External revocation.** These calls must succeed or be queued:
   - Google: revoke and delete `calendar_connections` (reuse `calendar_sync/connections.py:disconnect`).
   - Supabase Auth: delete the auth user via the service-role admin API (`app/services/supabase_admin.py`, new `delete_user`).
   - Cognito, if live: `AdminDeleteUser`.
3. **Object storage.** List and delete every object under these prefixes. Failures go onto `pending_object_deletions` and the sweep retries them. The founder is not stamped as erased until the queue for that founder is empty.
   - `attachments/{founder_id}/`
   - `attachments/avatars/{founder_id}/`
   - `attachments/vision/{founder_id}/`
   - `reports/{report_id}/`, for every `founder_reports` row (`report_id`s are collected before the DB deletes)
   - local `uploads/avatars|vision/{founder_id}.*`
4. **DB delete, anonymise and scrub** per §3, in one transaction.
5. **Crypto-shred.** Delete that founder's `founder_data_keys` rows ([KEY_MANAGEMENT_DESIGN.md](KEY_MANAGEMENT_DESIGN.md) D-71).
6. **Completeness check.** Count each founder-scoped table listed in §3 for the founder, and require the expected state. **Any** error, not only `IntegrityError`, aborts the run, which is retried on the next sweep (D-92). This changes the `[CODE]` behaviour that logs and continues.
7. **Stamp.** Write `deletion_executed_at` and an `audit_logs` event with no PII.

**Schedule.** `[CODE]` GitHub cron `internal-job-sweeps.yml` (`20 19 * * *`); EventBridge is documented but `[UNKNOWN]`. `[DECISION]` The production schedule must be EventBridge (or equivalent) **and** alert if no `process-deletions` heartbeat is seen for 48 hours.

**Grace period.** `[CODE]` 30 days (`DELETION_GRACE_DAYS`). `[PRODUCT/LEGAL DECISION]` Confirm against the published privacy policy.

**Supabase `user.deleted` webhook.** `[CODE]` `webhooks/supabase.py` sets no RLS context. `[DECISION]` Set the admin RLS context after the secret check, and use `hmac.compare_digest` (D-101).

## 2. Retention jobs (target)

| Job (`/api/v1/internal/jobs/…`) | Purges | Period |
|---|---|---|
| `purge-raw-chat` (new) | `messages`, `conversations`, `file_uploads` and S3 attachment objects past `RAW_CHAT_RETENTION_DAYS` since `last_message_at`; drains `pending_object_deletions` | `[PRODUCT/LEGAL DECISION]` proposal 90 days |
| `purge-memory` (new) | `proposed` memories older than 14 days; `archived` memories older than 30 days; rejected fingerprints older than 30 days | [MEMORY_CONTRACT.md](MEMORY_CONTRACT.md) |
| `purge-telemetry` (new) | `llm_call_log`, `rag_retrieval_log`, `analytics_events`, `daily_token_usage`, `plan_call_usage` | `[PRODUCT/LEGAL DECISION]` proposal: 90 days for `llm_call_log` and `rag_retrieval_log`; 13 months for usage counters (billing reconciliation) |
| `purge-webhook-logs` (new) | `webhook_logs` | `[PRODUCT/LEGAL DECISION]` proposal 90 days |
| `assign-daily-quotes` (`[CODE]`) | `founder_daily_quotes` older than 60 days | keep |
| revoke path (`[CODE]` `session_store.py:84`) | expired `revoked_tokens` | keep |
| `founders.data_retention_expires_at` | `[CODE]` set to signup + 2 years and never read | `[PRODUCT/LEGAL DECISION]` Either define inactive-account deletion using it, or drop the column. |

## 3. Authoritative table policy

**Action column:**

- **DELETE**: hard delete of the founder's rows.
- **ANON**: anonymise in place.
- **RETAIN**: keep, with any scrubbing named.

**Today:** `HD` = in `_HARD_DELETE_TABLES`; `SCRUB` = in `_SCRUB_COLUMNS_RETAIN_ROW`; `RET` = in `_RETAIN_AS_IS_PENDING_LEGAL`; `—` = not touched.

**Backup column:** every DB row lives on in RDS automated backups for the backup retention window (`[DOC]` 7 days, `[UNKNOWN]` verified). The column says what a restore requires (§5).

| Table | Today | Action | Reason | Storage cleanup | LLM / external cleanup | Backup |
|---|---|---|---|---|---|---|
| `founders` | anon (11 cols) | **ANON** (full) | Tombstone keeps FK targets for ledgers. **Null:** every APP-ENCRYPT column in [ENCRYPTION_BOUNDARY.md](ENCRYPTION_BOUNDARY.md), plus `avatar_url`, `avatar_storage_path`, `phone`, `business_name`, `admin_notes`, `cognito_sub`, `linkedin_url`, `website`, `first_impression`. **Replace:** `email` → `deleted-founder-{id}@erased.ally.local` (keeps `[CODE]`); `full_name` → `Deleted Founder`; `user_id` → a fresh random UUID that is not linked to any IdP user. **Keep:** `founder_id`, `plan_type`, `stage_id`, `industry`, timestamps, `deletion_*` | avatar objects | Delete IdP user; revoke Google | Replay erasure after restore |
| `founder_context` | HD | DELETE | Content | — | — | replay |
| `founder_dna_answers`, `current_problem_answers` | HD | DELETE | Content | — | — | replay |
| `sessions`, `answers`, `detected_root_causes`, `stage_assessments` | HD | DELETE | Content | — | — | replay |
| `founder_reports` | HD | DELETE | Content | `reports/{report_id}/*` objects | — | replay |
| `internal_intelligence_reports` | HD | DELETE | S4 | — | — | replay |
| `report_shares` | HD | DELETE | Credential | — | — | replay |
| `founder_feedback` | HD | DELETE | Content | — | — | replay |
| `conversations`, `messages`, `file_uploads` | HD | DELETE | Raw chat | `attachments/{fid}/*` objects | — | replay |
| `suggestions`, `suggestion_feedback` | HD | DELETE | | — | — | replay |
| `founder_memory`, `founder_memory_events` | HD | DELETE | | — | — | replay |
| `rag_retrieval_log`, `llm_call_log`, `daily_token_usage`, `plan_call_usage`, `unbilled_usage` | HD | DELETE | Telemetry | — | Provider-side retention: `[UNKNOWN]` (vendor ZDR) | replay |
| `user_token_usage` | — | **DELETE** | Telemetry | — | — | replay |
| `analytics_events`, `cookie_preferences` | HD | DELETE | | — | — | replay |
| `notifications`, `daily_actions`, `founder_visual_choices` | HD | DELETE | | — | — | replay |
| `planning_plans`, `planning_goals`, `planning_tasks`, `planning_reminders` | HD | DELETE | Workspace | — | Google Calendar events created by task sync (`calendar_event_id`) are deleted via the API before the revoke. `[UNKNOWN]`: confirm the sync creates events in the founder's calendar. | replay |
| `founder_goals`, `achievements`, `framework_usage` | — | **DELETE** | Workspace | — | — | replay |
| `vision_territories`, `vision_summary` | — | **DELETE** | Workspace | `attachments/vision/{fid}/*` objects | — | replay |
| `founder_dimension_profile`, `founder_daily_quotes`, `founder_settings`, `feature_flag_overrides`, `broadcast_reads` | — | **DELETE** | | — | — | replay |
| `calendar_connections` | — | **DELETE** after revoke | Secret | — | Google token revoke | replay |
| `support_bot_misses` | — | **DELETE** | Content | — | — | replay |
| `discovery_calls`, `admin_notes` | HD | DELETE | | — | Google Calendar event on the team calendar (`services/calendar.py`) is cancelled or deleted. `[UNKNOWN]`: confirm the attendee email is removed. | replay |
| `data_deletion_requests` | HD | **RETAIN** (changed) | Proof that erasure ran. `[PRODUCT/LEGAL DECISION]` | — | — | — |
| `privacy_requests` | RET | RETAIN; null `request_details`, `processing_notes` | Accountability for DPDP requests. `[PRODUCT/LEGAL DECISION]` on the period | — | — | — |
| `founder_consents` | RET | RETAIN; scrub `ip_address` (new) | Consent proof. `[PRODUCT/LEGAL DECISION]` on the period | — | — | — |
| `consents`, `consent_history` | SCRUB | RETAIN; scrub IP and browser | same | — | — | — |
| `audit_logs` | SCRUB | RETAIN; scrub IP and browser **and** strip `action_details.email` (new) | Accountability | — | — | — |
| `admin_audit_log` | — | RETAIN; replace email values in `old_value` / `new_value` with `[erased]` | Admin accountability. `[PRODUCT/LEGAL DECISION]` on the period | — | — | — |
| `webhook_logs` | — | **ANON**: null `payload` for the founder (keep event id, type, status) | Payment reconciliation needs ids, not payloads | — | — | — |
| `payments`, `subscriptions`, `credit_transactions`, `coupon_redemptions` | RET | RETAIN; null `cancellation_reason`, `reason` (free text) | Tax and accounting. `[PRODUCT/LEGAL DECISION]` on the period (e.g. statutory years) | Invoices at `payments.invoice_url` are Razorpay-hosted. `[UNKNOWN]`: Razorpay customer deletion. | Razorpay retains its own records (vendor) | — |
| `aws_marketplace_customers` | RET | RETAIN as is: `product_code`, `customer_aws_account_id`, `license_arn`, `customer_identifier` (legacy, usually NULL), `founder_id` (→ the anonymised tombstone), `linked_at`, `capacity_exemption_claimed_at` (a timestamp; no personal data), timestamps | Billing identity for reconciling what AWS bills. `[PRODUCT/LEGAL DECISION]`: whether an AWS account id is personal data for an individual buyer, the period, and whether to unlink (`founder_id`/`linked_at` → NULL) instead. See `backend/docs/AWS_MARKETPLACE.md` §4a | — | AWS retains its own records; erasure does **not** cancel the Marketplace subscription (only the buyer can, in AWS) | — |
| `aws_marketplace_registration_handles` | — (no founder column) | Untouched by erasure: SHA-256 hash, `customer_id`, timestamps. Swept one day after expiry by the next registration | No personal data | — | — | — |
| `waitlist_registrations` | — | **DELETE**, matched by the original email captured before anonymisation | Pre-account PII | — | — | replay |
| `revoked_tokens` | n/a | (pruned) | No PII | — | — | — |
| `founder_data_keys` (Day 2) | n/a | **DELETE** (crypto-shred) | | — | — | the restored DB contains wrapped DEKs: replay |
| `session_context_facts` | — | **UNKNOWN**: no app reference found; verify the contents | | | | |

**Local disk:** `backend/uploads/avatars`, `uploads/vision` (local fallback). Delete the founder's files. `[DECISION]` Production must not use the local fallback, because ECS storage is ephemeral (D-35).

## 4. Logs and third parties

| Store | Founder data present `[CODE]` | Policy |
|---|---|---|
| CloudWatch `/ecs/ally-backend-task` | `founder_id`, emails in some lines, request paths (share tokens), frontend error URLs and stacks, task titles | After the logging contract (D-62–D-66) lands, it holds no content or emails. Retention `[PRODUCT/LEGAL DECISION]`, proposal 30 days. Logs are not erased per founder; they expire. |
| Sentry (if `SENTRY_DSN`) | Possibly request bodies and frame locals | Scrubber (D-65). Retention per Sentry org setting `[UNKNOWN]`. |
| LLM vendors | Prompts | Covered by vendor ZDR/DPA `[UNKNOWN]`. No per-founder deletion API is assumed. |
| Google (OAuth grant, calendar events) | Tokens, events | Revoke and delete in erasure step 2 |
| Supabase Auth | Auth user (email) | Delete in erasure step 2 |
| Old Supabase Postgres | `[UNKNOWN]` whether founder rows from before the RDS migration remain | Must be verified, then purged (§J of [DAY1_SECURITY_DECISIONS.md](DAY1_SECURITY_DECISIONS.md)) |
| Razorpay | Customer and payment records | Vendor-retained. `[PRODUCT/LEGAL DECISION]` |

## 5. Backups `[DECISION D-95]`

1. RDS automated backups age out at the retention window. `[DOC]` 7 days; `[UNKNOWN]` verify. Erasure is **not** applied to backups in place.
2. **Erasure replay.** `data_deletion_requests` (now retained) is the replay list. Any restore of production data to any environment must run `process-deletions` for every founder with `deletion_executed_at` set **before** the restored DB serves traffic. Day 5 adds this to `backend/docs/RESTORE.md`.
3. Manual snapshots and cross-region copies remain `[UNKNOWN]`. Production S3 versioning is enabled. Founder erasure therefore permanently deletes current and noncurrent object versions plus delete markers under the founder-scoped attachment/report prefixes; there is no S3 lifecycle configuration to age these out automatically.
4. **Production data copies.** Copying production data to staging or local is forbidden `[DECISION]`. Reference-data dumps (`scripts/dump_reference_data.py`) stay restricted to their allowlist (`[CODE]` already).

## 6. Day 4 implementation notes

Day 4 implemented the lifecycle and security-testing parts of this policy. Nothing was deployed, no AWS resource was configured, no plaintext column was dropped, and no backfill was run.

### 6.1 What is implemented

**Account erasure (D-90, D-92).** The code is `app/privacy/deletion_executor.py`. External calls are in `app/privacy/erasure_external.py`.

| Step | Code |
|---|---|
| External revocation, before any DB change | Calendar events deleted (best effort). Google grant revoked: 200 or 400 is final; transport error, 5xx or an unavailable key provider aborts the run. Supabase Auth user deleted via `supabase_admin.delete_auth_user`: 200, 204 or 404 is final; anything else aborts. |
| Object locations | Queued in the new `pending_object_deletions` table **in the same transaction** as the row deletes. This covers row-named keys (`file_uploads.storage_path`, `avatar_storage_path`, `vision_territories.image_storage_path`, `pdf_storage_key`), the founder-scoped S3 prefixes, and local upload globs. |
| DB delete, scrub, anonymise | One transaction. The policy lists cover every table in §3. `founders` anonymisation is now **default-deny**: every column not in the keep set (`founder_id`, `plan_type`, `stage_id`, `industry`, `status`, `*_at`, `deletion_*`) is nulled, or reset to its default when NOT NULL. A NOT NULL column with no default aborts the run until someone classifies it. |
| Crypto-shred | `destroy_founder_keys(actor="system:erasure")`. If no provider is configured, the repository is used directly, so erasure never depends on encryption being switched on. |
| Completeness check | Before commit. Every DELETE table counts 0 for the founder. The founder row has no identifying value left. No live wrapped key remains. Webhook payloads and audit IPs are scrubbed. |
| Identity tombstone | SHA-256 of `user_id` and `cognito_sub` in the new `erased_identities` table (D-91). |
| Stamp | Only when the founder's object queue is empty: `deletion_executed_at`, `data_deletion_requests.status = completed`, and one `audit_logs` row with counts only. |

- If a storage call fails, the result is `pending_storage`. The founder stays due, and the next sweep re-runs (every step is idempotent) and re-drains.
- **Any** error aborts that founder's run. The sweep reports `error_type` only, never the exception text.

**Table-policy changes against the earlier code:**

- Added to DELETE: `user_token_usage`, `founder_goals`, `achievements`, `framework_usage`, `vision_territories`, `vision_summary`, `founder_dimension_profile`, `founder_daily_quotes`, `founder_settings`, `feature_flag_overrides`, `broadcast_reads`, `calendar_connections` (after revoke), `support_bot_misses`, and `waitlist_registrations` (matched by the original email or identity).
- `session_context_facts` rows are deleted via the founder's sessions.
- `data_deletion_requests` is now RETAIN.
- `founder_feedback` is now deleted before `founder_reports` and `sessions`; it references both. The new ordering test found this.
- Scrubs added: `founder_consents.ip_address`, `privacy_requests` free text, `subscriptions.cancellation_reason`, `credit_transactions.reason`, `webhook_logs.payload`, `audit_logs.action_details.email`, and email values in `admin_audit_log`.
- `tests/test_erasure_policy.py` fails CI if any founder-scoped table (ORM or RLS migration list) has no erasure action, has two, or is deleted before a table that references it.

**Login block (D-91)** is in `app/core/auth/dependencies.py:account_state`:

- Erased account: every route, `/auth/refresh`, `/auth/resume` and `/auth/session` answer 403. The session check comes before provisioning, so an erased identity cannot re-create a founder.
- Account in the deletion grace window: only `/api/v1/auth/*` and `/api/v1/privacy/*` work (status, export, cancel). Every other route answers 403 with a "scheduled for deletion" message. The frontend's `DeletionPendingGate` already covers this.

**Raw chat (RC-2, RC-4, RC-6, RC-7, RC-10).** The code is `app/lifecycle/raw_chat.py`.

- **Conversation delete is hard.** These are removed in one transaction, and the API answers after commit:
  - messages
  - attachments (rows, plus objects via the queue)
  - suggestions
  - `rag_retrieval_log` rows; their FK is SET NULL, which would otherwise keep the query text
  - one content-free `audit_logs` row is written
- **Restore** works only from archived. A deleted conversation is gone; a legacy soft-deleted row answers 409.
- **Attachments:** `?mode=delete` is a hard delete. A soft-deleted attachment cannot be restored.
- **Listings:** the dashboard and the admin timeline list `active` conversations only. The admin chat list and view hide `deleted` rows.

**Retention jobs.** The code is `app/lifecycle/retention.py`; the endpoints are `/api/v1/internal/jobs/…`.

| Job | Purges | Period setting |
|---|---|---|
| `purge-raw-chat` | Conversations idle past the period; legacy soft-deleted chat only with `?include_legacy_deleted=true` | `RAW_CHAT_RETENTION_DAYS` |
| `drain-object-deletions` | Queued object deletions | none |
| `purge-memory` | Expired memories; archived memories past the period | `MEMORY_ARCHIVED_RETENTION_DAYS` (30, a MEMORY_CONTRACT decision) |
| `purge-legacy-memory` | M1: WORKING/SESSION memory rows. A dry run unless `?confirm=true` | none |
| `purge-telemetry` | Telemetry and usage counters past their periods | `TELEMETRY_RETENTION_DAYS`, `USAGE_COUNTER_RETENTION_DAYS` |
| `purge-webhook-logs` | Webhook logs past the period | `WEBHOOK_LOG_RETENTION_DAYS` |

- Every product/legal period (P-1, P-3) is unset by default, so each such job answers `not_configured` and deletes nothing.
- `RAW_CHAT_RETENTION_DAYS=0` (never purge) is refused in production with a 409.
- Each job logs one `retention job completed` line with `job` and counts. That line is the heartbeat for an absence alarm.

**Security fixes made while testing:**

| Decision | Fix |
|---|---|
| D-100 | `reports/routes.py:_owned_report` returns 404, not 403, for another founder's report. |
| D-101 | Internal-jobs and Supabase webhook secrets are compared with `hmac.compare_digest`. The Supabase `user.deleted` webhook sets the admin RLS context after its secret check; before this it could not see the founder as `ally_app`. |
| D-62 | `create_engine(hide_parameters=True)`. The `httpx` logger is set to WARNING. Email recipients and subjects are no longer logged (`services/email.py`, `services/waitlist.py`). |
| D-64 | The request log records the route template (`/api/v1/reports/shared/{token}/view`), or `unmatched`, never the concrete path. |
| RLS gap | `founder_daily_quotes` had no RLS at all. Migration `e2b7c4d9a161` adds the founder-isolation policy. |
| Grant gap | `support_bot_misses` lacked a DELETE grant for `ally_app`; migration `e2b7c4d9a161` adds it. |
| Background RLS | `_fill_dna_summaries` (background task) now runs under the founder's own RLS context. On RDS it previously read nothing (ENCRYPTION_BOUNDARY §5). |

**Tests and CI.**

- The new Postgres harness (`tests/day4_pg_harness.py`) builds the ORM schema and runs the **real** RLS migrations (`d91c6e4b72aa`, `4aa14aee3a4e`, `8f6c2a1d9b7e`, `c9f41b8e3a07`, `e2b7c4d9a161`).
- Every Postgres test runs as the `ally_app` role:

| Test file | Covers |
|---|---|
| `test_erasure_pg.py` | Erasure |
| `test_account_lifecycle_pg.py` | D-91 |
| `test_raw_chat_lifecycle_pg.py` | RC-2/4/6/7/10 |
| `test_retention_pg.py` | Retention jobs |
| `test_cross_founder_pg.py` | D-104 |

- `test_cross_founder_pg.py` checks:
  - Every founder table has RLS and an `ally_app` policy.
  - Founder B reads, changes and forges none of A's rows.
  - B's token gets 404 on all 48 parameterised founder routes with A's ids.
  - A non-admin token gets 401 or 403 on all 55 admin operations, through the real `PanelRegistry`.
- No-database tests:
  - `test_erasure_policy.py`
  - `test_erasure_external.py`
  - `test_log_redaction.py` (D-63)
- CI runs them in `backend-safety` and `crypto-postgres`.

### 6.2 Deviations from the design, and why

| Design | Implemented | Reason |
|---|---|---|
| D-62: strict allowlist of `extra` log keys | Keys that name content, contact details or credentials are dropped and listed in `redacted_keys`. Emails, bearer tokens, JWTs, ally1 envelopes and Fernet tokens are scrubbed from every message, extra value and traceback. | The formatter moved **off** an allowlist because it silently dropped diagnostic fields, and CloudWatch alarms read several extra keys. Moving call sites from `"error": str(exc)` to `error_type` is still to do (§6.4). |
| §1 order: object storage before the DB delete | Object locations are queued inside the DB transaction; deletion runs after commit; stamping waits for the queue to empty. | Deleting objects first and then failing the transaction would lose data that the rows still claim exists. The queue makes the location durable before the rows go. |
| D-71: delete `founder_data_keys` rows | Rows are kept as `destroyed` tombstones (no key material, `destroyed_by=system:erasure`). | This is the Day 2 design: tombstones block re-creating keys for an erased founder. |
| RC-2: answer 204 | 200 with the conversation as it was, marked `deleted`. Sent only after commit. | Frontend compatibility (`services/chat.js` reads the body). |
| RC-6: DELETE is hard by default; archive moves to `?mode=archive` | DELETE still archives by default; `?mode=delete` is hard. | The composer's optimistic remove rolls back through `/restore`. Flipping the default needs that frontend change first. |
| RC-2: delete the conversation's `proposed` memories | Not done. | No memory row links to a conversation until M2 adds `source_conversation_id`. Chat no longer writes memory (Day 3), and M1 removes the legacy copies. |
| §1: Cognito `AdminDeleteUser`; cancel the discovery-call team-calendar event | Not done. | There is no live Cognito path, and `services/calendar.py` has no cancel API. |

### 6.3 Deploy prerequisites `[UNKNOWN]` (verify before enabling the sweep)

1. **Supabase admin key.** Where `AUTH_PROVIDER=supabase`, `SUPABASE_SERVICE_ROLE_KEY` and `SUPABASE_URL` must be set. Otherwise every erasure aborts with `ExternalErasureError`: fail-closed, and visible as `failed_count` (J-13).
2. **S3 permissions.** The production bucket is versioned, so erasure must remove
   current objects, noncurrent versions and delete markers. The runtime EC2 role needs:
   - `s3:ListBucket` on the storage bucket
   - `s3:ListBucketVersions` scoped by `s3:prefix` to `attachments/*` and `reports/*`
   - `s3:GetObject`, `s3:PutObject`, `s3:DeleteObject` and `s3:DeleteObjectVersion`
     on `attachments/*` and `reports/*`

   The durable deletion queue uses the version-aware storage methods for S3 refs. Any
   listing or version-delete failure is fail-closed: the queue row remains and the founder
   stays `pending_storage` until a later retry succeeds (J-6).
3. **`ally_app` grants.** `ally_app` needs DELETE (and UPDATE for scrubs) on every DELETE and SCRUB table. Most legacy grants came from infrastructure, not migrations (J-2). The test harness grants everything, so it cannot see a missing grant. A missing grant aborts erasure; it does not skip the table.
4. **Migration first.** Run migration `e2b7c4d9a161` before deploying the code:
   - The sweep needs `pending_object_deletions`.
   - Auth fails open, with a warning, while `erased_identities` is missing.
5. **Schedules.** None of the new jobs is scheduled (J-14). `purge-raw-chat` and `purge-legacy-memory` with their opt-in flags are one-off operations, to be run deliberately after review. They are not part of any schedule.
6. **Alarms.** Add alarms on:
   - absence of `retention job completed` for each scheduled job
   - `pending_storage_count` on the deletion sweep

### 6.4 Still open after Day 4

| Area | Open item | Decision |
|---|---|---|
| Media | Signed or authenticated avatar and vision serving; needs a frontend change | D-35 |
| Memory | Post-hoc message "forget" endpoint | RC-9 |
| Memory | Account-level `memory_enabled` | — |
| Memory | M2 memory schema | — |
| Admin | Audit of admin reads | D-105 |
| Admin | Admin identity by `user_id` | D-60 |
| Sharing | Share tokens stored as hashes | D-31 |
| Auth | Dev provider gated to local/test | D-61 |
| Network | Client IP handling | D-108 |
| Logging | Sentry scrubber | D-65 |
| Logging | Moving every `"error": str(exc)` call site to `error_type`, then the strict D-62 allowlist | D-62 |
| Restore | Replay note in `backend/docs/RESTORE.md` | §5 |

**Pre-existing bugs found on Day 4, not fixed (out of scope):**

- `webhook_logs.source` has a CHECK that does not allow `'supabase'`. The Supabase webhook's log insert therefore fails, and the failure is swallowed.
- `supabase_admin.last_sign_in_at` returns the user's **email** field, not the sign-in time.
- `session_context_facts` has no `founder_id` and no RLS.
