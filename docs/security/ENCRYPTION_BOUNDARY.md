# Encryption Boundary

Part of the Day 1 security design package. Tags are defined in [DATA_CLASSIFICATION.md](DATA_CLASSIFICATION.md). The key domains used below (`profile`, `chat`, …) are defined in [KEY_MANAGEMENT_DESIGN.md](KEY_MANAGEMENT_DESIGN.md) §3.

## 1. Classes

| Class | Meaning |
|---|---|
| **APP-ENCRYPT** | AES-256-GCM in the application via the Day 2 encryption service. The ciphertext is stored in the DB or S3. The DB never sees plaintext. |
| **KEEP-PLAINTEXT** | Stays plaintext. It is needed for joins, RLS, filtering or uniqueness, or it is not sensitive. It is still covered by infrastructure encryption. |
| **HASH** | A one-way keyed hash (HMAC-SHA256 with the `index` key). The plaintext is never stored. Used for credentials looked up by value. |
| **BLIND-INDEX** | APP-ENCRYPT for the value, plus an HMAC column for equality lookup. |
| **INFRASTRUCTURE-ENCRYPTION-ONLY** | Relies on RDS/S3 KMS at-rest encryption, which is `[UNKNOWN]` and must be verified ([DAY1_SECURITY_DECISIONS.md](DAY1_SECURITY_DECISIONS.md) §J). |
| **PRODUCT-DECISION** | The choice changes product behaviour such as search or login. It is blocked on a decision. |
| **UNKNOWN** | Usage could not be fully established from the repo. Verify before Day 3. |

`[CODE]` Today only `calendar_connections.access_token_encrypted` and `refresh_token_encrypted` are app-encrypted (Fernet, `app/calendar_sync/crypto.py`).

## 2. Field decisions

### `founders` (L1)

| Column | Class | Domain | Why / constraint `[CODE]` |
|---|---|---|---|
| `founder_id` | KEEP-PLAINTEXT | — | PK, owner key everywhere |
| `user_id` | KEEP-PLAINTEXT | — | `get_founder_id()` resolves RLS from it; every policy depends on it (migrations `bec1d5b06eac`, `d91c6e4b72aa`) |
| `cognito_sub` | KEEP-PLAINTEXT | — | UNIQUE, looked up by value (`link_cognito_founder`) |
| `email` | **PRODUCT-DECISION (D-12)** | `profile` | Used by: UNIQUE `founders_email_key`; `lower(email)` in `link_cognito_founder`; `get_by_email`; admin `ilike` search (`admin/users_db_repository.py:159`); admin role and team plan resolution (`panel_dependencies.py`, `plans/team.py`); written in plaintext by SECURITY DEFINER `create_founder_on_signup`. **Option A** (recommended for Day 3): KEEP-PLAINTEXT, and remove email from role/plan resolution (D-60). **Option B**: BLIND-INDEX (`email_bidx = HMAC(lower(trim(email)))`). This requires rewriting `create_founder_on_signup` and `link_cognito_founder`, plus exact-match-only admin search. |
| `full_name` | APP-ENCRYPT | `profile` | Admin `ilike` search on name is dropped. Admin search becomes exact email / `founder_id` (D-13). |
| `phone`, `business_name` | APP-ENCRYPT | `profile` | Drop them from admin `ilike` search (D-13) |
| `linkedin_url`, `website`, `social_profiles` | APP-ENCRYPT | `profile` | Read in Python only |
| `avatar_url`, `avatar_storage_path` | KEEP-PLAINTEXT | — | Object keys only. The object itself is INFRASTRUCTURE-ENCRYPTION-ONLY plus authenticated serving (D-35). |
| `stage_id`, `industry`, `industry_mapped_id` | KEEP-PLAINTEXT | — | SQL joins and filters (`quotes/service.py:168`, `dashboard/repository.py:110`, `ally/rag/sql_repository.py:101`) |
| `team_size`, `current_revenue`, `business_model`, `customer_segment`, `current_challenges` | APP-ENCRYPT | `profile` | Read into Python (`diagnosis/founder_brief.py`, scope gates). `quotes/service.py:168` selects `current_challenges`, which is fine because it is decrypted in the app. **UNKNOWN**: confirm no SQL predicate on them (grep found none). |
| `building_summary`, `product_description`, `problem_statement`, `founder_motivation`, `goal_90_day`, `vision_1_year`, `customer_segment_other`, `current_challenges_other`, `adaptive_reflection` | APP-ENCRYPT | `profile` | Free text. `complete_onboarding` (DB function) writes some of these; the code says it is unused (`repositories/founder.py:90`). **UNKNOWN**: confirm, then drop the function. |
| `emotional_state`, `founder_reality_signals`, `business_reality_signals`, `invisible_gaps`, `decision_making_style`, `working_relationship`, `support_preferences`, `experience_level` | APP-ENCRYPT | `profile` | S4 / S3 |
| `first_impression` | APP-ENCRYPT | `profile` | LLM output about the founder |
| `admin_notes` | APP-ENCRYPT | `support` | Never exported to the founder (D-37) |
| `plan_type`, `status`, credits columns, `notification_preferences` | KEEP-PLAINTEXT | — | Entitlement and operations |
| `deletion_*`, `processing_restricted_at`, `data_retention_expires_at`, `consent_version`, `last_active_at`, timestamps | KEEP-PLAINTEXT | — | Lifecycle predicates |

