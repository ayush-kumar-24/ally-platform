# Key Management Design

Part of the Day 1 security design package. Tags are defined in [DATA_CLASSIFICATION.md](DATA_CLASSIFICATION.md). This is a target architecture only; nothing here is implemented.

## 1. Current state `[CODE]`

| Secret | Used for | Storage | Versioned? |
|---|---|---|---|
| `CALENDAR_TOKEN_KEY` | Fernet encryption of calendar OAuth tokens (`app/calendar_sync/crypto.py`) | env var; `lru_cache` for the process lifetime | No. Plain `Fernet`. Rotating the key breaks every connection. |
| `SECRET_KEY` | HS256 backend session JWTs (`app/core/auth/tokens.py`) and calendar OAuth `state` (`app/calendar_sync/state.py`) | env | No `kid` |
| All other secrets | `DATABASE_URL`, API keys, `RAZORPAY_*`, `SUPABASE_*`, `INTERNAL_JOBS_SECRET`, etc. | env, injected by ECS from Secrets Manager (`[CONFIG]` `backend-deploy.yml`) | none |

- The app makes **no** KMS or Secrets Manager SDK calls.
- `boto3` and `cryptography==50.0.0` are already in `requirements.txt`.

## 2. Target architecture `[DECISION D-70]`

```
AWS KMS (per environment, ap-south-1)
 ├─ alias/ally-<env>-data         symmetric CMK: wraps founder DEKs (domains profile…support)
 ├─ alias/ally-<env>-integration  symmetric CMK: wraps integration DEKs (OAuth tokens)
 └─ alias/ally-<env>-index        HMAC_256 KMS key OR a wrapped 256-bit secret: blind indexes and token hashes
        │
        ▼  GenerateDataKey / Decrypt (encryption context bound)
 founder_data_keys (Postgres)  ── one wrapped DEK per (founder_id, domain, key_version)
        │
        ▼  in-process DEK cache (plaintext DEK, TTL ≤ 5 min, max N entries, never logged)
 EncryptionService (app/core/crypto/ — Day 2)
        │  AES-256-GCM, 96-bit random nonce, AAD
        ▼
 "<column>_enc" Text columns / S3 object bodies
```

- **Envelope encryption.** KMS never sees founder data. It only wraps and unwraps 32-byte data keys.
- **Per-founder, per-domain DEKs `[DECISION D-71]`.**
  - Blast radius is limited to one founder and one domain.
  - On erasure, deleting that founder's `founder_data_keys` rows makes **any missed copy unreadable**. This covers missed tables, orphaned S3 objects, and plaintext-free DB copies. It is a safety net for the gaps listed in [RETENTION_AND_ERASURE_POLICY.md](RETENTION_AND_ERASURE_POLICY.md).
  - **Limitation:** DB backups also contain the wrapped DEKs, so crypto-shredding does **not** defeat the backup window. Backups age out (§5 of the retention policy).
- **Shared index key.** The blind-index / token-hash key is per environment, not per founder. Lookups such as share tokens and email must work before the founder is known.

## 3. Domains `[DECISION D-72]`

| Domain | Data ([ENCRYPTION_BOUNDARY.md](ENCRYPTION_BOUNDARY.md)) | CMK |
|---|---|---|
| `profile` | `founders` personal and onboarding fields, `founder_context` | data |
| `chat` | `messages`, `conversations.title`, `file_uploads`, attachment objects | data |
| `memory` | `founder_memory.content` | data |
| `diagnosis` | answers, DNA and problem answers, session state | data |
| `report` | `founder_reports`, `internal_intelligence_reports`, report PDFs | data |
| `workspace` | planning, goals, achievements, vision, framework notes | data |
| `support` | `admin_notes`, `discovery_calls` notes, `support_bot_misses`, `notifications.body`, `privacy_requests` details, `founder_feedback` | data |
| `integration` | `calendar_connections` tokens and `account_email` | integration |
| `index` | HMAC for `share_token_hash`, the email blind index (if D-12 = B), memory rejection fingerprints | index |

