# AWS Marketplace integration (application side)

Status: **registration and account linking are built (Stages 2–3).** Lifecycle
events, entitlement sync, metering and the entitlement resolver are **not**
built yet. They wait on the decision gates in §7. Linking a subscription
**grants no access**.

Scope: application code only. Nothing here creates or changes AWS resources,
the listing, IAM, EventBridge, SQS or any deployment setting.

---

## 1. Flow

```
AWS Marketplace ──form POST──▶ app.goxlally.ai/aws-marketplace/register
  (buyer's browser,              │  vercel.json external rewrite (method, body,
   x-amzn-marketplace-token)     │  headers and Set-Cookie pass through, as for /api/*)
                                 ▼
               api.goxlally.ai/api/v1/aws-marketplace/register   (FastAPI)
                 1. read the form field; refuse empty/malformed without calling AWS
                 2. ResolveCustomer (server-side, immediately; the token is never stored or logged)
                 3. ProductCode must equal AWS_MARKETPLACE_PRODUCT_CODE
                 4. upsert aws_marketplace_customers on (CustomerAWSAccountId, LicenseArn)
                 5. mint a 256-bit single-use handle; store only its SHA-256
                 6. 303 → {PUBLIC_APP_URL}/aws-marketplace/link, handle in an HttpOnly cookie
                 ▼
     app.goxlally.ai/aws-marketplace/link   (SPA page, public route)
        GET /api/v1/aws-marketplace/registration → pending | expired | used | none
        not signed in → normal Ally sign-in/sign-up (/guided/login) → back here
        signed in     → shows the account email → founder clicks "Link subscription"
        POST /api/v1/aws-marketplace/link {confirm:true}  (bearer session + cookie)
           → licence.founder_id = this founder; handle consumed; cookie cleared
           → subscription_status: "pending_verification"  (no plan change)
```

On failure, the redirect carries only a coarse `?outcome=`:
`invalid | expired | unsupported | unavailable`. It never carries an AWS
identifier or the token.

### Why this shape

- **A static SPA cannot read a form POST.** The API reads it, behind the
  same Vercel external rewrite that every `/api/*` call already uses.
- **The cookie is host-only on `app.goxlally.ai`.** The browser's URL stays on
  the app host through the rewrite, so the cookie lands there. The SPA's own
  `/api/v1/*` calls go to that host, so the cookie comes back with no `Domain`
  attribute. For the same reason the listing **must** use the `app.goxlally.ai`
  URL: POSTing to `api.goxlally.ai` directly would put the cookie on the wrong
  host.
- **The page lives at `/aws-marketplace/link`, not `/register`.** Vercel
  rewrites match every HTTP method, so `/aws-marketplace/register` on the app
  host always reaches the API. A GET there is answered with a 303 to the page.
- **The cookie is `SameSite=Lax`.** It has to be set on the response to a
  cross-site POST from aws.amazon.com and survive the 303. It is only read
  back by same-site XHRs. It is also `Secure`, `HttpOnly`, has
  `Path=/api/v1/aws-marketplace`, and `Max-Age` equal to the TTL (default 60 min).
- **Linking requires an explicit, signed-in confirmation.** The email is shown
  so the founder knows which account they are linking. It is never used to
  match accounts. A licence owned by another founder is refused (409) and
  never reassigned.

### Evidence that the rewrite preserves the POST

- `/api/*` is already an external rewrite, and production already sends POST
  bodies through it:
  - JSON: `/auth/session`.
  - Multipart forms: chat attachments (`Form(...)` in `chat/router.py`) and
    voice.
- `Set-Cookie` already passes through it: `ally_refresh_token` is set by the
  API through that rewrite and read back from `app.goxlally.ai`.
- Verified locally in Chromium with the Vite dev proxy configured the same way
  (`frontend/vite.config.js`), using a cross-site auto-submitting form:
  - the cookie was set host-only with `HttpOnly`, `Secure`, `SameSite=Lax` and
    the expected path;
  - the 303 landed on the link page;
  - the token appeared in no app URL and in no storage;
  - linking worked for a returning founder, a new founder and an
    already-signed-in founder;
  - expired tokens and direct visits showed the right page;
  - `/app/*` still redirects signed-out users to login.
