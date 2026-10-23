# Step 9: Encryption Backfill Plan (revised)

Status: **for review.** The code is in this branch. Nothing has run against staging or production.

This plan converts the plaintext rows written before Day 3 into the encrypted form, and it also covers the way back. It reuses the Day 3 machinery without changing it:

- the `<column>_enc` sibling columns (migration `d8a3f1c05b42`)
- `founder_data_keys` and `CryptoService` (`app/core/crypto/service.py`)
- the field catalog (`app/core/crypto/catalog.py`)
- the dual-read rule (`app/core/crypto/fields.py`)

| Piece | Where |
|---|---|
| Backfill engine (encrypt, decrypt, verify, status) | `backend/app/core/crypto/backfill.py` |
| Operator command | `python -m app.jobs.crypto_backfill …` (`backend/app/jobs/crypto_backfill.py`) |
| Progress and failure tables | migration `5e1b7c9d2a40` |
| Rollback write switch | `ALLY_ENCRYPT_NEW_WRITES` (`app/core/config.py`, `fields.encryption_enabled`) |
| Shared projection rule | `app/core/crypto/projections.py` (moved from `reasoning/service.py`, re-exported) |
| Downgrade guard | `d8a3f1c05b42.downgrade()` refuses while any ciphertext exists |
| Postgres tests | `backend/tests/test_crypto_backfill_pg.py` (CI: `crypto-postgres` job) |

## 0. Decisions this plan asks you to sign off

| # | Decision | Recommendation |
|---|---|---|
| S9-1 | `internal_intelligence_reports.psychological_state` | **KEEP-PLAINTEXT** (§6.1) |
| S9-2 | `founder_reports.has_red_flags` | **KEEP-PLAINTEXT projection**, same class as `business_health_band` (§6.2) |
| S9-3 | Attachment bytes in a right-of-access export | Metadata now; bytes on request only (§7.1). Legal call. |
| S9-4 | `file_uploads.file_name` and `checksum` | Encrypt `file_name` and HMAC `checksum` in a follow-up step, not in this backfill (§7.2) |
| S9-5 | When to drop the plaintext columns | Not in Step 9. Only after two clean verifies and a backup cycle (§4, step 8). |

## 1. Scope

All 17 catalog fields:

- **16 text or JSON fields.** These come from the `EncryptedAttribute` declarations on the models, so each placeholder is exactly what a live write uses.
- **`file_uploads.content`.** Inline BYTEA or the S3 object body, marked by `content_encryption`.

`field_specs()` fails if `catalog.BY_TABLE` and the ORM disagree. A field added later cannot be silently skipped. The test `test_specs_cover_every_catalog_field_with_the_orm_placeholders` covers this.

Out of scope: calendar tokens (their own Fernet migration, KEY_MANAGEMENT_DESIGN.md §8), and dropping the plaintext columns (§4, step 8).

## 2. How a row is converted

### Encrypt (legacy plaintext → ciphertext)

A row is selected when it holds a value and has no ciphertext, using the same rule as `fields.has_ciphertext`:

```
(<col>_enc IS NULL OR <col>_enc = '') AND <col> IS NOT NULL [AND jsonb_typeof(<col>) <> 'null']
```

1. **Seal.** `CryptoService.encrypt` or `encrypt_json` seals the value, with the same `(domain, table, column)` AAD as a live write.
2. **Key.** The founder's data key is created in `founder_data_keys` on first use. This happens inside the batch transaction, so a rolled-back batch leaves no unusable key. The repository's existing `after_commit` logic handles this.
3. **Write.** In one `UPDATE`, the plaintext column becomes the field's placeholder and `<col>_enc` gets the envelope.
   - Placeholders: `''` for the NOT NULL text columns, `{}` for `category_risk_scores`, SQL `NULL` otherwise.