### Context and onboarding answers

| Table.column | Class | Domain | Note |
|---|---|---|---|
| `founder_context.economic_background`, `education_level`, `geographic_type`, `language_comfort`, `network_access`, `context_notes` | APP-ENCRYPT | `profile` | S4 |
| `founder_dna_answers.answer_text` | APP-ENCRYPT | `diagnosis` | UQ is on (`founder_id`, `question_id`), not on the text, so this is safe |
| `current_problem_answers.answer_text` | APP-ENCRYPT | `diagnosis` | same |
| `founder_visual_choices.*` | KEEP-PLAINTEXT | — | Reference ids. **UNKNOWN**: confirm there is no free text. |

### Diagnosis and reports (L4)

| Table.column | Class | Domain | Note |
|---|---|---|---|
| `answers.answer_text` | APP-ENCRYPT | `diagnosis` | UQ `uq_answers_session_question` is on ids |
| `answers.score`, `score_label`, `is_distress_flagged`, `question_id`, `session_id` | KEEP-PLAINTEXT | — | Scoring pipeline reads and aggregates |
| `sessions.session_distress_score`, `distress_mode_triggered`, `session_state`, `routing_state`, `category_risk_scores`, `training_notes` | APP-ENCRYPT | `diagnosis` | **UNKNOWN**: confirm no SQL predicate on `distress_mode_triggered` and `routing_state` (admin metrics / reconcile sweep). If one exists, keep a plaintext boolean only. |
| `sessions.status`, `current_question_id`, `completed_at`, `overall_confidence_score`, `founder_stage_id`, `founder_industry_id` | KEEP-PLAINTEXT | — | Used by `get_active_session_for_founder` and the reconcile job |
| `detected_root_causes.*` | KEEP-PLAINTEXT | — | Ids and scores against reference `root_causes`. Sensitivity comes from the founder link, which is protected by access control. |
| `stage_assessments.assessment_basis` | APP-ENCRYPT | `diagnosis` | Other columns stay plaintext |
| `founder_reports.summary`, `insights`, `founder_dna`, `business_dna`, `narrative_snapshot`, `session_state_at_generation`, action columns, `title` | APP-ENCRYPT (JSONB is stored as encrypted JSON text) | `report` | Encrypted as a **single envelope per column** |
| `founder_reports.business_dna->>'band'` | KEEP-PLAINTEXT via a new projection column `business_health_band` (D-14) | — | `[CODE]` `dashboard/repository.py:94` filters in SQL |
| `founder_reports.business_dna->'red_flags'` | The list: APP-ENCRYPT inside `business_dna`. The yes/no: KEEP-PLAINTEXT via projection column `has_red_flags` (D-14; Step 9 decision S9-2) | `report` | `[CODE]` `quotes/service.py` tests `has_red_flags` in SQL. The boolean reveals no more than `business_health_band` already does. [STEP9_BACKFILL_PLAN.md](STEP9_BACKFILL_PLAN.md) §6.2 |
| `founder_reports.is_active`, `report_version` (new), `pdf_storage_key`, `pdf_requested_at`, ids | KEEP-PLAINTEXT | — | |
| `internal_intelligence_reports.distress_signals`, `internal_notes` | APP-ENCRYPT | `report` | S4 |
| `internal_intelligence_reports.psychological_state` | KEEP-PLAINTEXT (Step 9 decision S9-1) | — | S4, but a copy of `sessions.session_state`, which is KEEP-PLAINTEXT. Encrypting only the copy protects nothing. If `session_state` moves to APP-ENCRYPT, this and `founder_reports.session_state_at_generation` move with it. [STEP9_BACKFILL_PLAN.md](STEP9_BACKFILL_PLAN.md) §6.1 |
| `internal_intelligence_reports` blind-spot and pattern ids | KEEP-PLAINTEXT | — | Reference ids |
| S3 `reports/{report_id}/clarity-report.pdf` | APP-ENCRYPT (body) + bucket SSE-KMS | `report` | `[CODE]` `pdf_delivery.py` stores raw bytes |
| `report_shares.share_token` | **HASH** (`share_token_hash`) | `index` | Looked up by exact value, which a hash supports. The raw token is shown once at creation. `share_url` is no longer stored; it is rebuilt from config at creation time only (D-31). |
| `founder_feedback.outcome_text`, `outcome_metrics` | APP-ENCRYPT | `support` | |