Raw chat gets its own domain so a future time-bucketed key (crypto-shred on retention) can replace per-row deletes without touching other domains. This is not planned for Day 2.

## 4. Key versions and rotation `[DECISION D-73]`

| Item | Rule |
|---|---|
| CMK rotation | Enable KMS automatic annual rotation on `data` and `integration`. KMS keeps old backing keys, so nothing needs re-wrapping. **[UNKNOWN]**: check the org KMS policy. |
| DEK version | `founder_data_keys.key_version` is an int, starting at 1. New writes use the highest `active` version. Older versions stay `active_decrypt_only` until no ciphertext references them. |
| Scheduled DEK rotation | Not scheduled by default. It is triggered by compromise, by a CMK change (new alias target), or by policy `[PRODUCT/LEGAL DECISION]`. |
| Re-encrypt | A background job decrypts with the old version and encrypts with the new one, per founder and domain, batched. It is idempotent: the job skips ciphertext that already has `kv = current`. |
| Index key rotation | Requires recomputing all hash/index columns. A `idx_version` is stored alongside each index value. During rotation the code looks up under both versions. |
| `SECRET_KEY` (JWT) | `[DECISION D-74]` Add a `kid` header. `JWT_SIGNING_KEYS` holds the keys as `kid:secret,…`; the first one signs and all of them verify. The calendar `state` gets its own `OAUTH_STATE_KEY`. Optional for Day 2; required before the first rotation. |
| Compromise playbook | 1. Disable the CMK alias target or revoke the IAM grant. 2. Create a new CMK. 3. Bump all DEK versions. 4. Re-encrypt. 5. Rotate the index key if exposed. Runbook: [RUNBOOKS.md](RUNBOOKS.md) R2. |

## 5. Ciphertext format `[DECISION D-75]`

A single self-describing string, safe for Text columns and S3 bodies (S3 uses the binary form).

```
ally1.<domain>.<key_version>.<b64url(nonce‖ciphertext‖tag)>
```

| Element | Value |
|---|---|
| Algorithm | AES-256-GCM (`cryptography.hazmat.primitives.ciphers.aead.AESGCM`). The `ally1` prefix pins the algorithm; any change bumps the prefix. |
| Nonce | 12 random bytes per encryption. Never reused. |
| AAD | `ally1|<env>|<domain>|<table>.<column>|<founder_id>`. A row's ciphertext cannot be moved to another founder or column without failing decryption. The row PK is excluded because serial PKs are not known before insert. |
| Binary form (S3) | `b"ALLY1" ‖ u8 domain_id ‖ u32 key_version ‖ nonce ‖ ct ‖ tag`, with S3 object metadata `x-amz-meta-ally-enc: ally1` |
| Empty and NULL | NULL stays NULL. An empty string is encrypted (it is not left as plaintext). |
| Size | Overhead is about 40% (base64) + 28 bytes. `messages.content` is ≤ 8000 characters (`chat/schemas.py`), which fits Text. |

**`founder_data_keys` (Day 2 migration)**

| Column | Type / value |
|---|---|
| `founder_id` | FK `founders`, **no cascade**: deleted explicitly by erasure |
| `domain` | text |
| `key_version` | int |
| `wrapped_dek` | bytea |
| `kms_key_arn` | text |
| `encryption_context` | jsonb |
| `status` | `active` \| `decrypt_only` \| `destroyed` |
| `created_at` | timestamp |
| `destroyed_at` | timestamp |

Primary key: (`founder_id`, `domain`, `key_version`).

## 6. Access control `[DECISION D-76]`