4. **Report projections.** For `founder_reports.business_dna`, if `has_red_flags IS NULL` (a row written before the projection columns existed), the projections are computed from the plaintext in the same `UPDATE`, before the plaintext is replaced.
   - They are computed by `business_dna_projections()`, the function the report writer uses, so a backfilled row and a fresh row cannot differ.
   - Rows that already carry projections keep them.
   - This is tested in `test_projections_are_derived_before_business_dna_is_encrypted`: the dashboard band and the quotes red-flag test give the same answers before and after.
5. **Attachments.**
   - **Inline bytes** are replaced by the binary envelope, and the marker is set.
   - **S3 bodies** are written as an envelope to a **new** key, `attachments/{founder}/{external_id}.{random}.ally1`.
     - The row is repointed in the same transaction that queues the old plaintext object in `pending_object_deletions`; the existing drain job deletes it.
     - A rolled-back row deletes the new orphan object straight away.
     - Keys are never reused, so a deletion still queued for an older key can never hit a live object.
     - The new key no longer carries the plaintext file extension.

### Decrypt (the rollback)

This is the reverse. Rows with ciphertext get their plaintext column back and `<col>_enc` set to `NULL`. Attachments go back to plaintext bytes; S3 objects are written to a new key with the original extension, and the envelope object is queued for deletion. Projections are left in place, because they stay correct.

### Verify (read-only)

Per field, `verify` reports:

- `plaintext_rows`: still to encrypt
- `encrypted_rows`: still to decrypt during a rollback
- `empty_rows`: SQL `NULL`, JSON `null`, or no bytes; nothing to do
- `json_null_placeholders`
- open row failures
- `projection_gaps`: encrypted `business_dna` with no `has_red_flags`

`verify --sample N` also decrypts N random encrypted rows per field with the current provider. That proves the ciphertext is readable before anyone deletes a backup or a plaintext column.

Exit code 3 means work remains, a sample failed, or a row failure is still open.

## 3. Batch sizes, concurrency, progress, failure recovery

| Setting | Default | Why |
|---|---|---|
| `--batch-size` | 200 rows per transaction (max 2000) | Keeps row locks and WAL per commit small. The per-founder data key is cached (`ALLY_DEK_CACHE_*`), so KMS calls scale with distinct founders, not rows. |
| `--attachment-batch-size` | 20 | Each S3 row is a GET plus a PUT of up to 25 MiB |
| `--sleep` | 0.05 s between batches | Leaves room for live traffic. Raise it if RDS CPU or replica lag climbs. |
| `lock_timeout` / `statement_timeout` | 5 s / 60 s, `SET LOCAL` per transaction | A row held by a live request is waited for, never skipped |
| `--max-rows` | unlimited | Bounds a maintenance window. The run stops with `status = stopped` and resumes next time. |
| `--max-failures` | 100 per run | Stops a run that is failing row by row |

Throughput has not been measured. Do a staging dry run first (§4, step 3) and size the windows from it.

**Concurrency safeguards**

- **One runner.** The job holds a session-level `pg_try_advisory_lock` on its own connection for the whole run. A second runner exits with code 2 before touching anything (`test_a_second_runner_is_refused_while_the_lock_is_held`).
- **Live writers.** The batch locks its rows `FOR UPDATE`.
  - A live write to the same row waits for the batch commit, then writes its own value: encrypted with writes ON, plaintext with them OFF. Both are valid states.
  - App writes always set the plaintext and `_enc` columns together (`EncryptedAttribute.__set__`), and nothing mutates JSON in place, so no half-written row can result.
  - If the batch cannot get a lock, it backs off and retries 4 times, then stops. It never skips a row, so a keyset cursor cannot run past it (`test_live_writer_holding_a_row_lock_does_not_skip_it`).
- **RLS.** The job runs as `ally_app` under `set_admin_rls_context`, like the other sweeps (`test_runs_as_ally_app_under_the_admin_rls_context`).

**Progress tracking**

`crypto_backfill_progress` has one row per `(field, mode)`. It holds a keyset cursor (last primary key committed), counters, status (`running`, `done`, `stopped`, `aborted`), the last error class and timestamps.