### Raw chat (L2)

| Table.column | Class | Domain | Note |
|---|---|---|---|
| `messages.content` | APP-ENCRYPT | `chat` | `[CODE]` DB trigger `increment_message_count` does not read content |
| `messages.metadata` | KEEP-PLAINTEXT, but it must not hold content | — | It holds provider, model, tokens, `request_id` and `memory_opt_out`. Assert no free text. |
| `messages.ai_reasoning` | APP-ENCRYPT (unused today) | `chat` | |
| `conversations.title` | APP-ENCRYPT | `chat` | Titles are derived from the message (RC-7) |
| `conversations.external_id`, `status`, `message_count`, `last_message_at`, `token_stats` | KEEP-PLAINTEXT | — | API ids and lifecycle |
| `file_uploads.content` (BYTEA) | APP-ENCRYPT | `chat` | |
| S3 `attachments/{fid}/{attachment_id}.{ext}` | APP-ENCRYPT (body) + bucket SSE-KMS | `chat` | |
| `file_uploads.file_name` | APP-ENCRYPT | `chat` | File names leak content |
| `file_uploads.checksum` | **PRODUCT-DECISION** | — | sha256 of plaintext, which leaks equality across founders. Proposal: change to `HMAC(index_key, founder_id‖bytes)` or drop it. **UNKNOWN**: confirm it is used for de-duplication only. |
| `file_uploads.file_type`, `storage_path`, `status`, `external_id` | KEEP-PLAINTEXT | — | |
| `suggestions.*`, `suggestion_feedback.note` | KEEP-PLAINTEXT / APP-ENCRYPT (`note`) | `support` | Suggestions are templated text |

### Memory (L3)

| Table.column | Class | Domain | Note |
|---|---|---|---|
| `founder_memory.content` | APP-ENCRYPT | `memory` | |
| `founder_memory.memory_id` | Becomes a random id (D-55 M2) | — | Today it is sha256(content), which leaks equality |
| rejected-proposal fingerprint | BLIND-INDEX (HMAC only) | `index` | [MEMORY_CONTRACT.md](MEMORY_CONTRACT.md) §4 |
| `founder_memory.tags`, `key`, `memory_kind`, `status`, `confidence`, `expires_at`, source ids | KEEP-PLAINTEXT | — | Filtering. `tags` must not hold content. |
| `founder_memory_events.*` | KEEP-PLAINTEXT | — | Must never hold content |

### Workspace (W)

| Table.column | Class | Domain |
|---|---|---|
| `planning_plans/goals/tasks/reminders` title, description and note columns | APP-ENCRYPT. **UNKNOWN**: task titles are used in reminder emails (`task_reminders.py`); decryption happens in the job, which is fine. | `workspace` |
| `founder_goals`, `achievements` free text | APP-ENCRYPT | `workspace` |
| `vision_territories.statement`, `vision_summary` text | APP-ENCRYPT | `workspace` |
| `framework_usage.note` | APP-ENCRYPT | `workspace` |
| `founder_dimension_profile.display_value` | APP-ENCRYPT | `workspace` |
| `vision_territories.image_*`, S3 `attachments/vision/...` | KEEP-PLAINTEXT (keys) / INFRASTRUCTURE-ENCRYPTION-ONLY (objects) | — |

### Integrations, support and operational