| Principal | KMS permissions | Notes |
|---|---|---|
| ECS task role (runtime `ally_app`) | `GenerateDataKey`, `Decrypt` on `data` and `integration`; HMAC/Decrypt on `index` | Condition: `kms:EncryptionContext:env = <env>` and `kms:EncryptionContext:domain ∈ {…}` |
| Migration task (separate secret, `backend-deploy.yml`) | **none** | Schema changes never need plaintext. Backfill and re-encrypt jobs run as the runtime role through internal jobs. |
| GitHub OIDC deploy role `ally-github-deploy` | none | |
| Human admins (console) | `DescribeKey`, `GetKeyRotationStatus` only. No `Decrypt`. | Break-glass is a separate role with MFA, and use of it is alerted via CloudTrail `[DECISION]`. |
| Admin panel users | none (the app decrypts on their behalf, behind audit) | [DAY1_SECURITY_DECISIONS.md](DAY1_SECURITY_DECISIONS.md) §I |

- **Logging.** CloudTrail data events for KMS `Decrypt` are on for `data` and `integration`. **[UNKNOWN]**: whether CloudTrail is configured.
- **Key deletion.** A CMK can only be deleted with a 30-day waiting period, by a role separate from the runtime role.

## 7. Environment separation `[DECISION D-77]`

| Env | Key provider | Rule |
|---|---|---|
| local / test | `LocalKeyProvider`: a static 32-byte master key from `ALLY_LOCAL_MASTER_KEY`, or one generated per test run | Ciphertext prefix `ally1` with `env=local` in the AAD, so local ciphertext can never decrypt in staging or production. |
| CI | `LocalKeyProvider` with an ephemeral key | |
| staging | KMS, `alias/ally-staging-*` | A separate CMK. **Seeded data only — never a production snapshot** (decided 24 Oct 2026, below). Staging never receives production data or keys. |
| rehearsal (temporary) | KMS, the **production** aliases | Holds real founder data, so it is production and is governed as production. Destroyed when the rehearsal ends. See below. |
| production | KMS, `alias/ally-prod-*` | `KeyProvider` is refused unless `ENVIRONMENT == "production"` **and** `ALLY_KMS_DATA_KEY_ARN` is set. Boot fails rather than falling back to local (same fail-closed rule as auth, D-61). |

### Staging vs rehearsal — decided 24 Oct 2026

The `[UNKNOWN]` that sat here since Day 1 is answered. There was no staging
environment at all: the code accepts `ENVIRONMENT=staging` and this document
planned for it, but nothing ever deployed one. The AWS team found this while
verifying Step 9.

Two environments, because one cannot do both jobs:

**Staging — permanent, seeded data only.** No production snapshot, ever. This
is the rule already stated in the table above and it stands: "staging" in
practice means looser access, more credentials issued, and less monitoring, so
a full copy of founders' answers there would be a larger exposure than the one
this project exists to close.

**Rehearsal — temporary, real data, production rules.** The encryption backfill
has to be rehearsed against real data: the whole point is finding the odd
legacy rows, and seeded data has none. So a restored snapshot is used, and it
is treated as **production** throughout -- same access controls, same network
rules, same logging, same KMS aliases -- and **destroyed when the rehearsal
ends**. It is deliberately not called staging, because it is not one. Data
decides the controls; the label does not.

The short version: if an environment holds real founder data, it gets
production controls. There is no third tier.

Environment variable names (new): `ALLY_KEY_PROVIDER` (`kms` \| `local`), `ALLY_KMS_DATA_KEY_ARN`, `ALLY_KMS_INTEGRATION_KEY_ARN`, `ALLY_KMS_INDEX_KEY_ARN`, `ALLY_LOCAL_MASTER_KEY`, `ALLY_DEK_CACHE_TTL_SECONDS` (default 300), `ALLY_DEK_CACHE_MAX` (default 2048).

## 8. Migrating the Fernet calendar encryption `[DECISION D-78]`

