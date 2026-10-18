# AWS Marketplace integration (application side)

Status:
- **Built:** registration and account linking (Stages 2–3), and the
  capacity exemption for verified paid buyers (§9b). The exemption is **off
  by default**.
- **Not built:** lifecycle events, entitlement sync, metering and the
  entitlement resolver. They wait on the decision gates in §7.
- Linking a subscription **grants no access**. The exemption grants only an
  ordinary Free account.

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
- **Still to verify on a live Vercel deployment.** See the runbook below.
  Not yet observed on Vercel itself:
  - that Vercel hands the upstream 303 back to the browser rather than
    following it;
  - that the cookie set behind the rewrite keeps its attributes.

### Preview verification runbook (for the deployment owner)

Vercel built a preview for every pushed commit of this branch.
- **One limit applies:** `vercel.json` hardcodes the rewrite target as
  `https://api.goxlally.ai`, so a preview proxies to the **production API**.
  That API only has these routes once this backend is deployed.
- **Phase A runs now.** Phase B needs this backend deployed, with
  `AWS_MARKETPLACE_PRODUCT_CODE` left **unset**, so that AWS is never called.

Never use a real registration token. All commands below send an empty token,
or a fake one that the unset product code stops before any AWS call.

**Phase A: the rewrite reaches the API and keeps the method (backend not yet deployed)**

```
P=https://<preview-host>        # from the Vercel check on the commit
curl -si -X POST "$P/aws-marketplace/register" \
     -H 'Content-Type: application/x-www-form-urlencoded' \
     --data 'x-amzn-marketplace-token=' | sed -n '1,20p'
```

- **Expect:** a JSON body in the API's error shape
  (`{"error": …, "message": "Not Found", "request_id": …}`), status 404.
  - That body can only come from FastAPI, so the POST crossed the rewrite.
  - A Vercel 404 or 405 HTML page means the rewrite did not match. Check that
    the rule sits before the SPA catch-all.
- Also confirm the SPA page is served:

  ```
  curl -sI "$P/aws-marketplace/link" | head -1
  ```

  Expect `200`, with `text/html`.

**Phase B: full behaviour (backend with this branch deployed, product code unset)**

1. Redirect and cookie handling:

   ```
   curl -si -X POST "$P/aws-marketplace/register" \
        -H 'Content-Type: application/x-www-form-urlencoded' \
        --data 'x-amzn-marketplace-token=preview-check-not-a-real-token' | sed -n '1,20p'
   ```

   Expect:
   - `HTTP/2 303`. Not a 200 holding the link page's HTML, which would mean
     Vercel followed the redirect.
   - `location: …/aws-marketplace/link?outcome=unavailable`.
   - A `set-cookie: ally_mp_registration=""; …Max-Age=0; Path=/api/v1/aws-marketplace; SameSite=lax; Secure; HttpOnly` header with **no `Domain=`**. These are the same attributes the success cookie carries.
   - No token anywhere in the headers or body.
2. **Body preservation.** Repeat with the field missing (`--data 'other=1'`).
   Expect `outcome=invalid`, where step 1 gave `outcome=unavailable`. The
   token's shape is checked before the configuration, so the two outcomes
   differ only if the API actually read the form field. Pinned by
   `test_unconfigured_still_tells_a_missing_token_apart`.
3. **Browser.** Host this file anywhere *other* than the app host, open it
   in a browser, and watch DevTools → Network:

   ```html
   <form method="post" action="https://<preview-host>/aws-marketplace/register">
     <input type="hidden" name="x-amzn-marketplace-token" value="preview-check-not-a-real-token">
   </form><script>document.forms[0].submit()</script>
   ```

   - **Expect:** the 303 is visible on the POST, and the browser lands on
     `/aws-marketplace/link?outcome=unavailable`, showing "We couldn't
     complete your registration just now".
   - **Check that the token never appears in:** the address bar after the
     redirect; Application → Local/Session Storage; Cookies.
4. **Logs.** Search the backend logs for `preview-check-not-a-real-token`.
   Expect **zero** hits. The registration line logs `token_present` only.
5. **Redirect host.** If the backend has `PUBLIC_APP_URL` set, the redirect
   goes to that host, not to the preview. To keep a preview self-contained,
   leave `PUBLIC_APP_URL` unset on the backend used for the check; the
   relative redirect then stays on the preview host.