- **Still to verify on a Vercel preview deployment.** Vercel returning the
  upstream 303 to the browser has not been observed on a live deployment. To
  check it (no AWS call: an empty token is refused before AWS is contacted):

  ```
  curl -si -X POST https://<preview-host>/aws-marketplace/register \
       -H 'Content-Type: application/x-www-form-urlencoded' \
       --data 'x-amzn-marketplace-token='
  # expect: HTTP 303, Location: …/aws-marketplace/link?outcome=invalid
  #         (or ?outcome=unavailable while the product code is unset)
  ```

  If Vercel follows or rewrites the redirect instead of returning it, stop
  and report it. Do not move the listing to `api.goxlally.ai` silently: the
  cookie scoping depends on the app host.

---

## 2. Routes

| Method & path (under `/api/v1`) | Auth | Purpose |
|---|---|---|
| `POST /aws-marketplace/register` | none (IP rate limit 20/min) | AWS form POST. Always answers 303. |
| `GET /aws-marketplace/register` | none | 303 to the link page. |
| `GET /aws-marketplace/registration` | cookie only | `{"state": "pending\|expired\|used\|none"}`. No identifiers. |
| `DELETE /aws-marketplace/registration` | none | Clears the cookie ("start over"). |
| `POST /aws-marketplace/link` | Ally bearer session + cookie | Body `{"confirm": true}`. |

Link responses:

- **200** returns `{status:"linked", newly_linked, aws_account_hint:"••••1234", subscription_status:"pending_verification"}`. A retry by the same founder after success is also 200, with `newly_linked:false`.
- **400** means confirmation is missing.
- **401** means the founder is not signed in.
- **404** (`RegistrationNotFoundError`) means there is no cookie, or it names no handle.
- **409** (`MarketplaceAccountAlreadyLinkedError`) means the licence is owned by another founder.
- **410** (`RegistrationExpiredError`) means the handle has expired, or was used by someone else.

---

## 3. Configuration

| Setting | Default | Notes |
|---|---|---|
| `AWS_MARKETPLACE_PRODUCT_CODE` | `""` | **Empty turns the integration off.** Every POST then gets `outcome=unavailable` and AWS is never called. Supplied by the AWS team; not a secret. |
| `AWS_MARKETPLACE_REGION` | `us-east-1` | Region for the Metering API client. Must be confirmed by the AWS team. |
| `AWS_MARKETPLACE_REGISTRATION_TTL_MINUTES` | `60` | Handle lifetime. AWS tokens themselves last 4 h. |
| `AWS_MARKETPLACE_COOKIE_NAME` | `ally_mp_registration` | |
| `AWS_MARKETPLACE_COOKIE_SECURE` | `true` | Leave on. Browsers treat `localhost` as secure. |
| `PUBLIC_APP_URL` | `""` | **Must be `https://app.goxlally.ai` in production** (see §6). When empty, the redirect is relative, which also resolves correctly behind the rewrite. |

AWS credentials are not configuration. boto3 uses the standard chain (the ECS
task role).

---

## 4. Data model (migration `c2d8e4f1a937`, additive only)

- **`aws_marketplace_customers`** holds one licence per row.
  - Columns: `customer_aws_account_id`, `license_arn` (together `UNIQUE`),
    `product_code`, an optional legacy `customer_identifier` that is never
    used for identity, `founder_id` (FK, `NULL` until claimed), `linked_at`,
    and timestamps.
  - A `CHECK` keeps `founder_id` and `linked_at` set or unset together.
  - It holds no subscription state.
- **`aws_marketplace_registration_handles`**: `handle_hash` (SHA-256, unique),
  `customer_id`, `expires_at`, `consumed_at`.
  - Expired handles more than a day old are swept on each new registration.
