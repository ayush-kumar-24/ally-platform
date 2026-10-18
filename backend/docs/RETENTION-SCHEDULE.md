# Retention schedule

What we keep, for how long, and what happens to it when a founder asks to be
erased. Written for the DPDP legal review, which asked for "a practical
retention schedule by data type" in place of the Privacy Policy's mixture of
"while active", a 30-day figure and a seven-year example.

**This document is generated from the code, not from intent.** Every table
below is named in `app/privacy/deletion_executor.py`, which is what actually
runs. If the two ever disagree, the code is right and this file is stale — see
*Keeping this honest* at the end.

Last checked against the code: 18 October 2026 (the Day 4 erasure rewrite of
12 October and the AWS Marketplace table of 16 October are reflected below).

---

## The lifecycle

1. **While the account is open** — data is kept for as long as the account is
   active, because that is what the service is. Some data types have their own
   shorter periods while the account is open; see *Retention while the account
   is open* below.
2. **The founder asks to be erased** (Privacy Centre → Delete account, or a
   Supabase `user.deleted` webhook). Nothing is destroyed yet. Erasure is
   scheduled **30 days** out (`DELETION_GRACE_DAYS` in
   `app/privacy/service.py`), and the founder can cancel during that window
   from the same screen. Processing is restricted immediately.
3. **After 30 days** the sweep runs, one founder at a time, in this order:
   1. **Outside systems first**, before any database change: calendar events
      Ally created are deleted, the Google Calendar grant is revoked, and the
      Supabase Auth identity is deleted. A failure here leaves the founder
      untouched and the next sweep retries.
   2. **One database transaction**: stored files are queued for deletion, the
      table-by-table policy below is applied, the identity-provider subject is
      tombstoned (a SHA-256 hash in `erased_identities`, so old tokens are
      refused), and the founder's encryption keys are destroyed
      (crypto-shredding). A completeness check runs before commit.
   3. **Stored files are deleted** (S3 and local uploads).
   4. **Only then is the erasure stamped** complete. If any stored file is still
      queued, the founder stays unstamped and the next sweep re-runs and
      re-drains.
4. **Accountability and financial records survive**, deliberately, and are
   described in their own section.

The 30-day window is a recovery window, not a delay in answering the request:
export, correction, withdrawal and restriction all take effect immediately.

---

## Category 1 — Deleted outright

Product-usage and content data with no external retention claim on it. The row
is removed; nothing is kept.

| What it is | Tables |
|---|---|
| Diagnostic answers and sessions | `answers`, `founder_dna_answers`, `current_problem_answers`, `sessions`, `stage_assessments`, `detected_root_causes`, plus `session_context_facts` for the founder's sessions |
| What Ally worked out about the founder | `founder_context`, `founder_dimension_profile`, `founder_memory`, `founder_memory_events`, `founder_visual_choices` |
| Reports | `founder_reports`, `internal_intelligence_reports`, `report_shares` |
| Chat and uploads | `conversations`, `messages`, `file_uploads`, `suggestions`, `suggestion_feedback` |
| Planning and workspace | `planning_plans`, `planning_goals`, `planning_tasks`, `planning_reminders`, `daily_actions`, `founder_goals`, `framework_usage`, `achievements`, `vision_territories`, `vision_summary` |
| Calls and case notes | `discovery_calls`, `admin_notes` |
| Feedback, notifications and support | `founder_feedback`, `notifications`, `broadcast_reads`, `support_bot_misses` |
| Settings and connections | `founder_settings`, `feature_flag_overrides`, `calendar_connections`, `cookie_preferences` |
| Daily quote picks | `founder_daily_quotes` |
| Usage metering and telemetry | `daily_token_usage`, `plan_call_usage`, `unbilled_usage`, `user_token_usage`, `llm_call_log`, `analytics_events` |
| Search and retrieval text | `rag_retrieval_log` — holds the founder's own query text |
| Waitlist sign-up | `waitlist_registrations`, matched by the founder's original email or identity |

47 tables in `_HARD_DELETE_TABLES`, plus `session_context_facts` and
`waitlist_registrations`, which are matched another way. The list in the code is
explicit rather than "every table with a `founder_id`", and
`tests/test_erasure_policy.py` fails if a founder-scoped table is in no list, so
a new table cannot silently escape erasure.

**Stored files** are deleted too: chat attachments, the avatar, vision images
and report PDFs named by the founder's rows, every object under the founder's
S3 prefixes (`attachments/<id>/`, `attachments/avatars/<id>/`,
`attachments/vision/<id>/`, `reports/<report_id>/`), and local-disk fallbacks.

## Category 2 — The account row, anonymised

`founders` is the one row that is scrubbed rather than deleted. Every other
table above keeps a live foreign key pointing at it during the sweep, so
removing it would orphan them.

Overwritten: `full_name` → "Deleted Founder", `email` →
`deleted-founder-<id>@erased.ally.local`, `user_id` → a new random UUID.
**Every other column is nulled** (or reset to its default where it cannot be
null), except: `founder_id`, `plan_type`, `stage_id`, `industry`, `status`,
timestamp columns ending `_at`, and the `deletion_*` columns. A new column is
therefore anonymised by default; a NOT NULL column with no default that nobody
has classified stops the erasure rather than keeping data by accident.

## Category 3 — The row stays, the identifying parts do not