**The success path** sets a real handle cookie, with the same attributes as in
step 1. It needs a token AWS will actually resolve, so it can only be checked
with the AWS team's limited test listing (dependency 7 in §8).
- Until then it is covered by the local Chromium run and by
  `test_valid_registration_records_the_licence_and_sets_a_handle_cookie`.

If Vercel follows or rewrites the redirect instead of returning it, stop and
report it. Do not move the listing to `api.goxlally.ai` silently: the cookie
scoping depends on the app host.

---

## 2. Routes

| Method & path (under `/api/v1`) | Auth | Purpose |
|---|---|---|
| `POST /aws-marketplace/register` | none (IP rate limit 20/min) | AWS form POST. Always answers 303 (a 429 when rate-limited). |
| `GET /aws-marketplace/register` | none | 303 to the link page. |
| `GET /aws-marketplace/registration` | cookie only | `{"state": "pending\|expired\|used\|none"}`. No identifiers. |
| `DELETE /aws-marketplace/registration` | none | Clears the cookie ("start over"). |
| `POST /aws-marketplace/session` | upstream IdP token, as for `/auth/session` (IP rate limit 20/min) + cookie | `/auth/session` exactly, except a verified paid first-time buyer may skip capacity 0 (§9b). Same `SessionResponse`. |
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
| `AWS_MARKETPLACE_CAPACITY_EXEMPTION` | `false` | Turns on §9b. While false, `/aws-marketplace/session` is `/auth/session` and AWS is never asked. Even when true, it needs the Agreement API permissions (§8 item 4); without them every check fails closed. |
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
  `payments`. See §4a; this awaits privacy/legal approval.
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

### 4a. What remains after a founder deletes their account

How erasure works today (`AccountDeletionExecutor`):
- The `founders` row is **anonymised, not deleted**. The email becomes
  `deleted-founder-{id}@erased.ally.local`, the name becomes "Deleted
  Founder", and `user_id` becomes a fresh random UUID. `founder_id` and
  `plan_type` are kept.
- The new tables are listed in the executor as follows.

| Table | Action | Fields left after erasure | Why | RLS afterwards |
|---|---|---|---|---|
| `aws_marketplace_customers` | **RETAIN as is** (`_RETAIN_AS_IS`) | `customer_id`, `product_code`, `customer_aws_account_id`, `license_arn` (which embeds the account id), `customer_identifier` (legacy, normally NULL), `founder_id` (now pointing at the anonymised tombstone), `linked_at`, `capacity_exemption_claimed_at`, `first/last_registered_at`, `created_at`, `updated_at` | Billing identity: needed to reconcile AWS's billing and disbursement reports, and to answer disputes about a licence AWS keeps charging for. Same reasoning as `payments`. | `ally_founder_isolation`: no founder session can match any more, because the old `user_id` no longer exists. Readable only under the admin (system) RLS context. |
| `aws_marketplace_registration_handles` | Not in any list (no `founder_id` column) | `handle_hash` (SHA-256 of a random value), `customer_id`, `expires_at`, `consumed_at`, `created_at` | No personal data. | `ally_app_system_only`: admin context only. Swept one day after expiry by the next registration. |

Pinned by `test_account_erasure_retains_the_licence_row_as_documented`, which
runs the real executor as `ally_app`.

**What erasure does not do:**
- It does not cancel or notify anything at AWS. The Marketplace subscription
  keeps running and billing until the buyer cancels it in AWS.
- Once lifecycle events exist (Stage 4), an event for this licence will
  resolve to an erased founder. That handler must treat it as "no active
  founder" and grant nothing.

**Approval needed before changing this** (privacy/legal; nothing has been
changed pending it):
1. Is an AWS account ID personal data for an individual buyer (as opposed to
   a company)? `license_arn` contains it too.
2. Retention period, for example statutory accounting years, as for
   `payments`.
