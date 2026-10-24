# Production encryption backfill and rollback plan

Status: **PLAN ONLY — not approved, nothing run.** Written for AWS-team review
after their Step 9 inventory (all inventoried data is legacy plaintext; zero
encrypted or mixed records; three KMS keys access-verified).

Scope: the 13 text/JSON fields in `app/core/crypto/catalog.py`, across 9 tables,
plus file attachments, which move separately (§7).

---

## 1. The one rule everything here follows

From `app/core/crypto/fields.py`:

> If `<column>_enc` holds a value it is decrypted, and **ANY failure raises**.
> The plaintext column is **NEVER** consulted when an encrypted value exists.

Two consequences, and they shape every decision below.

**Good:** a row we have not touched is untouched. Backfill is safe to stop at
any point, because the app reads plaintext for anything with no ciphertext.

**Dangerous:** bad ciphertext does **not** degrade gracefully. It raises. A
half-written or wrongly-scoped envelope does not silently fall back to
plaintext — it breaks that founder's reads outright. So every row must be
proved readable *before* its transaction commits (§4). This is the difference
between a backfill that can be rolled back and an incident.

---

## 2. THE TRAP: do not clear plaintext during backfill

The normal write path replaces plaintext with a placeholder (NULL / `""` /
empty JSON) once a key provider is configured. If the backfill did the same,
rollback would become impossible to target.

After KMS is enabled there will be **two kinds of encrypted row**:

| Row | `<column>` | `<column>_enc` | Rollback by NULLing `_enc`? |
|---|---|---|---|
| Backfilled from legacy | real plaintext | ciphertext | **Safe** — falls back to plaintext |
| Written natively after KMS on | placeholder | ciphertext | **DESTROYS THE DATA** |

So:

* The backfill **writes `_enc` only**. It must never touch the plaintext column.
* Rollback is therefore **targetable**: `_enc IS NOT NULL AND <column> IS NOT NULL`
  identifies exactly the rows the backfill created, and only those.
* Plaintext cleanup (§6) is what removes this safety, which is why it is a
  separate, much later, one-way step.

Any backfill that "tidies up" plaintext as it goes has to be rejected at review.

---

## 3. Order and batching

**Enable KMS first.** Nothing can encrypt without it. From that moment new
writes are encrypted and the backfill handles only old rows — they cannot
collide, because the backfill's selector is `_enc IS NULL`.

**Batch by founder, not by row count.** Keys are founder-scoped
(`seal_text(db, field, founder_id, …)`), so a founder-sized batch means one key
fetch per founder instead of one per row, and gives a natural unit for
validation, rollback and reporting. Suggested: **one founder per transaction,
50 founders per run**, raised only after the first tables are clean.

**Table order — cheapest to verify first:**

| Phase | Table / field | Why this position |
|---|---|---|
| 1 | `conversations.title` | Small, user-visible, instantly checkable in the app |
| 2 | `messages.content` | Largest volume; prove throughput here |
| 3 | `founder_memory.content` | Self-contained |
| 4 | `answers`, `founder_dna_answers`, `current_problem_answers` (`answer_text`) | Diagnosis evidence; must be right before reports |
| 5 | `sessions.category_risk_scores` | First JSON field |
| 6 | `founder_reports` (5 fields) | 4 JSON fields in one table; most to go wrong |
| 7 | `internal_intelligence_reports` (2 fields) | Smallest blast radius, least traffic |

Stop between phases. A phase is "clean" only after §5's checks pass **and** the
app has run a day on it.

---

## 4. Per-row validation, before commit

For each row, in the same transaction:

1. Read the legacy plaintext.
2. Seal it with the catalog field and that row's `founder_id`.
3. **Decrypt what was just sealed, and compare byte-for-byte with step 1.**
4. Mismatch, or any raise → **roll back that founder** and record them. Do not
   continue past a founder that failed.

Step 3 is the whole point. It catches a wrong founder id, a wrong AAD, a JSON
round-trip that changed key order, and a truncated write — before anything is
committed. Without it we would be trusting a write path on data we cannot
re-create.

**Row locking:** select with `FOR UPDATE` and re-check `_enc IS NULL` inside the
transaction. A founder can be writing while we backfill, and the live write must
win.