| Table | What is removed | Why the row stays |
|---|---|---|
| `audit_logs`, `consents`, `consent_history` | `ip_address` set to `0.0.0.0`, `browser` nulled; on `audit_logs` the email is also removed from `action_details` | Evidence that consent was given and that an erasure was carried out |
| `founder_consents` | `ip_address` | Accountability: what was consented to, and when |
| `privacy_requests` | `request_details`, `processing_notes` | Accountability: what was requested, and when |
| `subscriptions` | `cancellation_reason` | Financial record |
| `credit_transactions` | `reason` set to `[erased]` | Financial record |
| `webhook_logs` | `payload` emptied, `error_message` nulled | Payment reconciliation needs the event id, type and status, not the body |
| `admin_audit_log` | The founder's email replaced with `[erased]` in `old_value` / `new_value` | Record of what admins did |

## Category 4 — Retained as is

| Tables | Why | Period |
|---|---|---|
| `payments`, `coupon_redemptions` | Financial records under Indian tax and accounting law | **Seven years**, subject to the legal note below |
| `aws_marketplace_customers` | AWS Marketplace billing identity (AWS account id + licence ARN), needed to reconcile what AWS bills. Holds no name, email or content | Retained |
| `data_deletion_requests` | Proof that the erasure ran; marked `completed` | Retained |
| `founder_data_keys` | Kept as tombstones only; the key material is destroyed | Retained |
| `pending_object_deletions` | The queue the sweep drains | Until drained |

None of these carry a name, email or contact column of their own. They are
ledger rows keyed by `founder_id`, so anonymising `founders` anonymises them by
inheritance.

One `audit_logs` row, `account_erased`, is added when the erasure is stamped.
It holds counts only (tables, rows, keys, files), no personal data.

> **This one is a legal call, not an engineering one.** The code assumes
> retention of the financial tables is correct; it does not verify that
> assumption, and the seven-year figure comes from the Privacy Policy rather
> than from a determination anyone has recorded. Get compliance sign-off on the
> period and the basis before quoting it to a regulator.

---

## Retention while the account is open

Purge jobs in `app/lifecycle/retention.py` remove some data on a timer, without
an erasure request. **Every period except memory is a product/legal decision
and has no default:** while the setting is unset, the job does nothing and
reports why.

| Data | Setting | Status in code | Proposed period |
|---|---|---|---|
| Raw chat (conversation, messages, attachments), from the last message | `RAW_CHAT_RETENTION_DAYS` | Unset by default | 90 days |
| Telemetry: `llm_call_log`, `rag_retrieval_log`, `analytics_events` | `TELEMETRY_RETENTION_DAYS` | Unset by default | 90 days |
| Usage counters: `daily_token_usage`, `plan_call_usage`, `user_token_usage` | `USAGE_COUNTER_RETENTION_DAYS` | Unset by default | 395 days (13 months, billing) |
| Webhook logs | `WEBHOOK_LOG_RETENTION_DAYS` | Unset by default | 90 days |
| Expired memories, and archived memories | `MEMORY_ARCHIVED_RETENTION_DAYS` | **30 days** after archiving | — |

The jobs are `POST /api/v1/internal/jobs/purge-raw-chat`, `purge-telemetry`,
`purge-webhook-logs` and `purge-memory`. Nothing in this repository schedules
them (`.github/workflows/internal-job-sweeps.yml` does not call them), so
until the AWS team adds a schedule and the periods are set, none of these
periods is in force.

## Data with its own period

| What | Where | How long |
|---|---|---|
| Daily quote picks | `founder_daily_quotes` | 60 days, pruned by the daily quote job (`app/quotes/repository.py`); also deleted on erasure |
| Beta registrations on the public site | landing-page database | Up to 24 months from registration, then deleted — see the landing site's own policy |
| Aggregated, de-identified insights | — | Indefinite. Once data has been aggregated across founders and stripped of anything identifying, it is no longer personal data and falls outside the DPDP Act. |

---

## What makes this real rather than a promise

- **The sweep has a consumer.** `POST /api/v1/internal/jobs/process-deletions`
  runs it; see `DELETION-SCHEDULE.md` for how it is scheduled and what happens
  when it does not run.
- **It refuses to lie about completion.** Any error aborts that founder's run.
  Before commit, a completeness check confirms every deleted table is empty for
  the founder, the `founders` row holds no identifying value, no live key
  remains, and webhook payloads and audit IPs are scrubbed. The erasure is
  stamped only after stored files are deleted too; otherwise
  `deletion_executed_at` stays null and the next sweep picks the founder up
  again.
- **It is idempotent.** Re-running costs nothing.

## Keeping this honest

This file is a transcription. It goes stale the moment a table is added to
`deletion_executor.py` without being added here. When you change any of the
policy lists in that module (`_HARD_DELETE_TABLES`, `_SCRUB_SQL`,
`_RETAIN_AS_IS`, `_FOUNDER_KEEP`), change the matching section above in the
same commit.

To check the transcription is still accurate:

```bash
cd backend && python3 - <<'PY'
import re
src = open('app/privacy/deletion_executor.py').read()
doc = open('docs/RETENTION-SCHEDULE.md').read()
tables = set()
for name in ('_HARD_DELETE_TABLES', '_RETAIN_AS_IS'):
    m = re.search(name + r'[^=]*=\s*\((.*?)\n\)', src, re.S)
    tables |= set(re.findall(r'"([a-z_]+)"', m.group(1)))
m = re.search(r'_SCRUB_SQL[^=]*=\s*\{(.*?)\n\}', src, re.S)
tables |= set(re.findall(r'^\s*"([a-z_]+)":', m.group(1), re.M))
missing = sorted(t for t in tables if f"`{t}`" not in doc)
print("NOT DOCUMENTED:", missing or "none — schedule matches the code")
PY
```