| Table.column | Class | Domain | Note |
|---|---|---|---|
| `calendar_connections.access_token_encrypted`, `refresh_token_encrypted` | APP-ENCRYPT (migrate from Fernet, [KEY_MANAGEMENT_DESIGN.md](KEY_MANAGEMENT_DESIGN.md) §8) | `integration` | |
| `calendar_connections.account_email` | APP-ENCRYPT | `integration` | |
| `calendar_connections.last_error` | KEEP-PLAINTEXT, **truncated and redacted** to the exception class + Google error code | — | Today it stores `str(exc)` |
| `support_bot_misses.question` | APP-ENCRYPT | `support` | |
| `notifications.body` | APP-ENCRYPT. **UNKNOWN**: confirm no SQL search; the `send_notification` DB function writes `body` in plaintext and must be updated or retired. | `support` |
| `discovery_calls.notes_pre_call`, `notes_post_call`; `admin_notes.note_content` | APP-ENCRYPT | `support` |
| `privacy_requests.request_details`, `processing_notes` | APP-ENCRYPT | `support` | Can hold the new email address |
| `consents`, `consent_history`, `founder_consents`, `cookie_preferences` (`ip_address`, `browser`) | INFRASTRUCTURE-ENCRYPTION-ONLY (+ scrub on erasure) | — | `ip_address` is NOT NULL (the scrub sentinel is `[CODE]`) |
| `audit_logs.action_details`, `admin_audit_log.old_value/new_value` | INFRASTRUCTURE-ENCRYPTION-ONLY; must not store email or content (D-36) | — | |
| `webhook_logs.payload` | INFRASTRUCTURE-ENCRYPTION-ONLY; store a minimised payload (D-34) | — | |
| `payments`, `subscriptions`, `credit_transactions`, `coupon_redemptions` | INFRASTRUCTURE-ENCRYPTION-ONLY | — | Ledger; `[PRODUCT/LEGAL DECISION]` on retention |
| `llm_call_log.*` | KEEP-PLAINTEXT; `error` is redacted (D-62) | — | |
| `rag_retrieval_log.query_text` | **PRODUCT-DECISION**: stop writing it, or APP-ENCRYPT. **UNKNOWN**: no live writer was found. | `chat` |
| `analytics_events.properties` | KEEP-PLAINTEXT; must not hold content | — | |
| `waitlist_registrations.*` | INFRASTRUCTURE-ENCRYPTION-ONLY | — | Pre-account. Email UNIQUE and looked up by value. |
| `revoked_tokens.jti` | KEEP-PLAINTEXT | — | A random id |
| `webhook_logs.gateway_event_id`, `notifications.dedup_key`, `conversations.external_id` | KEEP-PLAINTEXT | — | Non-secret ids |

## 3. What app-level encryption does not cover

1. **Already-plaintext copies.** Backups taken before the cut-over; the old Supabase database (`[UNKNOWN]`, §J); CloudWatch logs; Sentry events; LLM provider retention.
2. **DB functions.** Any DB function that writes or reads an APP-ENCRYPT column in SQL must be rewritten or retired before that column is encrypted: `create_founder_on_signup`, `complete_onboarding`, `send_notification`, `start_conversation`. Day 3 must check each one.
3. **Searching.** Encrypted columns cannot be searched with `ilike`. Admin search is reduced to exact email (or its blind index) and `founder_id` (D-13).

## 4. Column layout rule for Day 3 `[DECISION D-15]`

- **New column, not in-place.** Each APP-ENCRYPT column gets a sibling `<column>_enc` (Text, the envelope string from [KEY_MANAGEMENT_DESIGN.md](KEY_MANAGEMENT_DESIGN.md) §5). The plaintext column is dropped in a later migration once backfill shows 0 plaintext rows.
- **Reads during the transition.** Prefer `_enc`, fall back to plaintext, and emit a counter metric for every fallback (never the value).
- **JSONB columns** are encrypted whole, as a serialised JSON string. Any key needed in SQL gets a dedicated plaintext projection column (D-14).

## 5. Day 3 implementation notes

Built by migration `d8a3f1c05b42` (additive only).

| Module | What it does |
|---|---|
| `app/core/crypto/fields.py` | The dual-read rules |
| `app/core/crypto/orm.py` | `EncryptedAttribute`, the ORM descriptor |
| `app/core/crypto/catalog.py` | Every field's (domain, table, column) AAD binding |
| `app/core/crypto/rows.py` | Whole-row readers |

### Encrypted now `[CODE]`

Each field is an `<column>_enc` sibling, with dual-read.