3. Which of these to do:
   - keep linked to the tombstone (today's behaviour);
   - **unlink** on erasure (`founder_id`, `linked_at` → NULL; the row stays
     for billing);
   - scrub `customer_aws_account_id` after the period.
   Unlinking is a one-line move from `_RETAIN_AS_IS` to `_SCRUB_SQL`. It
   would also let the same AWS buyer link a new Ally account later; today
   that is refused, because the licence stays owned by the tombstone.
4. Whether the deletion confirmation should tell a Marketplace buyer to
   cancel in AWS.

`docs/security/RETENTION_AND_ERASURE_POLICY.md` now lists both tables, with
the decision marked `[PRODUCT/LEGAL DECISION]`.

---

## 5. Tests

| File | Needs | Covers |
|---|---|---|
| `tests/test_aws_marketplace_client.py` | nothing (botocore `Stubber`, validated against the real service model) | Success; legacy id; every documented ResolveCustomer error plus AccessDenied → kind; the token absent from the error, with no exception chaining; incomplete response; transport failure. |
| `tests/test_aws_marketplace_registration.py` | Postgres (backend-tests CI job) | Valid registration and cookie attributes; the token absent from Location, cookie, DB and logs; missing, empty, malformed, oversized or JSON body; invalid, expired, throttled or SDK-failed token; wrong product; missing LicenseArn; unconfigured; duplicate POSTs; relative redirect when `PUBLIC_APP_URL` is empty; missing token still `invalid` while unconfigured; GET fallback; registration state; unauthenticated link; confirmation required; new founder; existing founder with an active Razorpay subscription (unchanged); missing or forged cookie; same-founder retry; replay by another founder; expiry; licence owned by another founder (409, not reassigned); concurrent claims (deterministic lock test, mutation-checked); rollback on commit failure. |
| `tests/test_aws_marketplace_migration_pg.py` | `ALLY_DAY4_PG_DSN` (CI Day 4 step) | The downgrade refuses with licence data present, and the tables, rows, RLS and policies are unchanged afterwards; on empty tables the downgrade/upgrade round trip restores tables, RLS and policies. |
| `tests/test_aws_marketplace_rls_pg.py` | `ALLY_DAY4_PG_DSN` (CI Day 4 step) | Runs as `ally_app`: register and link work; isolation between founders; handles invisible to founders; a founder context cannot claim directly; account erasure retains the licence row exactly as documented in §4a. |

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

### Other open items: two things that can stop a buyer from finishing

Proposed fixes, trade-offs and tests are in §9; the deployment order is in §10.

**(a) The launch gate**

How it works:
- `frontend/src/components/LaunchGate.jsx` wraps every route except
  `/admin`, `/terms` and `/privacy`.
- While the state is `armed` or `counting`, it renders the holding screen
  instead of the page.
- It is **frontend-only**: no backend route checks the launch state (`grep`
  finds none outside `app/launch/` and its own routes), and it fails open.
- The seeded state is `open`. The production state is not known from here.

What happens to a buyer while it is armed:
- `POST /aws-marketplace/register` is **not** blocked. Vercel sends it to
  the API before the SPA loads, so the licence is recorded and the cookie set.
- `/aws-marketplace/link` **is** blocked, and so is `/guided/login`, which
  the page sends signed-out buyers to.
- The handle cookie lapses after 60 minutes. A buyer still held after that
  has to start again from the AWS console, which issues a fresh token.

**Decided: option 1.** Marketplace stays unavailable until the normal
launch gate is open. No exemption is implemented and `LaunchGate.jsx` is
unchanged. The options as they were weighed:
1. **No code change; sequence it operationally.** Don't make the listing
   public, or don't arm the gate, while the other is live. *Recommended:*
   zero code, nothing bypassed.
2. **Exempt `/aws-marketplace/link` only.** Smallest code change: add it to
   `UNGATED`. It changes no authentication, plan or route protection, and
   linking still requires a signed-in session. But on its own it only helps
   buyers who already hold an Ally session. A signed-out buyer's "Sign in"
   button leads to the gated `/guided/login`, so the page would need launch-
   aware copy ("Ally opens soon; return from AWS Marketplace then").
3. **Exempt `/aws-marketplace/link` and `/guided/login`.** Lets buyers
   finish, but it opens sign-in to *everyone* while the gate is up. That
   defeats the gate's purpose. Not recommended.

**(b) Direct-signup capacity (found during this review)**

- `direct_signup_capacity.remaining` is seeded at **0** (migration
  `c8f3a92e1d47`). When it is 0, a brand-new identity is **waitlisted** at
  `/auth/session` (`ensure_founder_or_waitlist`), and no `founders` row is
  created.
- A first-time Marketplace buyer therefore cannot get the account they need
  to link (`POST /link` → 404 `FounderNotFoundError`). They are shown the
  waitlist screen instead, after paying AWS.
- Existing founders are unaffected.
- The production capacity value is not known from here.
- The local browser check of the "new user" path used a pre-created founder
  row, so it did **not** exercise this.

**Decided and implemented (off by default):** a dedicated, server-verified
`POST /aws-marketplace/session` for verified **paid** buyers. Ordinary
capacity is unchanged. See §9b. The options as they were weighed:
1. **Operational:** keep direct capacity open while the listing is live.
2. **Code:** let a valid, unexpired registration skip the capacity check at
   `/auth/session`.
   - The cookie is scoped to `/api/v1/aws-marketplace`, so this needs the
     handle re-presented, or a short-lived marker.
   - It must grant nothing beyond a free founder row.
   - It is a change to provisioning and needs security review.
3. **Approve on registration:** pre-approve on the waitlist. That needs the
   buyer's email, which AWS does not provide.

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
| 4 | The workload identity (ECS task role) holds `aws-marketplace:ResolveCustomer`. For the capacity exemption it also needs `aws-marketplace:SearchAgreements`, `aws-marketplace:GetAgreementEntitlements` and `aws-marketplace:GetAgreementTerms`; the Service Authorization Reference also lists `aws-marketplace:ViewSubscriptions` as a dependent action. Later, `GetEntitlements` and/or `BatchMeterUsage` as #2 requires. | staging, prod | The IAM policy statement, or a successful staging call | AWS team |
| 5 | Approved **fulfillment URL** `https://app.goxlally.ai/aws-marketplace/register` registered on the listing, plus the Vercel preview check in §1 | staging, prod | Listing configuration screenshot; curl output from the preview | AWS team (listing); app team (preview check) |
| 6 | **Lifecycle event contract**: delivery (EventBridge API destination → HTTPS, or other), auth mechanism and header, event types, sample payloads, retry policy | code for Stage 4 | A written contract and real sample events from a test account | AWS team |
| 7 | **Test listing** (limited visibility) and **test buyer** account access | staging | Listing ID and buyer account(s) able to subscribe | AWS team |
| 8 | Product-approved **entitlement and billing-coexistence policy** (§7 questions) | code for Stage 5 | Written answers | Product owner |
| 9 | Production `PUBLIC_APP_URL=https://app.goxlally.ai` (or unset) | prod | Deployment config showing the value | Deployment/config owner |
| 10 | Launch gate vs. a public listing (§7a) | prod | A decision: option 1, 2 or 3 | Product owner |
| 11 | Direct-signup capacity for new Marketplace buyers (§7b) | prod | A decision; if option 1, the capacity value kept open | Product owner |
| 12 | Retention of `aws_marketplace_customers` after erasure (§4a) | prod | Written privacy/legal answer to the four questions | Privacy / legal |

Prompt to send the AWS team for items 1–7:

> For the GoXL Ally SaaS listing, please confirm:
> (1) the product code;
> (2) the pricing model and dimension API names;
> (3) the Metering API region, and that the ECS task role runs in the seller account that published the listing;
> (4) that the role has `aws-marketplace:ResolveCustomer`, plus GetEntitlements and/or BatchMeterUsage as the pricing model requires;
> (5) that the fulfillment URL is set to `https://app.goxlally.ai/aws-marketplace/register`;
> (6) how subscription lifecycle events will reach us: an EventBridge API destination to an HTTPS endpoint we provide (please state the auth header and secret delivery) or otherwise, which event types, and sample payloads;
> (7) a limited test listing and test buyer accounts.

---

## 9. Buyer-journey blockers: proposed fixes (awaiting approval, NOT implemented)

Both root causes are reproduced against today's code. The tests are in
`tests/test_aws_marketplace_buyer_journey.py`, Part 1, which passes. The
launch-gate case was also reproduced in Chromium:
- with `launch_state` armed, the AWS POST still reached the API and set the
  cookie;
- `/aws-marketplace/link` and `/guided/login` both showed "We're opening the
  doors shortly";
- `/terms` rendered normally.

### 9a. Launch gate

**Code path:**
1. `App.jsx` wraps all routes in `<LaunchGate>`.
2. `LaunchGate.jsx` polls `GET /api/v1/launch/status`
   (`app/api/v1/launch/routes.py` → `app/launch/service.py`).
3. Unless the path is in `UNGATED = ['/admin', '/terms', '/privacy']`, a
   closed state renders `HoldingScreen` instead of the route.

No API route consults the launch state, so **the gate is a display control,
not a security boundary**. Exempting a route from it changes no
authentication, entitlement or API access.

| Option | Change | Existing users | New buyers | Ordinary visitors |
|---|---|---|---|---|
| **1. Keep Marketplace unavailable until launch** *(recommended)* | None. Operational rule: the listing is not public while the gate is armed. | Unchanged | Can't finish until launch; must restart from the AWS console if their 60-min handle lapses | Unchanged |
| 2. Exempt only `/aws-marketplace/link` | Add the path to `UNGATED` | Already-signed-in founders can link | Dead end: "Sign in" leads to the gated `/guided/login` | Unchanged |
| 3. Option 2, plus `/guided/login` only while the server confirms a pending registration | `LaunchGate.jsx`: on `/aws-marketplace/link` render through; on `/guided/login`, when the gate is closed, call `GET /api/v1/aws-marketplace/registration` and render through **only** if it returns `pending` | Can sign in and link | Can sign in or sign up and link. Every route after that (`/app`, `/guided/welcome`) is still held until launch | Unchanged: with no cookie the state is `none`, so the gate holds. One extra rate-limited GET when visiting `/guided/login` while gated. |

- Option 3 relies on server-side handle state, not a browser flag. Like all
  of the gate, it can be bypassed by editing client JavaScript, which is
  already true today and harmless, because the API is not gated.
- No database, auth or entitlement change for any option.
- Option 3 touches `frontend/src/components/LaunchGate.jsx` only. Its test
  needs a frontend test runner, which the repo does not have.
- **Proposed browser checks** (Playwright, which needs your approval to add):
  - gate armed, pending cookie: `/aws-marketplace/link` and `/guided/login`
    render;
  - gate armed, no cookie: `/guided/login` shows the holding screen;
  - gate armed, after linking: `/app` shows the holding screen;
  - gate open: everything unchanged.

### 9b. Direct-signup capacity

**Code path:**
1. `Login.jsx` → `services/auth.js` `exchangeForBackendSession` →
   `POST /api/v1/auth/session` (`app/api/v1/auth/routes.py` `start_session`).
2. That calls `identity_is_erased`, then `ensure_founder_or_waitlist`
   (`app/services/provisioning.py`).
3. A new identity not approved through the waitlist meets
   `_take_a_direct_signup_slot`. With `remaining = 0` (the seed, migration
   `c8f3a92e1d47`) it goes to `_queue_for_waitlist`: no founder row, but Ally
   tokens are still issued with `waitlisted: true`.
4. `POST /aws-marketplace/link` then fails in `get_founder_record` with 404
   `FounderNotFoundError`.
5. The handle cookie can't help at `/auth/session`, because its `Path` is
   `/api/v1/aws-marketplace`.

**Decision (approved):** keep ordinary capacity, waitlist, authentication and
rate limits exactly as they are, and let a first-time buyer with a
**verified, paid** Marketplace agreement create an account through a
dedicated, server-verified endpoint. **Implemented, off by default.**

#### How `POST /api/v1/aws-marketplace/session` works

It is `/auth/session` placed under the cookie's path.
`app/api/v1/auth/routes.py` now holds the whole of `/auth/session` in
`issue_session()`. `/auth/session` calls it with no extra argument, so its
behaviour, including the arguments it passes to provisioning, is unchanged.
The Marketplace route calls the same function. In order:

1. The same IP rate limit as sign-in (20/min, its own bucket), then the same
   upstream-token verification (`get_upstream_identity`). A bad token gets
   401 before anything else runs.
2. **The erased-identity refusal comes first.** An erased account can never
   spend an exemption.
3. The exemption is attempted only if all of these hold. Each "no" leaves
   the buyer exactly where `/auth/session` would.
   - `AWS_MARKETPLACE_CAPACITY_EXEMPTION` is true.
   - There is a handle cookie, and the identity has **no founder yet**. An
     existing account never spends a licence's exemption.
   - The handle is pending: it exists by hash, is unexpired and unconsumed,
     its licence is unowned, and the licence's exemption is unspent.
     (`exemption_candidate`, read-only, no locks held.)
   - **AWS confirms a paid entitlement** for that licence: see the next
     subsection. AWS is called outside any lock.
   - **Atomic claim** (`claim_capacity_exemption`). Under the system RLS
     context, on a separate DB session, it locks the handle and then the
     licence (`FOR UPDATE`, the same order as `link()`), re-checks every
     condition, and sets `aws_marketplace_customers.capacity_exemption_claimed_at`.
     A concurrent claim waits on the row lock, then sees it spent.
4. `issue_session(..., capacity_exempt=True)` makes
   `ensure_founder_or_waitlist` skip the capacity check, **and nothing
   else**: the identity, Cognito relink, existing-founder lookup,
   `ENABLE_FOUNDER_PROVISIONING` and `create_founder_on_signup` are all
   exactly as for anyone.
5. **Release, decided from the database.**
   - The claim is released only when the system session finds **no** founder
     for this identity: an existing or relinked account, provisioning that
     created nothing, or a failure before anything was committed.
   - **It is never decided from the session step's own report.** Provisioning
     commits the founder, then reads it back. If that read-back fails, the
     catch-all reports "waitlisted" although the account exists. An exception
     after the commit (issuing tokens) looks the same.
   - Before the pre-merge fix, that released the exemption and let a second
     identity create a second account from the same licence (reproduced
     against `ed644d2`).
   - Now a founder found, or an answer that could not be obtained, keeps the
     exemption spent. **One licence can create at most one account** this way.
   - The founder lookup and everything else before the AWS call run on the
     system session. The request session's read-only transaction from the
     erased-account check is ended first, so no request connection sits idle
     in a transaction while AWS is asked.

Nothing is linked: the explicit `POST /link` confirmation is still required.
The client chooses only which endpoint to call; frontend state, query
parameters, storage and any client "Marketplace" flag are never consulted.
The only input is the HttpOnly handle, which is resolved and checked on the
server.

#### Entitlement verification (`app/aws_marketplace/entitlement.py`)

ResolveCustomer only proves a buyer subscribed. It says nothing about paid
versus trial.
- `GetEntitlements` applies only to SaaS *contracts*.
- AWS states that free-trial customers pass entitlement checks "the same
  way" as paid ones.
- Free trials are identified with the Agreement API (Seller Guide,
  "Creating a SaaS free trial offer").

So the verifier asks the **AWS Marketplace Agreement Service** (us-east-1
only), as the proposer. This works for every SaaS pricing model, so it does
not depend on the unconfirmed pricing model:

1. `SearchAgreements` with `PartyType=Proposer`,
   `AgreementType=PurchaseAgreement`, `LicenseArn=<the licence ResolveCustomer
   returned>` and `Status=ACTIVE`. The answer is re-checked rather than
   trusted:
   - exactly one ACTIVE agreement must list this licence;
   - its acceptor must be the same AWS account.
2. `GetAgreementEntitlements`: this licence's entitlement must be
   `PROVISIONED`. `PENDING`, `SCHEDULED`, `FAILED` and `DEPROVISIONED` are
   not.
3. `GetAgreementTerms`:
   - **any `freeTrialPricingTerm` means not eligible**;
   - otherwise at least one charge must be **strictly positive**, from:
     usage-based rate-card prices, fixed-upfront price, recurring-payment
     price, payment-schedule amounts, or configurable-upfront prices for the
     configuration the buyer *selected*, on dimensions they took a positive
     quantity of;
   - all-zero prices (a **$0 offer**) mean not eligible.
   - `variablePaymentTerm` (a ceiling on seller payment requests, not a
     charge) and unknown term types are not counted.

Verdicts: `paid` (the only eligible one), `free_trial`, `no_positive_charge`,
`entitlement_not_provisioned`, `no_agreement`, `ambiguous_agreement`,
`account_mismatch`, `unavailable`. Every AWS error is `unavailable`,
including the `AccessDenied` that production will return until item 4 in §8
is granted. Only the verdict and the internal licence id are logged, never
AWS identifiers.

#### What a buyer let in this way receives

Confirmed in code, identical to every direct sign-up:
- `plan_type='free'`, the column default;
- 1,431 one-time signup credits (`PLANS[FREE].signup_credits`), written to
  `credits_balance`, expiring after 30 days, with a `signup_credits` ledger
  row (`create_founder_on_signup`);
- Free features, which depend on `PUBLIC_LAUNCH`: the testing set before
  launch, an empty set after it.

No paid tier, feature or credit comes from the exemption or from AWS.

#### Security assumptions
- The verifier's decisions are only as good as AWS's Agreement API answers
  for our seller account. Responses are validated against botocore's service
  model in tests, but live behaviour still needs the staging check with the
  AWS team's test listing (§8 item 7): one paid offer, one free trial, and
  one $0 private offer.
- Handle theft gives the same exposure as the link step: a thief could spend
  the exemption for their own identity. The handle is a 256-bit HttpOnly
  cookie that lives 60 minutes.
- Queue fairness: verified paid buyers bypass the waitlist. That is
  intended.

#### Remaining entitlement decisions (product owner)
1. **Pay-as-you-go:** a pay-as-you-go subscription with positive usage rates
   counts as **paid** under this rule, even before any usage is billed.
   Confirm, or require a positive upfront or recurring charge instead.
2. **Signup credits:** should a paying Marketplace buyer get the Free plan's
   signup credits? They do today, as every new founder does.
3. **Trial conversion:** a free trial that converts to paid creates a new
   agreement without the trial term, which then qualifies. The buyer has to
   come back through AWS for a fresh handle. Confirm that is acceptable.

#### Files
| File | Change |
|---|---|
| `backend/alembic/versions/2026_10_16_1200-c2d8e4f1a937_aws_marketplace_registration.py` | Adds `capacity_exemption_claimed_at` to the (unmerged, undeployed) table migration, so there is no second migration. |
| `backend/app/aws_marketplace/models.py` | The column. |
| `backend/app/aws_marketplace/entitlement.py` | **New:** the Agreement API verifier. |
| `backend/app/aws_marketplace/service.py` | `exemption_candidate`, `claim_capacity_exemption`, `release_capacity_exemption`. |
| `backend/app/services/provisioning.py` | `ensure_founder_or_waitlist(..., *, capacity_exempt=False)`: skips only the capacity check. |
| `backend/app/api/v1/auth/routes.py` | `issue_session()` extracted; `/auth/session` unchanged. |
| `backend/app/api/v1/aws_marketplace/router.py` | `POST /session`. |
| `backend/app/core/config.py`, `.env.example` | `AWS_MARKETPLACE_CAPACITY_EXEMPTION=false`. |
| `frontend/src/services/auth.js`, `frontend/src/pages/guided/Login.jsx` | The frontend PR: use `/aws-marketplace/session` when signing in to finish a Marketplace link. |

#### Tests
- `tests/test_aws_marketplace_buyer_journey.py` Part 2. The former
  strict-xfail specifications now pass, plus:
  - every non-paid verdict leads to the waitlist and spends nothing;
  - a founder not created releases the claim, and so does a crash;
  - a deterministic concurrent-claim test (mutation-checked: removing the
    row lock or the "already spent" check fails it);
  - `/auth/session` ignores Marketplace state.
  - pre-merge regressions: an account committed but a failed read-back, or
    a crash after the commit, keeps the exemption spent, and a second identity
    cannot reuse the licence (mutation-checked); a raising verifier fails
    closed; the request session is idle during the AWS check; a database
    error in the candidate lookup means "no exemption".
- `tests/test_aws_marketplace_entitlement.py`: 32 tests against the real
  `marketplace-agreement` model.
- `tests/test_aws_marketplace_rls_pg.py`: claim and release as `ally_app`;
  a founder context cannot set the column.

---

## 10. Deployment sequence and rollback

How each side deploys today:
- **Backend:** `backend-deploy.yml` runs after Backend CI succeeds on
  `main`. It runs the migration job (`alembic upgrade head`; since main's PR
  #283, through `backend/scripts/run_ec2_deploy_job.sh migrate`) before the
  runtime deploy.
- **Frontend:** Vercel deploys `main` itself, usually within minutes, so
  before the backend is live.

Separate branches are prepared:
- `claude/bold-euler-yl9vft-backend`: everything under `backend/`, the CI
  test list and the retention policy;
- `claude/bold-euler-yl9vft-frontend`: everything under `frontend/`.

`claude/bold-euler-yl9vft` holds both, for reference. One PR with both
halves would have a window where
`app.goxlally.ai/aws-marketplace/register` already rewrites to a route the
API does not have yet. During it, a POST returns the API's JSON 404 and
`/aws-marketplace/link` shows its generic error. Nothing points buyers there
yet (the listing isn't configured), but it is avoidable.

**Recommended order:**
0. **Deployment owner:** set `PUBLIC_APP_URL=https://app.goxlally.ai`, or
   unset it. Leave `AWS_MARKETPLACE_PRODUCT_CODE` **unset**.
1. **Backend PR** (registration, linking, migration `c2d8e4f1a937`; inert
   while the product code is unset). Merge, then wait for the migration and
   deploy. Smoke test against the API with no real token:
   - `GET https://api.goxlally.ai/api/v1/aws-marketplace/registration` → `{"state":"none"}`;
   - an empty-token POST → 303 `?outcome=invalid`.
2. **Frontend PR** (page, Login exception, `vercel.json` rewrite, dev proxy).
   - Its Vercel preview now proxies to an API that has the routes, so run
     the §1 runbook **Phase B** in full on the preview, product code still
     unset. No AWS call is possible.
   - Merge, then repeat steps 1–2 of Phase B on `app.goxlally.ai`.
   The capacity exemption ships in these same two PRs: the endpoint in the
   backend one, the Login switch in the frontend one. The setting stays
   **off**. The frontend switch is safe either way: while the setting is
   off, `/aws-marketplace/session` behaves exactly like `/auth/session`. Do
   not merge the frontend before the backend, though, or a returning buyer's
   sign-in would hit a route that does not exist yet.
3. **With the AWS team's limited test listing:**
   - The owner sets the product code; the AWS team grants the Agreement API
     permissions (§8 item 4) and points the test listing's fulfillment URL
     here.
   - Run the buyer journey with test buyers: paid, free trial and $0 private
     offer. With the exemption still **off**, existing founders link and
     first-time buyers are waitlisted.
   - Then turn `AWS_MARKETPLACE_CAPACITY_EXEMPTION=true` **on staging** and
     confirm the verdicts in the logs ("capacity exemption entitlement
     check"): paid lets the buyer in; trial and $0 are waitlisted.
4. Only after the launch gate is open (§7a, decided) and the policy gates
   (§7, §9b) are answered: enable the exemption in production, then make the
   listing public.

Verifying the rewrite without a real token:
- An empty or fake token with the product code unset is refused before any
  AWS call. That is the whole of §1 Phases A/B.
- Once the product code is set, even a fake token reaches AWS (which answers
  InvalidToken). Do any re-verification on staging, or with the code
  temporarily unset.

**Rollback**, fastest first:
| What | How | Effect |
|---|---|---|
| Stop accepting registrations | Unset `AWS_MARKETPLACE_PRODUCT_CODE` (owner) | Every POST is refused; no AWS calls. Existing links are kept. |
| Stop the capacity exemption (if shipped) | `AWS_MARKETPLACE_CAPACITY_EXEMPTION=false` | New buyers are waitlisted as before. |
| Remove the page and rewrite | Vercel Instant Rollback, or revert the frontend PR | The POST URL falls back to the SPA catch-all. |
| Remove the backend code | Revert the backend PR | **Leave the tables in place**: they are additive, and older code never reads them. `alembic downgrade` past `c2d8e4f1a937` **refuses** (`MarketplaceLicenceDataPresent`) while `aws_marketplace_customers` holds any row, and changes nothing. It succeeds only on empty tables. Deleting licence data first needs the owner's explicit approval and an export. |