- **RLS:**
  - Customers use the standard `ally_founder_isolation` policy: a founder
    reads only their own licences.
  - Handles use `ally_app_system_only`: admin context only, never readable by
    a founder.
  - Registration and the claim run under the admin RLS context. Scope is one
    handle, found by hash, and the one licence it points at, so the handle is
    the capability.
  - Covered by `tests/test_aws_marketplace_rls_pg.py` and the cross-founder
    suite, run as `ally_app`.
- **Erasure:** `aws_marketplace_customers` is **retained as is**, like
  `payments`. It is billing identity needed to reconcile what AWS bills, and
  holds no name, email or content. Privacy owner to confirm.
- **Not stored anywhere:** the raw registration token, the raw handle, the
  buyer's email.
- **Not touched:** `founders.plan_type`, `subscriptions`, `payments`,
  `webhook_logs`. Every Razorpay record is unchanged.

Concurrency: the claim locks the handle row, then the licence row
(`SELECT … FOR UPDATE`, always in that order).
- Two tabs presenting the same handle serialise on the handle.
- Two handles for the same licence serialise on the licence; the second
  claimant gets 409.
- A failed commit rolls back the whole claim.

---

## 5. Tests

| File | Needs | Covers |
|---|---|---|
| `tests/test_aws_marketplace_client.py` | nothing (botocore `Stubber`, validated against the real service model) | Success; legacy id; every documented ResolveCustomer error plus AccessDenied → kind; the token absent from the error, with no exception chaining; incomplete response; transport failure. |
| `tests/test_aws_marketplace_registration.py` | Postgres (backend-tests CI job) | Valid registration and cookie attributes; the token absent from Location, cookie, DB and logs; missing, empty, malformed, oversized or JSON body; invalid, expired, throttled or SDK-failed token; wrong product; missing LicenseArn; unconfigured; duplicate POSTs; relative redirect when `PUBLIC_APP_URL` is empty; GET fallback; registration state; unauthenticated link; confirmation required; new founder; existing founder with an active Razorpay subscription (unchanged); missing or forged cookie; same-founder retry; replay by another founder; expiry; licence owned by another founder (409, not reassigned); concurrent claims (deterministic lock test, mutation-checked); rollback on commit failure. |
| `tests/test_aws_marketplace_rls_pg.py` | `ALLY_DAY4_PG_DSN` (CI Day 4 step) | Runs as `ally_app`: register and link work; isolation between founders; handles invisible to founders; a founder context cannot claim directly. |

Integration tests needing AWS (not written; they need item 7 in §8): a real
ResolveCustomer against a limited listing, and the full browser flow from the
AWS console.

---

## 6. `PUBLIC_APP_URL`

- **How it is read:** `settings.PUBLIC_APP_URL`, stripped and without a
  trailing slash.
  - Used by `link_page_url()`, which mirrors the calendar callback's
    `_return_url`.
  - Empty means a relative `Location`.
- **The problem:** `config.py` documents that production currently holds
  `https://goxlally.ai`. With that value, the post-registration redirect
  would land on the marketing site, which has no such route and doesn't see
  the cookie.
- **Required production change:** set `PUBLIC_APP_URL=https://app.goxlally.ai`.
  - This belongs to the deployment/configuration owner.
  - Nothing in this change sets it or claims it has been set.
  - Alternatively, unset it, so the redirect is relative.
- **Tests:** redirect construction is covered with the variable set and unset.

---

## 7. Decision gates (not built until these are answered)

### Stage 4: lifecycle events
Blocked on the **event contract** (item 6 in §8). Once it is agreed, the
handler will follow `webhooks/razorpay.py`:
- authenticate with the agreed mechanism, using constant-time comparison;
- persist the event id and processing state before acknowledging;
- deduplicate on the EventBridge event `id`;
- return 5xx only on a genuine processing failure, so the event is retried;
- treat event payloads as triggers only, and re-read current state from AWS
  (GetEntitlements for contracts), so duplicates and out-of-order events
  converge;
- store per-licence subscription state in a Marketplace-owned table, never in
  `subscriptions` or `founders.plan_type` directly;
- add a migration widening `webhook_logs_source_check` (or a dedicated
  Marketplace event table).

No payload shape, event source or state name will be assumed before the
contract exists.