- The cursor advances **in the same transaction** as the rows it covers, so a crash loses at most one uncommitted batch.
- `python -m app.jobs.crypto_backfill status` prints the table.
- Neither table holds founder content, ciphertext or a `founder_id`.

**Failure recovery**

| Failure | What happens |
|---|---|
| One bad row (destroyed key of an erased founder, oversize value, lock timeout, a missing S3 object) | The batch rolls back and is retried **one row per transaction**. The bad row goes into `crypto_backfill_failures` with its primary key and error class; the rest commit. `--retry-failures` re-runs only those rows, and rows that were fixed or deleted since then are marked resolved. |
| Systemic (`EncryptionUnavailableError`, database connection lost, an S3 row with no storage configured) | The run aborts with exit code 1 and status `aborted`. It does not record thousands of identical row failures. Committed batches stay committed. Fix the cause and re-run; it resumes from the cursor. |
| Crash or kill | Same as an abort. The uncommitted batch rolls back and the advisory lock is released with the connection. |
| Re-running | Always safe. Selection is by the row's current form, so converted rows never match again (`--restart` only resets the cursor). |

## 4. Procedure

1. **Pre-checks.**
   - KMS keys exist and `ALLY_KEY_PROVIDER=kms` is live.
   - `verify` runs clean on the new writes.
   - Point-in-time recovery is enabled.
   - Take a manual RDS snapshot. It is the last copy with plaintext, so record it (§5.3).
2. **Deploy this branch.** Run migration `5e1b7c9d2a40`. Confirm `ALLY_ENCRYPT_NEW_WRITES` is unset or `true`. Pause the `process-deletions` sweep for the window (§9).
3. **Staging dry run.** Run a full `encrypt` and `verify --sample 50`. Then rehearse the rollback (§5.2) end to end and time both.
4. **Production, smallest fields first:**
   `--fields conversations.title,founder_memory.content,sessions.category_risk_scores`, then the answers, then reports and internal reports, then `messages.content`, then `file_uploads.content`. Use `--max-rows` windows if needed.
5. After each group, run `verify --fields <group> --sample 50`. Check app error rates for `DecryptionError` and `EncryptionUnavailableError`.
6. Run `--retry-failures` and triage anything left open. A destroyed-key row belongs to an erased founder and should be deleted by erasure, not encrypted.
7. **Final check.** `verify --sample 200` must exit 0 on two days in a row.
8. **Not in Step 9.** After a full backup-retention cycle, a later migration drops the plaintext columns and the COALESCE fallbacks (`dashboard/repository.py:111`, `quotes/service.py:183-188`).

## 5. Rollback plan

Once ciphertext exists, **clearing `ALLY_KEY_PROVIDER` makes those rows unreadable.**

- Reads fail closed with `EncryptionUnavailableError`. They never show the placeholder.
- `test_provider_off_with_ciphertext_fails_closed` proves this.
- Every rollback path below therefore keeps the provider ON until the ciphertext is gone.

### 5.1 Stop, keep what is done (most incidents)

Kill the job. Committed batches are correct and readable through the dual-read path; nothing else is needed. Re-run when ready.

### 5.2 Full rollback to plaintext

1. Set **`ALLY_ENCRYPT_NEW_WRITES=false`** on the app and redeploy.
   - New writes go to the plaintext column again.
   - Every existing ciphertext still decrypts, because the provider stays configured.
   - Any app update to an encrypted row writes it back as plaintext.
2. Run `python -m app.jobs.crypto_backfill decrypt` with the same env file. It **refuses** while `ALLY_ENCRYPT_NEW_WRITES` is still true, because new ciphertext would keep appearing behind it.
3. Run `python -m app.jobs.crypto_backfill verify --expect plaintext`. It must exit 0, meaning `encrypted_rows = 0` for every field.
4. Only now may `ALLY_KEY_PROVIDER` be cleared.