**JSON fields** (`category_risk_scores`, `insights`, `founder_dna`,
`business_dna`, `narrative_snapshot`, `distress_signals`): compare the parsed
object, not the serialised string. Key order and whitespace are not data.

---

## 5. What "clean" means for a phase

Run per table, by founder:

* `count(*) WHERE <col> IS NOT NULL AND <col>_enc IS NULL` → **0** (nothing left)
* `count(*) WHERE <col>_enc IS NOT NULL AND <col> IS NULL` → **0** before cleanup
  (would mean something cleared plaintext — see §2)
* A **sampled decrypt** of 1% or 100 rows, whichever is larger, through the real
  application read path (`open_text` / `open_json`), not raw SQL
* Spot-check in the app: open a conversation, a report, a diagnosis
* `llm_call_log` and error rates flat — a decrypt failure raises, so a spike in
  5xx is the first symptom

---

## 6. Rollback

**During and after backfill, before plaintext cleanup:**

```sql
UPDATE <table> SET <col>_enc = NULL
WHERE founder_id = :founder_id
  AND <col>_enc IS NOT NULL
  AND <col> IS NOT NULL;   -- never drop the `AND <col> IS NOT NULL`
```

Reads fall straight back to plaintext. **No deploy, no code change, no restart.**
That last predicate is what keeps natively-encrypted rows out of it (§2).

**To stop mid-run:** stop the job. Finished founders stay encrypted and readable;
unfinished ones stay plaintext and readable. Both states work.

**Full stop:** turn the key provider off. Every row with no ciphertext reads
plaintext as before. Rows already backfilled would then raise on read — so a
full-stop must be paired with the rollback above, in that order.

**After plaintext cleanup:** there is no rollback. Restore from snapshot only.
This is the reason §6 and §7 are separated by weeks, not hours.

---

## 7. Attachments, and plaintext cleanup — both later

**Attachments** (`file_uploads.content`) are a binary envelope with a marker in
`content_encryption`, not a text column. Different mechanics, different failure
modes, its own plan. Explicitly **out of scope** for this backfill.

**Plaintext cleanup** is a separate GO/NO-GO, and these gate it:

1. All phases clean (§5) and soaked — suggest **two weeks**.
2. A **restorable** RDS snapshot, with a restore actually rehearsed. Untested
   snapshots are not backups.
3. **An audit of every raw-SQL reader of these columns.** The catalog's own
   docstring warns the AAD must match at every read — ORM, raw SQL, privacy
   export. Anything still selecting the plaintext column keeps working today
   and breaks silently the day it is emptied. This audit is mine to do and is
   not finished.
4. One table at a time, never the catalog at once.

---

## 8. Where this gets rehearsed — decided 24 Oct 2026

There was no staging environment; the AWS team found this while verifying
Step 9. Two are being provisioned, and the distinction matters to this plan:

* **Rehearsal (temporary, real data).** This plan is rehearsed end to end here
  first — backfill, validation, *and* a rollback — on a restored production
  snapshot. Seeded data would not do: the value of a rehearsal is the odd
  legacy rows, and seeded data has none. Because it holds real founder data it
  is **governed as production** and **destroyed when the rehearsal ends**.
* **Staging (permanent, seeded only).** Never a production snapshot. For
  ordinary development.

Full reasoning in `KEY_MANAGEMENT_DESIGN.md` § Environment separation.

**Nothing in §3-§7 runs against production until the same sequence has been
run on the rehearsal environment and a rollback proved there.** That is the
gate, and it is new: before this, the plan had nowhere safe to be wrong.

---

## 9. Open questions for the AWS team

1. **Table sizes** per phase — row counts and bytes, so we can estimate the run
   and the KMS call volume per founder.
2. **Maintenance window, or live?** Live is fine on paper (the backfill writes
   `_enc` only, live writes win on `FOR UPDATE`) but we should agree it rather
   than assume it.
3. **KMS throttling** — the per-founder batch bounds calls, but we need the
   account limit to pick the founders-per-run number.
4. **Where does the job run?** It needs KMS access, database access, and to
   survive hours. The EC2 operational runner is the obvious candidate.
5. **`sessions.category_risk_scores`** — is this NOT NULL in production? That
   decides what placeholder the eventual cleanup can use.