| Field | Domain | Plaintext placeholder written once encrypted |
|---|---|---|
| `messages.content` | chat | `''` (NOT NULL) |
| `conversations.title` | chat | NULL |
| `founder_memory.content` | memory | `''` |
| `answers.answer_text`, `founder_dna_answers.answer_text`, `current_problem_answers.answer_text` | diagnosis | `''` |
| `sessions.category_risk_scores` | diagnosis | `{}` |
| `founder_reports.summary`, `insights`, `founder_dna`, `business_dna`, `narrative_snapshot` | report | NULL (see the JSONB note below) |
| `internal_intelligence_reports.internal_notes`, `distress_signals` | report | NULL (see the JSONB note below) |
| `file_uploads` bytes and S3 objects | chat (binary envelope) | marker `file_uploads.content_encryption = 'ally1.chat'` |

**JSONB placeholders (verified in Step 9).** A live ORM write of the NULL placeholder to a JSONB column stores JSON `null` (`jsonb_typeof = 'null'`), not SQL `NULL`; SQLAlchemy persists `None` as JSON null by default. The Step 9 backfill writes SQL `NULL`. Both read as `None` in the app. SQL on these columns must treat `jsonb_typeof(col) = 'null'` the same as `IS NULL` ([STEP9_BACKFILL_PLAN.md](STEP9_BACKFILL_PLAN.md) §8).

### Dual-read rule

- A row with ciphertext is always decrypted. Any failure raises: wrong founder or column, missing or destroyed key, bad version, corrupt envelope, failed tag, or provider unavailable.
- A row **without** ciphertext reads its legacy plaintext. This is the only fallback, and it applies to every field above until a verified backfill. The backfill is Step 9 ([STEP9_BACKFILL_PLAN.md](STEP9_BACKFILL_PLAN.md)).

### SQL that changed because of encryption

| Location | Change |
|---|---|
| `dashboard/repository.py:recent_reports` | Uses `coalesce(business_health_band, business_dna->>'band')` |
| `quotes/service.py:build_context` | Uses `has_red_flags is true OR (has_red_flags is null AND <legacy jsonb test>)` |
| `reports/payload.py:_strength_evidence` | `btrim(answer_text) <> ''` moved to Python, after decryption |
| `payload.py` session and symptom selects | Select the `_enc` columns and decrypt |
| `diagnosis/founder_brief.py` | Same as above |
| ORM projections in `DiagnosisRepository.recent_qa` / `full_qa_history`, `FounderDnaRepository.answered_history` / `recent_qa_for_dimension`, `CurrentProblemRepository.answered_history`, `founder_dna_extras.resolve_phase2_dimensions` | Select `_plain` + `_enc` and decrypt |
| `select *` readers: privacy export, admin user detail, eval harness | Use `rows.decrypt_rows` |
| Admin conversation viewer, admin timeline, dashboard conversation list | Select `title_enc` / `content_enc` and decrypt |

### Deliberately NOT encrypted on Day 3 `[DECISION]`

| Field | Reason |
|---|---|
| `sessions.session_state`, `routing_state`, `distress_mode_triggered`, `session_distress_score`, `overall_confidence_score` | DB CHECK constraints, an ORM filter, and diagnosis control flow depend on the values. They are enum or score values, not free text. |
| `internal_intelligence_reports.psychological_state` | A copy of the plaintext `sessions.session_state` (Step 9 S9-1). A NULL placeholder would satisfy the CHECK, so the CHECK is not the reason. |
| `founder_reports.title` | Built from reference data: the lead root-cause label plus a date |
| `session_state_at_generation` | Enum used to select the distress variant |
| `confirm_actions`, `solve_actions`, `top_root_cause_ids`, `recommended_intervention_ids` | Reference-derived; deferred |
| `founders.*` profile and onboarding fields | Not done on Day 3 |
| `founders.email` | Blocked on P-4 |
| `file_uploads.file_name` | Deferred: the object key needs the extension. Step 9 proposes encrypting it and storing the extension separately (S9-4). |
| `file_uploads.checksum` | Deferred: plaintext sha256. Step 9 proposes an HMAC blind index (S9-4). |
| `sessions.training_notes` | Has no writer |

### Behaviour that differs from Day 1

- **D-15 layout.** `_enc` siblings are implemented as designed. The plaintext columns hold a placeholder, not a copy.
- **RLS for background tasks.** Decryption needs a founder or admin RLS context, the same as the row read itself. `reports/routes.py:_fill_dna_summaries` set none. **This was pre-existing:** on RDS it read no rows. **Fixed on Day 4:** it now runs under the founder's own RLS context.
- **Public media.** `/uploads` now mounts only `avatars/` and `vision/`. Authenticated or signed media serving (D-35) needs a frontend change. It is still open after Day 4 ([RETENTION_AND_ERASURE_POLICY.md](RETENTION_AND_ERASURE_POLICY.md) §6.4).