`test_rollback_writes_switch_then_decrypt_then_provider_off` runs this exact sequence with the provider cleared at the end. Every row, including inline and S3 attachments, reads back unchanged.

### 5.3 What a rollback never does

- **It never deletes or destroys `founder_data_keys` or the KMS keys.** Snapshots and point-in-time-recovery backups taken while data was encrypted can only be read with them. Keys are retired only by erasure, or by the documented rotation and retirement runbooks.
- **It never downgrades `d8a3f1c05b42` while ciphertext exists.** The downgrade now refuses (`test_day3_downgrade_refuses_while_ciphertext_exists`), because dropping the `_enc` columns would destroy the only copy.
- **It is not a database restore.** Restoring the pre-backfill snapshot (§4, step 1) loses every write since then. It is the last resort, and it follows RUNBOOKS.md R9.

## 6. Encryption-boundary decisions

### 6.1 `psychological_state`: KEEP-PLAINTEXT (S9-1)

The two places in ENCRYPTION_BOUNDARY.md contradict each other: §2 says APP-ENCRYPT, §5 says not encrypted because of the CHECK constraint.

The CHECK constraint is not the real reason, since a NULL placeholder satisfies it. The real reason is in the code:

- `psychological_state` is a **copy** of `sessions.session_state` (`reasoning/service.py`, `_build_internal_report_row`).
- `sessions.session_state` is KEEP-PLAINTEXT by Day 3 decision, because diagnosis control flow, CHECK constraints and `reports/repository.py` filter on it.
- `founder_reports.session_state_at_generation` holds the same value in plaintext too.

Encrypting only the `internal_intelligence_reports` copy would leave the same fact readable two joins away. That protects nothing, and it costs a key lookup on every context build.

**Recommendation:** KEEP-PLAINTEXT, recorded as a derived copy of `session_state`. If `session_state` is ever moved to APP-ENCRYPT, all three copies move together. ENCRYPTION_BOUNDARY.md is updated to say this.

### 6.2 `has_red_flags`: KEEP-PLAINTEXT projection (S9-2)

ENCRYPTION_BOUNDARY.md §2 said `red_flags` should be decrypted in the app, but Day 3 shipped a plaintext boolean projection, and the doc was never updated.

The boolean reveals "this report has at least one red flag". `business_health_band`, already accepted as KEEP-PLAINTEXT (D-14), reveals at least as much ("fragile"). The flag list itself stays encrypted inside `business_dna`.

The alternative is to decrypt the latest report's `business_dna` on every `quotes.build_context` call. That adds a decrypt per founder to a hot path to hide one bit that the band already implies.

**Recommendation:** KEEP-PLAINTEXT projection, in the same class as `business_health_band`. The backfill fills it for legacy rows (§2, step 4). ENCRYPTION_BOUNDARY.md is updated.

## 7. Attachments: export and plaintext metadata

### 7.1 Privacy export (fixed; S9-3 open)

The right-of-access and portability exports had no `file_uploads` section at all. They now include an `attachments` section listing:

- `external_id`, `conversation_id`, `message_id`
- `file_name`, `file_type`, `file_size_bytes`
- `upload_category`, `status`, `is_active`
- `checksum`, `tags`, `extra`
- the timestamps

The column list is explicit. `content` (the bytes or their envelope), `storage_path`, `storage_url` and `content_encryption` are never exported (`test_privacy_export_includes_attachment_metadata_not_bytes`).

The bytes cannot travel in a JSON export. They are the founder's own uploads, so whether an access request must also deliver them (for example as a separate signed download) is a legal call, S9-3.

### 7.2 Plaintext metadata risks (S9-4)