### Stage 5: entitlements and pricing
Blocked on the **pricing model** (item 2) and the **coexistence policy**
(item 8). Plan:
- a pure resolver: `(Razorpay subscriptions, Marketplace licences) →
  effective access`;
- provider records stay separate from the derived result;
- no precedence rule is coded until it is approved.

Questions for the product owner:
1. **Tiers:** if both providers grant paid tiers, does the higher tier apply,
   or something else?
2. **Credits:** do monthly credit allowances add up across providers, or does
   one allowance apply?
3. **Daily limits:** do token limits follow the effective tier only?
4. **Lapsed Marketplace:** when Marketplace lapses but Razorpay is active (or
   the reverse), is there a grace period and does any notice go out?
5. **Refunds and cancellations:** does any action in Ally cancel either
   provider? Today, nothing does.
6. **Free tier:** is the free tier a floor, or replaced by any paid
   relationship?
7. **Dimensions:** which Marketplace dimensions map to which Ally tier?
8. **Upgrades:** may a founder holding a Marketplace licence still upgrade
   through Razorpay, and should the UI warn about double billing?

### Other open items
- **LaunchGate:** while the launch gate is armed, `/aws-marketplace/link`
  shows the holding screen like every non-exempt route. Should Marketplace
  buyers be exempt? That is product's call; it is not changed here.

---

## 8. External dependency report

"Blocks" says what each item blocks today: **code** (writing it), **local**
(unit tests), **staging** (an integration test against AWS) or **prod**
(production readiness).

| # | Item | Blocks | Evidence needed | Owner |
|---|---|---|---|---|
| 1 | Marketplace **product code** | staging, prod (the integration is off until set) | The listing's product code, in writing | AWS team |
| 2 | Exact **pricing model** (SaaS subscription, contract, or contract with consumption) and any **metering dimensions** | code for Stage 5 and metering | Listing pricing configuration: dimension API names and units | AWS team / product |
| 3 | Metering API **region** and confirmation that ResolveCustomer runs **in the seller account** that published the listing | staging, prod | Region, plus the account ID of the ECS task role and of the seller | AWS team |
| 4 | The workload identity (ECS task role) holds `aws-marketplace:ResolveCustomer` (and later `aws-marketplace:GetEntitlements` and/or `aws-marketplace:BatchMeterUsage`, per #2) | staging, prod | The IAM policy statement, or a successful staging call | AWS team |
| 5 | Approved **fulfillment URL** `https://app.goxlally.ai/aws-marketplace/register` registered on the listing, plus the Vercel preview check in §1 | staging, prod | Listing configuration screenshot; curl output from the preview | AWS team (listing); app team (preview check) |
| 6 | **Lifecycle event contract**: delivery (EventBridge API destination → HTTPS, or other), auth mechanism and header, event types, sample payloads, retry policy | code for Stage 4 | A written contract and real sample events from a test account | AWS team |
| 7 | **Test listing** (limited visibility) and **test buyer** account access | staging | Listing ID and buyer account(s) able to subscribe | AWS team |
| 8 | Product-approved **entitlement and billing-coexistence policy** (§7 questions) | code for Stage 5 | Written answers | Product owner |
| 9 | Production `PUBLIC_APP_URL=https://app.goxlally.ai` (or unset) | prod | Deployment config showing the value | Deployment/config owner |

Prompt to send the AWS team for items 1–7:

> For the GoXL Ally SaaS listing, please confirm:
> (1) the product code;
> (2) the pricing model and dimension API names;
> (3) the Metering API region, and that the ECS task role runs in the seller account that published the listing;
> (4) that the role has `aws-marketplace:ResolveCustomer`, plus GetEntitlements and/or BatchMeterUsage as the pricing model requires;
> (5) that the fulfillment URL is set to `https://app.goxlally.ai/aws-marketplace/register`;
> (6) how subscription lifecycle events will reach us: an EventBridge API destination to an HTTPS endpoint we provide (please state the auth header and secret delivery) or otherwise, which event types, and sample payloads;
> (7) a limited test listing and test buyer accounts.