1. **Dual-format decrypt.** Day 2 `EncryptionService.decrypt` accepts both the `ally1.` envelope and legacy Fernet tokens (Fernet tokens start with `gAAAAA`). Legacy Fernet is decrypted with `CALENDAR_TOKEN_KEY` through a `LegacyFernetProvider` that is used only for domain `integration`.
2. **Lazy re-encrypt.** `app/calendar_sync/connections.py` writes the new format on every token refresh and save (`connections.py:56,61,150`).
3. **Backfill job.** An internal job re-encrypts every remaining Fernet token. Metric: the count of legacy rows.
4. **Retire the key.** When the count reaches 0, remove `CALENDAR_TOKEN_KEY` and `LegacyFernetProvider`. Runbook: [RUNBOOKS.md](RUNBOOKS.md) R4.
5. **Error handling.** Decrypt failures keep the `[CODE]` behaviour: the connection is marked `error`, never fall back to plaintext. The error is logged by class name only.

## 9. What stays in Secrets Manager (not KMS envelope)

The following stay as ECS-injected Secrets Manager values:

- `DATABASE_URL`
- `SUPABASE_SERVICE_ROLE_KEY`, `SUPABASE_JWT_SECRET`, `SUPABASE_WEBHOOK_SECRET`
- `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET`
- `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`
- `EMAIL_PASSWORD`
- `GOOGLE_OAUTH_CLIENT_SECRET`, `GOOGLE_CALENDAR_CREDENTIALS_JSON`
- `INTERNAL_JOBS_SECRET`, `WAITLIST_FORWARD_SECRET`
- `JWT_SIGNING_KEYS`

Rules for these `[DECISION]`:

- every one of them comes from `secrets[]`, never from plain `environment`; **[UNKNOWN]** whether that is true today;
- Secrets Manager rotation is enabled where the vendor supports it;
- each secret has a named owner in [RUNBOOKS.md](RUNBOOKS.md) R1 (owners still to be assigned).

## 10. Day 2 implementation notes

This records what was built in `backend/app/core/crypto/` and every point where it differs from §1–§9.

### Built `[CODE]`

| Module | What it holds |
|---|---|
| `envelope.py` | `CiphertextEnvelope` (§5 format) |
| `providers.py` | `KeyProvider`, `KMSKeyProvider`, `LocalKeyProvider` |
| `repository.py` | `FounderDataKeyRepository` (SQL + in-memory) |
| `cache.py` | DEK cache |
| `service.py` | `CryptoService` |
| `factory.py` | Configuration wiring |

Migration `c4e7a2d91f30` creates `founder_data_keys`.

### Differences from §1–§9