| Column | Risk | Proposal (follow-up, not this backfill) |
|---|---|---|
| `file_name` | Names often describe the content ("termination_letter_ravi.pdf"). It is also sent to the LLM. | APP-ENCRYPT `file_name` in the `chat` domain, and store the extension separately (the only part code needs). The backfill above already removes the extension from S3 keys. |
| `checksum` | A plain SHA-256 of the plaintext. Anyone with database access can confirm that a founder uploaded a known file, and spot identical files across founders. | Replace it with `CryptoService.blind_index` (HMAC under the index key). Duplicate detection only compares within one conversation (`attachments/service.py`, `_reject_duplicate`), so a keyed hash keeps working. Needs index keys configured in production (KEY_MANAGEMENT_DESIGN.md §10). |
| `file_type`, `file_size_bytes` | Low | KEEP-PLAINTEXT |
| `tags`, `extra` | They must not hold content. Today they hold ids and flags. | KEEP-PLAINTEXT, with a code-review rule |

## 8. JSON NULL and empty values (verified on PostgreSQL 16)

| Case | Verified behaviour | Test |
|---|---|---|
| ORM write of placeholder `None` to a JSONB column (Day 3 live path) | Stores **JSON `null`** (`jsonb_typeof = 'null'`), **not** SQL `NULL`. SQLAlchemy persists `None` as JSON null by default. The app reads both as `None`, so behaviour is unchanged. SQL `IS NULL` is false. | `test_orm_json_placeholder_is_json_null_and_backfill_writes_sql_null` |
| Backfill placeholder for the same columns | A real SQL `NULL` | same |
| `verify`, and the backfill's selection | Treat SQL `NULL` and JSON `null` alike as "no value". Neither counts as plaintext remaining. | same, `test_empty_and_null_values` |
| Today's SQL that touches these columns (`quotes/service.py`, `dashboard/repository.py`) | Gives the same result for both forms: `'null'::jsonb -> 'red_flags'` is NULL, so the COALESCE yields `[]`. | `test_projections_…` |
| `''` answer text | Is a value and **is encrypted**. The plaintext column keeps `''` and `_enc` holds the envelope, so storage does not reveal the answer was empty. | `test_empty_and_null_values` |
| `''` in an `_enc` column | Means no ciphertext. It is backfilled from the plaintext. `rows.decrypt_row` now applies the same rule. | same |
| `{}` and `[]` | Are values and are encrypted | same |

The live-path JSON null is left as it is. Changing it would create a third representation in existing rows for no functional gain. The rule to follow is: **SQL on an encrypted JSONB column must test `jsonb_typeof(col) = 'null'` as well as `IS NULL`.** It is recorded in ENCRYPTION_BOUNDARY.md.

## 9. Residual risks

- **Erasure running at the same time.** If `process-deletions` erases a founder while a batch is creating that founder's first key in a domain, the new key row can survive the erasure as an active key with no data. Pause the sweep during backfill windows and re-run it afterwards.
- **Pre-backfill backups** still contain plaintext until they age out (ENCRYPTION_BOUNDARY.md §3). Record the snapshot taken in §4, step 1, and its expiry.
- **Partitioned `messages` on RDS.** The tests use a plain table. `FOR UPDATE` and `UPDATE` through the partitioned parent are supported in PG 12+, but confirm in the staging dry run.
- **QA scripts** `scripts/e2e_journey_check.py:2695` and `scripts/qa/ayush_e2e.py:230` read `business_dna` and `select *` without decrypting. They are not production code, but they will show placeholders after the backfill. Fix them in the follow-up step.
- **The `memory_id` content hash** (ENCRYPTION_BOUNDARY.md, D-55 M2) is unaffected by the backfill.

## 10. Test evidence

On PostgreSQL 16 with pgvector, as superuser and as the RLS-bound `ally_app` role:

| Suite | Result |
|---|---|
| `tests/test_crypto_backfill_pg.py` | 17 passed |
| Existing Day 3 integration (`test_day3_encryption_pg.py`) | 27 passed |
| Day 4 lifecycle and isolation PG suites | 47 passed |
| `test_crypto_repository_pg.py` | 15 passed |
| Database-free crypto, erasure-policy and logging tests | passed |