| Topic | Design said | Built | Why |
|---|---|---|---|
| Index keys | "HMAC_256 KMS key OR a wrapped 256-bit secret" | **Wrapped secret.** `ALLY_INDEX_KEYS_WRAPPED="1:<b64 CiphertextBlob>,…"`, unwrapped once per process with KMS `Decrypt` (context `{app, env, purpose=blind-index, version}`, pinned to `ALLY_KMS_INDEX_KEY_ARN`). | Avoids a KMS call on every hash or lookup. |
| Production without KMS | D-77: refuse to boot | **Refused at point of use**: `EncryptionUnavailableError`, and `is_configured()` returns False. | A boot failure today would take down production, which does not encrypt anything yet. **Day 5 must add the boot-time refusal** once the CMKs exist. |
| Legacy Fernet | A `LegacyFernetProvider` inside the service | **The calendar adapter** (`app/calendar_sync/crypto.py`) reads Fernet. The central service only ever reads and writes `ally1`. | Calendar is the only legacy format; keeping it out of the core service keeps the service single-format. |
| Calendar backfill job | Day 2 K.2 item 8 | **Not built.** Legacy refresh tokens are upgraded lazily, one row at a time, only on a token refresh (`connections._upgrade_legacy_refresh_token`). | No bulk re-encryption in Day 2, per instruction. |
| `rewrap(founder_id, domain, to_version)` | K.1 | Split into `rotate_founder_key(domain, founder_id, actor, reason)` (new version, previous version becomes `decrypt_only`) and `reencrypt(...)` (one value). Neither is called by the app. | |
| `destroy_founder_keys(founder_id)` | K.1 | `destroy_founder_keys(founder_id, *, actor, reason, confirm=True)`. The actor must look like `system:x` or `admin:<id>` (never an email). The actor and reason are stored on each row; the event is logged with `founder_id`, `count` and `actor`. Not called by the app. | Explicit and auditable |
| Encryption context | `{env, domain, founder_id}` | `{app, env, domain, founder_id, key_version}` | Binds the wrapped DEK to its version as well |
| `founder_data_keys.encryption_context` column | §5 | Not stored. The context is fully derivable from the row and the environment. | Added instead: `provider`, `key_ref`, `rotated_at`, `destroyed_by`, `destroy_reason`. |
| Domains | 9 incl. `index` | 8 per-founder `DataDomain`s. `index` has no per-founder keys; it lives in the provider. | |
| AAD environment | "env" | `settings.ENVIRONMENT` lower-cased. **Renaming ENVIRONMENT after data is encrypted makes that data unreadable.** | |
| Extra setting | — | `ALLY_KMS_REGION`, `ALLY_INDEX_KEYS_WRAPPED`, `ALLY_INDEX_KEY_VERSION` (0 = newest) | |

### Behaviour worth knowing `[CODE]`

1. **Key creation.**
   - A founder's first encrypt in a domain creates `v1` inside the caller's transaction, in a savepoint so it cannot affect the caller's own writes.
   - The new DEK is cached **only after commit**. Caching it earlier would let later writes use a key whose row rolled back, producing unreadable ciphertext.
2. **Cache lifetime.** The DEK cache TTL is the window in which *another* process can still use a key that was rotated or destroyed elsewhere (default 300 s). The destroying process evicts immediately.
3. **No new keys after shredding.** A founder with any destroyed key gets no new keys in any domain (`KeyDestroyedError`).
4. **Logs.** The only logs are the lifecycle events `founder_data_key_created`, `founder_data_key_rotated` and `founder_data_keys_destroyed`. No plaintext, ciphertext, keys or provider responses (tests assert this).

### Calendar write mode `[CODE]`

- `ALLY_KEY_PROVIDER` unset: Fernet, as before, and one `calendar_tokens_written_in_legacy_format` warning per process.
- `ALLY_KEY_PROVIDER` set: `ally1.integration.*`.
- Reads accept both formats in either mode.
- **Keep `CALENDAR_TOKEN_KEY` set** until `count(*) WHERE NOT access_token_encrypted LIKE 'ally1.%' OR NOT refresh_token_encrypted LIKE 'ally1.%'` (ignoring empty values) is 0. Removing it earlier makes those connections show `error`.

### Runbook: index keys (staging/production, once the CMKs exist) `[UNKNOWN until done]`

```bash
aws kms generate-data-key --key-id alias/ally-<env>-index --key-spec AES_256 \
  --encryption-context app=ally,env=<env>,purpose=blind-index,version=1 \
  --query CiphertextBlob --output text
# -> set ALLY_INDEX_KEYS_WRAPPED="1:<that base64>" in the task definition (Secrets Manager)
```

**Never** keep the `Plaintext` field of that response. It is not needed: the app unwraps the blob itself.

### Still open for infrastructure `[UNKNOWN]`

- The CMKs `alias/ally-<env>-{data,integration,index}` do not exist as far as the repository can show.
- The ECS task-role grants (§6), with an encryption-context condition, are not defined in the repo.
- CloudTrail KMS data events and the Secrets Manager entries for the new settings are not defined in the repo.
- Production stays on `ALLY_KEY_PROVIDER` unset until these are done (§J items J-3, J-6, J-7, J-8, J-20).
