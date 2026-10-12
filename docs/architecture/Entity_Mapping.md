# Founder Alley — What Each Part of the Database Is For

### The plain-English guide to how a founder's information moves through Ally

**GoXL Consulting Solutions Pvt. Ltd.**  
*Clarity Before Action*

CONFIDENTIAL — INTERNAL USE ONLY

Version 2 · 105 tables · written for everybody, not only engineers

| | |
| --- | --- |
| **Database version** | `5b8e2f4a7c19` |
| **Written on** | 2026-10-12 |
| **Companion document** | Database Structure — the exact fields inside every table |
| **Replaces** | Database Entity Mapping, July 2026 (47 tables) |

## Start here: what this document is for

The companion document lists every field in the database. **This one explains what it all means.** For each table it answers four questions a new joiner actually asks:

1. What is this, in one sentence?
2. Which part of Ally fills it in?
3. Which screens does it show up on?
4. What breaks if it goes wrong — what depends on it?

You do not need to be technical to read it. Where a technical term is unavoidable it is explained the first time it appears.

**One thing to know before you start: many tables show 0 rows.** The figures come from a test copy of the database that holds almost no founder data, so 58 of the 105 tables are empty in it. **A 0 does not mean a feature is unused** — chat reads 0 here and has 133 messages in a copy with real usage. Every empty table below carries a short note saying which of three reasons applies: in real use, not switched on yet, or replaced by something newer. The companion document lists them all with the real figures.

## What has changed since July 2026

- **47 tables became 105.** Whole areas of the product did not exist yet: Founder DNA, plans and goals, the vision exercise, credits and discount codes, feature switches, broadcasts, launch controls, the help assistant, and the record of what we spend on AI.
- **The question bank went from 208 questions to 7,190**, gained a fourth set for founders preparing to sell up, and gained six rules that decide who should and should not be asked each question.
- **A whole new stage was added to the journey.** Founder DNA now sits between onboarding and the diagnosis, and the diagnosis will not start until it is finished. Any description of the journey that goes straight from signing up to the diagnosis is now out of date.
- **Who can see what is no longer the same everywhere.** The last version said every table was locked down. That is no longer true, and it now differs between the three copies of the database. The section on access below says exactly what was measured and where.

## The eleven groups, and what each is for

The 105 tables fall into 11 groups. Read this first — it is the shape of the whole thing before any detail.

**Group A — The reference library** · 32 tables · 39,974 rows · 4 empty here

Everything that is loaded in before any founder signs up, and read but never changed while a diagnosis runs. This is the material the engine reasons with: the questions it can ask, the problems and causes it knows about, and the benchmarks it compares a business against.

**Group B — Signing in** · 1 table · 552 rows

Who somebody is. Handled by an outside sign-in service; we only keep the link to it, never a password.

**Group C — The founder and their profile** · 6 tables · 64 rows · 3 empty here

Who the founder is and everything they told us before any diagnosis ran. Every later stage reads from here.

**Group D — Chat with Ally** · 5 tables · 0 rows · 5 empty here

The Ally Chat conversations, the messages inside them, and the running count of how much of a founder's allowance they have used.

**Group E — Looking things up** · 3 tables · 0 rows · 3 empty here

The documents Ally can search when it needs background, broken into small pieces so a search can find the right passage rather than the whole file.

**Group F — Permission and privacy** · 7 tables · 31 rows · 6 empty here

What a founder has agreed to, when they agreed to it, and the machinery that honours it if they change their mind or ask to be deleted.

**Group G — The business around the product** · 20 tables · 3 rows · 17 empty here

Plans and payments, notifications, bookings, discount codes, feature switches and the launch controls. Everything that surrounds the product rather than sitting inside it.

**Group H — Staff tools and monitoring** · 7 tables · 640 rows · 5 empty here

Records only staff can see, and the measurements behind the admin panel. No founder can reach anything in this group.

**Group I — The diagnosis itself** · 10 tables · 1,172 rows · 2 empty here

The live diagnosis and everything it produces. This is the heart of the product: how far a diagnosis has got, every answer and its mark, the conclusions drawn, and the two reports written from them.

**Group J — What the founder does next** · 13 tables · 0 rows · 13 empty here

What happens after the report: plans, goals, tasks, reminders, daily actions and the longer-term vision work.

**Group K — Housekeeping** · 1 table · 1 row

Not information about founders or the product. One row recording which version of the structure this copy of the database is on -- the first thing to check when two copies disagree.

**Two tables hold the whole thing together.**

`founders` is the centre. Almost everything about a person points back at their row in it, and is set to be deleted along with it. That is precisely what makes "delete my account" work as a single, reliable action rather than a hunt through a hundred tables.

`sessions` is the second centre. One diagnosis is one row in it, and the answers, the conclusions and both reports all hang off that row. That is why a diagnosis can be looked at, re-run, or thrown away as one whole thing.

## The founder data lifecycle

The path a founder's data actually travels, in order. Each step names the tables it writes.

**1. Signing up** — An outside sign-in service checks who they are. We store only the link to it, never a password.

  Writes: `founders`, `revoked_tokens`

**2. Giving permission** — They accept the terms and privacy notice. Running a diagnosis needs its own separate yes, which is asked for on its own. Both are recorded, and the diagnosis checks for the second one -- if there is no record, it will not start.

  Writes: `founder_consents`, `consents`, `consent_history`

**3. Onboarding** — Four short sections build the profile: what stage they are at and how experienced they are, what they are building, what they already know about it, and where they want to get to. Which answers are required depends on their stage, and whether onboarding counts as finished is worked out from that -- never ticked by hand.

  Writes: `founders`, `founder_context`

**4. Founder DNA** — Fifteen traits settled through open-ended questions about the founder rather than the business. The diagnosis will not open until all fifteen are settled.

  Writes: `founder_dna_answers`, `founders`

  Reads: `founder_dna_questions`

**5. The diagnosis** — A diagnosis begins, with a question budget set by the founder's stage -- 14 questions at idea stage, up to 32 for an established business. Each question is chosen by the six rules about who it suits, and each answer is marked green, amber or red.

  Writes: `sessions`, `answers`, `session_context_facts`

  Reads: `questions`, `question_industry_mapping`, `founder_stages`

**6. Working out what it means** — The finished diagnosis is scored across the six areas, the business's stage is judged, the likely deeper causes are ranked, and a founder type is settled on.

  Writes: `stage_assessments`, `detected_root_causes`

  Reads: `archetypes`, `root_causes`, `root_cause_weights`, `scoring_rules`

**7. The report** — Two reports are written from the same diagnosis: the one the founder reads, and a more detailed one only staff can see.

  Writes: `founder_reports`, `internal_intelligence_reports`, `report_shares`

**8. Acting on it** — The founder turns the report into plans, goals and daily actions, and Ally suggests things against them.

  Writes: `planning_plans`, `planning_goals`, `planning_tasks`, `daily_actions`, `suggestions`

  Reads: `interventions`, `frameworks`

**9. Changing their mind, or leaving** — Asking us to stop using AI on their data switches off everything that would call an AI for them. Asking to be deleted starts a sequence: confirm by code, wait out a cooling-off period, then delete.

  Writes: `privacy_requests`, `data_deletion_requests`, `founders`

**The order is enforced, not just conventional.** Onboarding has to be finished before Founder DNA can start, and Founder DNA has to be finished before a diagnosis can start. Five separate checks sit in front of the diagnosis and it will refuse to begin unless all five pass:

1. The founder's plan includes a diagnosis
2. Onboarding is complete
3. They have given permission for a diagnosis specifically
4. They have not asked us to stop processing their data with AI
5. Founder DNA is finished

Worth knowing because it is a common surprise: four of those five can be found by reading the code, and the fifth only shows up when you actually try to start a diagnosis.

## Every table, and where it is used

All 105 tables. **Looked after by** is the part of the code that fills the table in. **Shows up on** is the screens where that information is involved — see the note at the end about what that does and does not mean.

| # | Table | Group | What it holds | Looked after by | Shows up on |
| --: | --- | --- | --- | --- | --- |
| 1 | `agent_interpretations` | A | Links something a founder says to the follow-up worth asking, and to what it might... · **0 rows: in use elsewhere** | `models` | — |
| 2 | `archetypes` | A | The founder types a diagnosis can conclude somebody is | `api/reasoning`, `models` | (server-side, feeds /app/report) |
| 3 | `behaviour_patterns` | A | Patterns in how founders behave and communicate -- how somebody is working, rather... | `api/reasoning`, `models` | (server-side, feeds /app/report) |
| 4 | `blind_spots` | A | Common things founders cannot see about their own business | `api/reasoning`, `models` | (server-side, feeds /app/report) |
| 5 | `business_dimensions` | A | An older version of the six scoring areas · **0 rows: replaced** | `models` | — |
| 6 | `chronic_state_inference` | A | Rules for telling a long-running problem apart from one bad week | `api/reports` | /app/report, /app/business-dna |
| 7 | `current_problem_questions` | A | The short set of questions in the 'what's the problem right now' flow | `api/current_problem`, `api/diagnosis`, `api/reports` +2 | /app/current-problem, /app/diagnosis, /app/thinking +5 |
| 8 | `founder_dimensions` | A | An older way of grouping scores · **0 rows: replaced** | — | — |
| 9 | `founder_dna_questions` | A | The Founder DNA questions -- the open-ended ones asked before the diagnosis begins | `api/diagnosis`, `api/founder_dna`, `api/reasoning` +2 | /app/diagnosis, /app/thinking, /app/founder-dna +5 |
| 10 | `founder_stages` | A | The eight stages a business can be at, from 'just an idea' to 'selling up' | `api/dashboard`, `api/reasoning`, `api/reports` +3 | /app/journey, (server-side, feeds /app/report), /app/report +1 |
| 11 | `frameworks` | A | Proven frameworks, labelled by stage, industry and underlying cause | `framework_usage`, `models` | /app/frameworks |
| 12 | `industries` | A | The thirty industries a founder can choose from, each with its own benchmarks | `api/diagnosis`, `models`, `repositories` | /app/diagnosis, /app/thinking |
| 13 | `industry_stage_thresholds` | A | What counts as small, medium or large revenue in each industry at each stage, in r... | `models` | — |
| 14 | `interventions` | A | Suggested actions and frameworks for each problem | `api/ally`, `api/knowledge`, `api/reasoning` +2 | /app/knowledge/:section, (server-side, feeds /app/report), /app/report +1 |
| 15 | `model_task_routing` | A | Which AI model does which job | `api/founder_dna`, `models`, `services` | /app/founder-dna, /app/founder-dna-journey |
| 16 | `notification_types` | A | The list of notifications the product is able to send | `notifications`, `services` | /app (global) |
| 17 | `problem_stage_mapping` | A | Says which problems make sense at which stage, so someone with an idea is never ma... | `models` | — |
| 18 | `problems` | A | A library of problems a founder might have | `api/diagnosis`, `api/knowledge`, `api/reasoning` +1 | /app/diagnosis, /app/thinking, /app/knowledge/:section +1 |
| 19 | `prompt_library` | A | The instructions we give the AI, kept as data so the wording can be improved witho... | `api/reasoning`, `api/reports`, `models` | (server-side, feeds /app/report), /app/report, /app/business-dna |
| 20 | `psychological_state_signals` | A | The signs that tell us how a founder is coping | `api/reasoning` | (server-side, feeds /app/report) |
| 21 | `question_industry_mapping` | A | Says which questions belong to which industry and stage | `api/diagnosis` | /app/diagnosis, /app/thinking |
| 22 | `question_tag_mapping` | A | Joins questions to their labels | `models` | — |
| 23 | `question_tags` | A | Short labels used to group questions | `models` | — |
| 24 | `questions` | A | Every question the diagnosis can ask | `api/admin`, `api/current_problem`, `api/diagnosis` +6 | /admin/*, /app/current-problem, /app/diagnosis +10 |
| 25 | `readiness_pillars` | A | The six areas we score a business on | `api/reasoning`, `api/reports`, `models` +1 | (server-side, feeds /app/report), /app/report, /app/business-dna |
| 26 | `root_cause_weights` | A | How likely each deeper reason is at each stage | `api/knowledge`, `api/reasoning`, `models` | /app/knowledge/:section, (server-side, feeds /app/report) |
| 27 | `root_causes` | A | A library of the deeper reasons behind those problems -- the cause under the symptom | `api/ally`, `api/diagnosis`, `api/knowledge` +2 | /app/diagnosis, /app/thinking, /app/knowledge/:section +1 |
| 28 | `scoring_rules` | A | The numbers used when marking answers -- cut-offs, weights, multipliers | `api/reasoning`, `api/reports`, `models` | (server-side, feeds /app/report), /app/report, /app/business-dna |
| 29 | `session_state_bands` | A | The overall verdicts a finished diagnosis can land in, and the caution each one ca... | `api/reasoning`, `api/reports` | (server-side, feeds /app/report), /app/report, /app/business-dna |
| 30 | `stage_diagnosis_logic` | A | Extra rules that apply only at particular stages | `api/reasoning`, `models` | (server-side, feeds /app/report) |
| 31 | `support_bot_answers` | A | The answers the help assistant gives founders | — | — |
| 32 | `visual_question_bank` | A | Picture-based questions · **0 rows: not live yet** | `models` | — |
| 33 | `revoked_tokens` | B | Sign-ins that have been cancelled | `core`, `models` | — |
| 34 | `founder_context` | C | Background about a founder's circumstances -- where they are, what support they ha... · **0 rows: not live yet** | `models`, `privacy`, `quotes` +1 | /app/profile, /privacy, /admin/privacy +1 |
| 35 | `founder_dimension_profile` | C | Scores from the older grouping method · **0 rows: replaced** | — | — |
| 36 | `founder_memory` | C | Things Ally has learned about a founder and should still know next time they talk | `api/ally`, `models`, `privacy` | /app/profile, /privacy, /admin/privacy |
| 37 | `founder_memory_events` | C | A history of how that memory changed, so any remembered fact can be traced back to... | `api/ally`, `models`, `privacy` | /app/profile, /privacy, /admin/privacy |
| 38 | `founder_settings` | C | A founder's own preferences in the app · **0 rows: in use elsewhere** | `privacy`, `settings` | /app/profile, /privacy, /admin/privacy |
| 39 | `founders` | C | The founder | `api/admin`, `api/current_problem`, `api/dashboard` +19 | /admin/*, /app/current-problem, /app/journey +18 |
| 40 | `conversations` | D | One chat with Ally -- the thread itself, plus how much of the founder's allowance ... · **0 rows: in use elsewhere** | `api/dashboard`, `achievements`, `admin` +4 | /app/journey, /app/achievements, /admin/* +4 |
| 41 | `daily_token_usage` | D | Daily totals of AI usage, used for working out what it costs us · **0 rows: in use elsewhere** | `admin`, `plans` | /admin/*, /app/plan, /app/billing |
| 42 | `file_uploads` | D | Files a founder has attached, and whether we have finished reading them · **0 rows: in use elsewhere** | `ai_chat`, `models` | /app/ally-chat |
| 43 | `messages` | D | Every individual message in a chat, from the founder and from Ally · **0 rows: in use elsewhere** | `admin`, `ai_chat`, `models` +1 | /admin/*, /app/ally-chat, /app/profile +2 |
| 44 | `user_token_usage` | D | How much chat a founder has used each day · **0 rows: not live yet** | `models`, `privacy` | /app/profile, /privacy, /admin/privacy |
| 45 | `rag_chunks` | E | Those same documents cut into small pieces · **0 rows: in use elsewhere** | `api/ally`, `models` | — |
| 46 | `rag_documents` | E | The documents Ally is able to look things up in · **0 rows: in use elsewhere** | `api/ally`, `models` | — |
| 47 | `rag_retrieval_log` | E | What was looked up and what came back, kept so the search can be improved · **0 rows: not live yet** | `models` | — |
| 48 | `audit_logs` | F | A permanent record of actions taken on founder data · **0 rows: in use elsewhere** | `models`, `services` | — |
| 49 | `consent_history` | F | Every change to those agreements, never deleted · **0 rows: in use elsewhere** | `models` | — |
| 50 | `consents` | F | What a founder has agreed to right now · **0 rows: in use elsewhere** | `api/consents`, `consents`, `core` +1 | /guided/welcome, /app/profile |
| 51 | `cookie_preferences` | F | Cookie choices · **0 rows: not live yet** | `api/consents`, `admin`, `models` | /guided/welcome, /app/profile, /admin/* |
| 52 | `data_deletion_requests` | F | Requests to delete an account, and where each one is: waiting for a code, inside i... · **0 rows: not live yet** | `models`, `notifications` | /app (global) |
| 53 | `founder_consents` | F | The permission records the diagnosis actually checks before it will start: terms, ... | `admin`, `consents`, `privacy` | /admin/*, /guided/welcome, /app/profile +2 |
| 54 | `privacy_requests` | F | Requests from founders to see, correct or export their data, and how far each one ... · **0 rows: in use elsewhere** | `admin`, `models`, `privacy` +1 | /admin/*, /app/profile, /privacy +1 |
| 55 | `broadcast_reads` | G | Who has read which broadcast · **0 rows: not live yet** | `admin` | /admin/* |
| 56 | `broadcasts` | G | Messages sent to many founders at once · **0 rows: not live yet** | `admin` | /admin/* |
| 57 | `calendar_connections` | G | Outside calendars a founder has connected to Ally · **0 rows: not live yet** | `calendar_sync`, `notifications` | /app/discovery-call, /app (global) |
| 58 | `coupon_redemptions` | G | Who used which discount code, and when · **0 rows: not live yet** | `coupons` | /app/billing, /admin/coupons |
| 59 | `coupons` | G | Discount codes and the rules attached to them · **0 rows: not live yet** | `coupons` | /app/billing, /admin/coupons |
| 60 | `credit_transactions` | G | A running list of every credit added, spent or adjusted · **0 rows: in use elsewhere** | `admin`, `credits` | /admin/*, /app/billing, /admin/users/:id |
| 61 | `direct_signup_capacity` | G | How many sign-up places are still free | `api/waitlist`, `models`, `services` | /, /admin/waitlist |
| 62 | `discovery_calls` | G | Booked calls, their time slots and their status · **0 rows: in use elsewhere** | `api/admin`, `api/dashboard`, `api/discovery` +4 | /admin/*, /app/journey, /app/discovery-call +3 |
| 63 | `feature_flag_overrides` | G | The same switches, set differently for one founder · **0 rows: not live yet** | `admin` | /admin/* |
| 64 | `feature_flags` | G | Switches that turn features on and off for everybody at once · **0 rows: in use elsewhere** | `admin` | /admin/* |
| 65 | `gateway_plans` | G | The payment provider's own plan records, matched to ours · **0 rows: not live yet** | `payments` | /app/billing |
| 66 | `launch_state` | G | Where the public launch has got to -- armed, counting down, launched or stopped --... | `launch`, `models` | /, /admin/launch |
| 67 | `notifications` | G | Notifications waiting for, or already sent to, a founder · **0 rows: in use elsewhere** | `models`, `notifications`, `privacy` +2 | /app (global), /app/profile, /privacy +1 |
| 68 | `payments` | G | Payment attempts, and whether each one worked · **0 rows: not live yet** | `core`, `models`, `payments` +1 | /app/billing |
| 69 | `plan_call_usage` | G | Calls used up against a plan's allowance · **0 rows: in use elsewhere** | `plans` | /app/plan, /app/billing |
| 70 | `report_shares` | G | Secret links that let a founder show their report to somebody who does not have an... · **0 rows: in use elsewhere** | `api/reasoning`, `api/reports`, `models` | (server-side, feeds /app/report), /app/report, /app/business-dna |
| 71 | `subscriptions` | G | A founder's plan and where its billing stands · **0 rows: not live yet** | `api/plans`, `admin`, `models` +2 | /app/plan, /app/billing, /admin/* +1 |
| 72 | `unbilled_usage` | G | Usage that has happened but has not been charged for yet · **0 rows: not live yet** | `admin`, `plans` | /admin/*, /app/plan, /app/billing |
| 73 | `waitlist_registrations` | G | People on the waiting list, and whether they have been approved | `api/admin`, `models`, `services` | /admin/* |
| 74 | `waitlist_slot_openings` | G | Batches of waiting-list places opened up by an admin · **0 rows: not live yet** | `models`, `services` | — |
| 75 | `admin_audit_log` | H | A permanent record of what staff did in the admin panel · **0 rows: in use elsewhere** | `admin` | /admin/* |
| 76 | `admin_notes` | H | Staff notes about a founder · **0 rows: not live yet** | `models` | — |
| 77 | `analytics_events` | H | Records of how the product is being used · **0 rows: not live yet** | `models` | — |
| 78 | `founder_feedback` | H | Feedback a founder sent us, and what they were looking at when they sent it · **0 rows: in use elsewhere** | `api/feedback`, `admin`, `eval` +2 | /app/feedback, /admin/*, (offline, no screen) +3 |
| 79 | `llm_call_log` | H | Every request we make to an AI model: which job it was for, which model answered, ... | `admin`, `ai_chat`, `models` +1 | /admin/*, /app/ally-chat |
| 80 | `support_bot_misses` | H | Questions the help assistant could not answer, so the missing answers can be written · **0 rows: not live yet** | `api/admin` | /admin/* |
| 81 | `webhook_logs` | H | Messages sent to us by outside services, and what we did with each one | `api/webhooks`, `models` | (inbound, no screen) |
| 82 | `answers` | I | Every answer a founder gave, marked green, amber or red, together with the reasoni... | `api/current_problem`, `api/diagnosis`, `api/founder_dna` +5 | /app/current-problem, /app/diagnosis, /app/thinking +10 |
| 83 | `current_problem_answers` | I | Answers from the 'what's the problem right now' flow | `api/current_problem`, `api/diagnosis`, `api/reports` +2 | /app/current-problem, /app/diagnosis, /app/thinking +5 |
| 84 | `detected_root_causes` | I | The final ranked list of deeper causes for one diagnosis | `api/diagnosis`, `api/reports`, `eval` +2 | /app/diagnosis, /app/thinking, /app/report +5 |
| 85 | `founder_dna_answers` | I | Answers to the Founder DNA questions | `api/diagnosis`, `api/founder_dna`, `api/reasoning` +2 | /app/diagnosis, /app/thinking, /app/founder-dna +5 |
| 86 | `founder_reports` | I | The report the founder reads: scores, verdicts, the written explanation, and the a... | `api/dashboard`, `api/feedback`, `api/reasoning` +7 | /app/journey, /app/feedback, (server-side, feeds /app/report) +8 |
| 87 | `founder_visual_choices` | I | Answers to picture-based questions · **0 rows: not live yet** | `models` | — |
| 88 | `internal_intelligence_reports` | I | A second report on the same diagnosis, for staff only | `models` | — |
| 89 | `session_context_facts` | I | Things learned during this one diagnosis only -- for example, that a question abou... · **0 rows: normal** | — | — |
| 90 | `sessions` | I | One diagnosis | `api/dashboard`, `api/diagnosis`, `api/feedback` +6 | /app/journey, /app/diagnosis, /app/thinking +9 |
| 91 | `stage_assessments` | I | What stage we judged the business to be at | `api/dashboard`, `models`, `privacy` | /app/journey, /app/profile, /privacy +1 |
| 92 | `achievements` | J | Milestones a founder has unlocked · **0 rows: not live yet** | `achievements` | /app/achievements |
| 93 | `daily_actions` | J | The 'plan your day' list -- what a founder means to do today, and whether it got done · **0 rows: not live yet** | `api/dashboard`, `models` | /app/journey |
| 94 | `founder_daily_quotes` | J | The two lines chosen for each founder each night · **0 rows: not live yet** | `quotes` | /app/journey |
| 95 | `founder_goals` | J | Goals a founder set outside of a formal plan · **0 rows: not live yet** | `founder_goals` | /app/goals |
| 96 | `framework_usage` | J | Which frameworks a founder has already used, so better ones can be suggested next ... · **0 rows: not live yet** | `framework_usage` | /app/frameworks |
| 97 | `planning_goals` | J | Goals inside a plan · **0 rows: in use elsewhere** | `notifications`, `planning`, `privacy` | /app (global), /app/next-steps, /app/goals +3 |
| 98 | `planning_plans` | J | A plan a founder is working through · **0 rows: in use elsewhere** | `planning`, `privacy` | /app/next-steps, /app/goals, /app/profile +2 |
| 99 | `planning_reminders` | J | Reminders attached to a task · **0 rows: not live yet** | `planning` | /app/next-steps, /app/goals |
| 100 | `planning_tasks` | J | Tasks under a goal, with their status and due dates · **0 rows: in use elsewhere** | `notifications`, `planning`, `privacy` | /app (global), /app/next-steps, /app/goals +3 |
| 101 | `suggestion_feedback` | J | Whether a suggestion was useful, used to make later ones better · **0 rows: in use elsewhere** | `ai_chat`, `models` | /app/ally-chat |
| 102 | `suggestions` | J | Suggestions made to a founder, each with the reason behind it · **0 rows: in use elsewhere** | `ai_chat`, `models`, `notifications` | /app/ally-chat, /app (global) |
| 103 | `vision_summary` | J | The finished result of that exercise, pulled together · **0 rows: not live yet** | `vision` | /app/vision |
| 104 | `vision_territories` | J | The separate parts of the Vision exercise · **0 rows: not live yet** | `vision` | /app/vision |
| 105 | `alembic_version` | K | A single row saying which version of the database structure this copy is on | — | — |

---

## Group A — The reference library

Everything that is loaded in before any founder signs up, and read but never changed while a diagnosis runs. This is the material the engine reasons with: the questions it can ask, the problems and causes it knows about, and the benchmarks it compares a business against.

### 1. `agent_interpretations`

Links something a founder says to the follow-up worth asking, and to what it might really mean.

| | |
| --- | --- |
| Rows in this copy | 0 — in real use; empty only in this copy (live copy holds 31) |
| Fields | 11 |
| Protective code layer | yes (`AgentInterpretations`) |
| Used by | `models` |
| Shows up on | — no screen; used behind the scenes — |
| Needs these to exist | — nothing — |
| These need it | — nothing — |

### 2. `archetypes`

The founder types a diagnosis can conclude somebody is.

| | |
| --- | --- |
| Rows in this copy | 8 |
| Fields | 13 |
| Protective code layer | yes (`Archetypes`) |
| Used by | `api/reasoning`, `models` |
| Shows up on | (server-side, feeds /app/report) |
| Needs these to exist | — nothing — |
| These need it | — nothing — |

### 3. `behaviour_patterns`

Patterns in how founders behave and communicate -- how somebody is working, rather than what they are working on.

| | |
| --- | --- |
| Rows in this copy | 27 |
| Fields | 16 |
| Protective code layer | yes (`BehaviourPatterns`) |
| Used by | `api/reasoning`, `models` |
| Shows up on | (server-side, feeds /app/report) |
| Needs these to exist | — nothing — |
| These need it | — nothing — |

### 4. `blind_spots`

Common things founders cannot see about their own business.

| | |
| --- | --- |
| Rows in this copy | 20 |
| Fields | 11 |
| Protective code layer | yes (`BlindSpots`) |
| Used by | `api/reasoning`, `models` |
| Shows up on | (server-side, feeds /app/report) |
| Needs these to exist | — nothing — |
| These need it | — nothing — |

### 5. `business_dimensions`

An older version of the six scoring areas. Replaced by readiness_pillars, and now empty.

| | |
| --- | --- |
| Rows in this copy | 0 — replaced by something newer |
| Fields | 8 |
| Protective code layer | yes (`BusinessDimensions`) |
| Used by | `models` |
| Shows up on | — no screen; used behind the scenes — |
| Needs these to exist | — nothing — |
| These need it | — nothing — |

### 6. `chronic_state_inference`

Rules for telling a long-running problem apart from one bad week.

| | |
| --- | --- |
| Rows in this copy | 5 |
| Fields | 8 |
| Protective code layer | **none — reached by direct database commands** |
| Used by | `api/reports` |
| Shows up on | /app/report, /app/business-dna |
| Needs these to exist | — nothing — |
| These need it | — nothing — |

### 7. `current_problem_questions`

The short set of questions in the 'what's the problem right now' flow.

| | |
| --- | --- |
| Rows in this copy | 12 |
| Fields | 7 |
| Protective code layer | yes (`CurrentProblemQuestions`) |
| Used by | `api/current_problem`, `api/diagnosis`, `api/reports`, `models`, `privacy` |
| Shows up on | /app/current-problem, /app/diagnosis, /app/thinking, /app/report, /app/business-dna, /app/profile, /privacy, /admin/privacy |
| Needs these to exist | — nothing — |
| These need it | `current_problem_answers` |

### 8. `founder_dimensions`

An older way of grouping scores. Replaced, and now empty. Kept so nothing that still points at it breaks.

| | |
| --- | --- |
| Rows in this copy | 0 — replaced by something newer |
| Fields | 10 |
| Protective code layer | **none — reached by direct database commands** |
| Used by | — no reference found — |
| Shows up on | — no screen; used behind the scenes — |
| Needs these to exist | — nothing — |
| These need it | `founder_dimension_profile`, `visual_question_bank` |

### 9. `founder_dna_questions`

The Founder DNA questions -- the open-ended ones asked before the diagnosis begins.

| | |
| --- | --- |
| Rows in this copy | 67 |
| Fields | 14 |
| Protective code layer | yes (`FounderDnaQuestions`) |
| Used by | `api/diagnosis`, `api/founder_dna`, `api/reasoning`, `models`, `privacy` |
| Shows up on | /app/diagnosis, /app/thinking, /app/founder-dna, /app/founder-dna-journey, (server-side, feeds /app/report), /app/profile, /privacy, /admin/privacy |
| Needs these to exist | — nothing — |
| These need it | `founder_dna_answers` |

### 10. `founder_stages`

The eight stages a business can be at, from 'just an idea' to 'selling up'. Each stage records what is normal at that point and how many questions a diagnosis should ask.

| | |
| --- | --- |
| Rows in this copy | 8 |
| Fields | 14 |
| Protective code layer | yes (`FounderStages`) |
| Used by | `api/dashboard`, `api/reasoning`, `api/reports`, `models`, `quotes`, `repositories` |
| Shows up on | /app/journey, (server-side, feeds /app/report), /app/report, /app/business-dna |
| Needs these to exist | — nothing — |
| These need it | `founders`, `industry_stage_thresholds`, `problem_stage_mapping`, `root_cause_weights`, `sessions`, `stage_assessments` |

### 11. `frameworks`

Proven frameworks, labelled by stage, industry and underlying cause.

| | |
| --- | --- |
| Rows in this copy | 83 |
| Fields | 15 |
| Protective code layer | yes (`Frameworks`) |
| Used by | `framework_usage`, `models` |
| Shows up on | /app/frameworks |
| Needs these to exist | — nothing — |
| These need it | — nothing — |

### 12. `industries`

The thirty industries a founder can choose from, each with its own benchmarks.

| | |
| --- | --- |
| Rows in this copy | 30 |
| Fields | 18 |
| Protective code layer | yes (`Industries`) |
| Used by | `api/diagnosis`, `models`, `repositories` |
| Shows up on | /app/diagnosis, /app/thinking |
| Needs these to exist | — nothing — |
| These need it | `founders`, `industry_stage_thresholds`, `question_industry_mapping`, `sessions` |

### 13. `industry_stage_thresholds`

What counts as small, medium or large revenue in each industry at each stage, in rupees. Early traction in textiles is not the same figure as in software.

| | |
| --- | --- |
| Rows in this copy | 32 |
| Fields | 6 |
| Protective code layer | yes (`IndustryStageThresholds`) |
| Used by | `models` |
| Shows up on | — no screen; used behind the scenes — |
| Needs these to exist | `founder_stages`, `industries` |
| These need it | — nothing — |

### 14. `interventions`

Suggested actions and frameworks for each problem. The report's recommendations are built from these.

| | |
| --- | --- |
| Rows in this copy | 2,051 |
| Fields | 15 |
| Protective code layer | yes (`Interventions`) |
| Used by | `api/ally`, `api/knowledge`, `api/reasoning`, `api/reports`, `models` |
| Shows up on | /app/knowledge/:section, (server-side, feeds /app/report), /app/report, /app/business-dna |
| Needs these to exist | `problems` |
| These need it | `daily_actions`, `founder_feedback` |

### 15. `model_task_routing`

Which AI model does which job. Switching a model means editing a row here, not releasing code.

| | |
| --- | --- |
| Rows in this copy | 12 |
| Fields | 6 |
| Protective code layer | yes (`ModelTaskRouting`) |
| Used by | `api/founder_dna`, `models`, `services` |
| Shows up on | /app/founder-dna, /app/founder-dna-journey |
| Needs these to exist | — nothing — |
| These need it | — nothing — |

### 16. `notification_types`

The list of notifications the product is able to send.

| | |
| --- | --- |
| Rows in this copy | 48 |
| Fields | 6 |
| Protective code layer | **none — reached by direct database commands** |
| Used by | `notifications`, `services` |
| Shows up on | /app (global) |
| Needs these to exist | — nothing — |
| These need it | `notifications` |

### 17. `problem_stage_mapping`

Says which problems make sense at which stage, so someone with an idea is never matched to a problem only a large company could have.

| | |
| --- | --- |
| Rows in this copy | 553 |
| Fields | 5 |
| Protective code layer | yes (`ProblemStageMapping`) |
| Used by | `models` |
| Shows up on | — no screen; used behind the scenes — |
| Needs these to exist | `founder_stages`, `problems` |
| These need it | — nothing — |

### 18. `problems`

A library of problems a founder might have. One row per problem.

| | |
| --- | --- |
| Rows in this copy | 1,039 |
| Fields | 20 |
| Protective code layer | yes (`Problems`) |
| Used by | `api/diagnosis`, `api/knowledge`, `api/reasoning`, `models` |
| Shows up on | /app/diagnosis, /app/thinking, /app/knowledge/:section, (server-side, feeds /app/report) |
| Needs these to exist | `readiness_pillars` |
| These need it | `interventions`, `problem_stage_mapping`, `questions`, `root_causes` |

### 19. `prompt_library`

The instructions we give the AI, kept as data so the wording can be improved without a code release.

| | |
| --- | --- |
| Rows in this copy | 7 |
| Fields | 10 |
| Protective code layer | yes (`PromptLibrary`) |
| Used by | `api/reasoning`, `api/reports`, `models` |
| Shows up on | (server-side, feeds /app/report), /app/report, /app/business-dna |
| Needs these to exist | — nothing — |
| These need it | — nothing — |

### 20. `psychological_state_signals`

The signs that tell us how a founder is coping. The report is only allowed to mention stress or burnout when one of these is actually present.

| | |
| --- | --- |
| Rows in this copy | 20 |
| Fields | 12 |
| Protective code layer | **none — reached by direct database commands** |
| Used by | `api/reasoning` |
| Shows up on | (server-side, feeds /app/report) |
| Needs these to exist | — nothing — |
| These need it | — nothing — |

### 21. `question_industry_mapping`

Says which questions belong to which industry and stage. A question with no row here is asked of everybody.

| | |
| --- | --- |
| Rows in this copy | 3,630 |
| Fields | 7 |
| Protective code layer | **none — reached by direct database commands** |
| Used by | `api/diagnosis` |
| Shows up on | /app/diagnosis, /app/thinking |
| Needs these to exist | `industries`, `questions` |
| These need it | — nothing — |

### 22. `question_tag_mapping`

Joins questions to their labels. One question can carry several.

| | |
| --- | --- |
| Rows in this copy | 3,506 |
| Fields | 3 |
| Protective code layer | yes (`QuestionTagMapping`) |
| Used by | `models` |
| Shows up on | — no screen; used behind the scenes — |
| Needs these to exist | `question_tags`, `questions` |
| These need it | — nothing — |

### 23. `question_tags`

Short labels used to group questions.

| | |
| --- | --- |
| Rows in this copy | 88 |
| Fields | 5 |
| Protective code layer | yes (`QuestionTags`) |
| Used by | `models` |
| Shows up on | — no screen; used behind the scenes — |
| Needs these to exist | — nothing — |
| These need it | `question_tag_mapping` |

### 24. `questions`

Every question the diagnosis can ask. Each row holds the question itself, which of the six areas it scores, which stage it suits, and the rules about who should and should not be asked it.

| | |
| --- | --- |
| Rows in this copy | 7,190 |
| Fields | 26 |
| Protective code layer | yes (`Questions`) |
| Used by | `api/admin`, `api/current_problem`, `api/diagnosis`, `api/founder_dna`, `api/reasoning`, `api/reports`, `models`, `privacy`, `support_bot` |
| Shows up on | /admin/*, /app/current-problem, /app/diagnosis, /app/thinking, /app/founder-dna, /app/founder-dna-journey, (server-side, feeds /app/report), /app/report, /app/business-dna, /app/profile, /privacy, /admin/privacy, /app/help |
| Needs these to exist | `problems`, `questions`, `root_causes` |
| These need it | `answers`, `question_industry_mapping`, `question_tag_mapping`, `questions`, `sessions` |

**The fields worth understanding**

- `question_code` — The question's permanent name, such as IVA-061. Always use this to refer to a question, never the id number -- the id numbers are different in each copy of the database, but the code is the same everywhere.
- `category` — Which of the six scoring areas this question counts towards.
- `primary_stage_group` — Which set of questions this belongs to: idea stage, building stage, growing stage, or selling up. The selling-up set is extra rather than separate -- a founder preparing to sell gets those questions as well as the growing-stage ones.
- `difficulty_level` — How hard the question is to answer. Used to decide what order to ask things in.
- `priority` — How important this question is within its area.
- `is_distress_tagged` — Marks a question that is genuinely asking how the founder is coping. The report may only say somebody is stressed or burnt out on the strength of a question marked here -- not on an ordinary business question that happens to sound bleak.
- `red_flag_pattern` — What a worrying answer looks like.
- `green_flag_pattern` — What a healthy answer looks like.
- `follow_up_question_id` — Which question to ask next if this one strikes a nerve.
- `industry_relevance` — Which industries this question suits. A value of "all" means everybody.
- `min_team_size` — The smallest team this question makes sense for. Empty means no limit, which is the permissive setting -- we only hold a question back when we know it would not apply.
- `max_team_size` — The largest team this question makes sense for. Used for questions written specifically for a founder who has not hired anybody yet. Empty means no limit.
- `requires_trading` — Marks a question that assumes the founder has already sold something. Held back from founders who have not yet made a sale.
- `requires_operating_role` — Marks a question that assumes the founder runs the business day to day, rather than selling something to businesses like it. This is what separates somebody running a clinic from somebody selling software to clinics.
- `requires_multiple_locations` — Marks a question that assumes more than one site or branch.
- `embedding` — A numerical fingerprint of the question's wording, used to find similar questions.

### 25. `readiness_pillars`

The six areas we score a business on. Their weights add up to 100, so together they produce the overall Business Health Score.

| | |
| --- | --- |
| Rows in this copy | 6 |
| Fields | 12 |
| Protective code layer | yes (`ReadinessPillars`) |
| Used by | `api/reasoning`, `api/reports`, `models`, `repositories` |
| Shows up on | (server-side, feeds /app/report), /app/report, /app/business-dna |
| Needs these to exist | — nothing — |
| These need it | `problems` |

### 26. `root_cause_weights`

How likely each deeper reason is at each stage. The same cause can be common early on and rare later, and this is where that difference is kept.

| | |
| --- | --- |
| Rows in this copy | 16,256 |
| Fields | 5 |
| Protective code layer | yes (`RootCauseWeights`) |
| Used by | `api/knowledge`, `api/reasoning`, `models` |
| Shows up on | /app/knowledge/:section, (server-side, feeds /app/report) |
| Needs these to exist | `founder_stages`, `root_causes` |
| These need it | — nothing — |

### 27. `root_causes`

A library of the deeper reasons behind those problems -- the cause under the symptom.

| | |
| --- | --- |
| Rows in this copy | 4,922 |
| Fields | 16 |
| Protective code layer | yes (`RootCauses`) |
| Used by | `api/ally`, `api/diagnosis`, `api/knowledge`, `api/reasoning`, `models` |
| Shows up on | /app/diagnosis, /app/thinking, /app/knowledge/:section, (server-side, feeds /app/report) |
| Needs these to exist | `problems` |
| These need it | `answers`, `detected_root_causes`, `questions`, `root_cause_weights` |

### 28. `scoring_rules`

The numbers used when marking answers -- cut-offs, weights, multipliers. Kept as data so they can be adjusted without a code release.

| | |
| --- | --- |
| Rows in this copy | 47 |
| Fields | 9 |
| Protective code layer | yes (`ScoringRules`) |
| Used by | `api/reasoning`, `api/reports`, `models` |
| Shows up on | (server-side, feeds /app/report), /app/report, /app/business-dna |
| Needs these to exist | — nothing — |
| These need it | — nothing — |

### 29. `session_state_bands`

The overall verdicts a finished diagnosis can land in, and the caution each one carries into the report.

| | |
| --- | --- |
| Rows in this copy | 4 |
| Fields | 10 |
| Protective code layer | **none — reached by direct database commands** |
| Used by | `api/reasoning`, `api/reports` |
| Shows up on | (server-side, feeds /app/report), /app/report, /app/business-dna |
| Needs these to exist | — nothing — |
| These need it | — nothing — |

### 30. `stage_diagnosis_logic`

Extra rules that apply only at particular stages.

| | |
| --- | --- |
| Rows in this copy | 3 |
| Fields | 9 |
| Protective code layer | yes (`StageDiagnosisLogic`) |
| Used by | `api/reasoning`, `models` |
| Shows up on | (server-side, feeds /app/report) |
| Needs these to exist | — nothing — |
| These need it | — nothing — |

### 31. `support_bot_answers`

The answers the help assistant gives founders. Edited here, so help text can be improved without a code release.

| | |
| --- | --- |
| Rows in this copy | 300 |
| Fields | 18 |
| Protective code layer | **none — reached by direct database commands** |
| Used by | — no reference found — |
| Shows up on | — no screen; used behind the scenes — |
| Needs these to exist | — nothing — |
| These need it | — nothing — |

### 32. `visual_question_bank`

Picture-based questions. Built, but not in use yet.

| | |
| --- | --- |
| Rows in this copy | 0 — feature not switched on yet |
| Fields | 14 |
| Protective code layer | yes (`VisualQuestionBank`) |
| Used by | `models` |
| Shows up on | — no screen; used behind the scenes — |
| Needs these to exist | `founder_dimensions` |
| These need it | `founder_visual_choices` |

---

## Group B — Signing in

Who somebody is. Handled by an outside sign-in service; we only keep the link to it, never a password.

### 33. `revoked_tokens`

Sign-ins that have been cancelled. Checking this list is what stops an old sign-in being reused after somebody logs out.

| | |
| --- | --- |
| Rows in this copy | 552 |
| Fields | 3 |
| Protective code layer | yes (`RevokedTokenRow`) |
| Used by | `core`, `models` |
| Shows up on | — no screen; used behind the scenes — |
| Needs these to exist | — nothing — |
| These need it | — nothing — |

---

## Group C — The founder and their profile

Who the founder is and everything they told us before any diagnosis ran. Every later stage reads from here.

### 34. `founder_context`

Background about a founder's circumstances -- where they are, what support they have around them -- rather than about the business.

| | |
| --- | --- |
| Rows in this copy | 0 — feature not switched on yet |
| Fields | 11 |
| Protective code layer | yes (`FounderContext`) |
| Used by | `models`, `privacy`, `quotes`, `repositories` |
| Shows up on | /app/profile, /privacy, /admin/privacy, /app/journey |
| Needs these to exist | `founders` |
| These need it | — nothing — |

### 35. `founder_dimension_profile`

Scores from the older grouping method. Replaced, and now empty.

| | |
| --- | --- |
| Rows in this copy | 0 — replaced by something newer |
| Fields | 10 |
| Protective code layer | **none — reached by direct database commands** |
| Used by | — no reference found — |
| Shows up on | — no screen; used behind the scenes — |
| Needs these to exist | `founder_dimensions`, `founders` |
| These need it | — nothing — |

### 36. `founder_memory`

Things Ally has learned about a founder and should still know next time they talk.

| | |
| --- | --- |
| Rows in this copy | 15 |
| Fields | 18 |
| Protective code layer | yes (`FounderMemory`) |
| Used by | `api/ally`, `models`, `privacy` |
| Shows up on | /app/profile, /privacy, /admin/privacy |
| Needs these to exist | `founders` |
| These need it | — nothing — |

### 37. `founder_memory_events`

A history of how that memory changed, so any remembered fact can be traced back to where it came from.

| | |
| --- | --- |
| Rows in this copy | 15 |
| Fields | 9 |
| Protective code layer | yes (`FounderMemoryEvent`) |
| Used by | `api/ally`, `models`, `privacy` |
| Shows up on | /app/profile, /privacy, /admin/privacy |
| Needs these to exist | `founders` |
| These need it | — nothing — |

### 38. `founder_settings`

A founder's own preferences in the app.

| | |
| --- | --- |
| Rows in this copy | 0 — in real use; empty only in this copy (live copy holds 3) |
| Fields | 10 |
| Protective code layer | **none — reached by direct database commands** |
| Used by | `privacy`, `settings` |
| Shows up on | /app/profile, /privacy, /admin/privacy |
| Needs these to exist | `founders` |
| These need it | — nothing — |

### 39. `founders`

The founder. One row per person who signs up, holding their details, everything they told us during onboarding, their plan, and markers for which parts of the journey they have finished. The widest table we have, at 69 columns.

| | |
| --- | --- |
| Rows in this copy | 34 |
| Fields | 69 |
| Protective code layer | yes (`Founders`) |
| Used by | `api/admin`, `api/current_problem`, `api/dashboard`, `api/diagnosis`, `api/founder_dna`, `api/plans`, `api/reports`, `admin`, `core`, `coupons`, `credits`, `emails`, `learning`, `models`, `notifications`, `payments`, `planning`, `plans`, `privacy`, `quotes`, `services`, `support_bot` |
| Shows up on | /admin/*, /app/current-problem, /app/journey, /app/diagnosis, /app/thinking, /app/founder-dna, /app/founder-dna-journey, /app/plan, /app/billing, /app/report, /app/business-dna, /admin/coupons, /admin/users/:id, (background, no screen), /app (global), /app/next-steps, /app/goals, /app/profile, /privacy, /admin/privacy, /app/help |
| Needs these to exist | `founder_stages`, `industries` |
| These need it | `achievements`, `admin_notes`, `analytics_events`, `answers`, `audit_logs`, `broadcast_reads`, `calendar_connections`, `consent_history`, `consents`, `conversations`, `cookie_preferences`, `coupon_redemptions`, `credit_transactions`, `current_problem_answers`, `daily_actions`, `daily_token_usage`, `data_deletion_requests`, `detected_root_causes`, `discovery_calls`, `feature_flag_overrides`, `file_uploads`, `founder_consents`, `founder_context`, `founder_daily_quotes`, `founder_dimension_profile`, `founder_dna_answers`, `founder_feedback`, `founder_goals`, `founder_memory`, `founder_memory_events`, `founder_reports`, `founder_settings`, `founder_visual_choices`, `framework_usage`, `internal_intelligence_reports`, `messages`, `notifications`, `payments`, `plan_call_usage`, `planning_plans`, `privacy_requests`, `rag_retrieval_log`, `report_shares`, `sessions`, `stage_assessments`, `subscriptions`, `suggestion_feedback`, `suggestions`, `support_bot_misses`, `user_token_usage`, `vision_summary`, `vision_territories`, `webhook_logs` |

**The fields worth understanding**

- `user_id` — Links this founder to their sign-in. We never store a password ourselves.
- `stage_id` — Which stage the founder is at. This decides which set of questions their diagnosis draws from.
- `team_size` — Team size, as a band rather than an exact number. Deliberately not required to finish onboarding: everybody who signed up before we started asking has this empty, and anything reading it has to cope with 'we don't know' anyway.
- `current_revenue` — Monthly revenue, as a band. Only asked of founders far enough along to have any -- somebody still testing an idea has none to report, so we stop asking and stop requiring it.
- `product_description` — What the founder says the business is, in their own words. The system reads this to work out whether they run the business or supply it.
- `founder_reality_signals` — The five yes/no answers about the founder themselves.
- `business_reality_signals` — The five yes/no answers about the business. Only asked once there is a business -- there is nothing to assess at idea stage.
- `invisible_gaps` — Which of the listed blind spots the founder said rang true.
- `profile_completed` — Whether onboarding is finished. Worked out from which answers this particular founder was required to give, never set by hand.
- `processing_restricted_at` — Filled in when a founder asks us to stop processing their data with AI. While it is set, nothing that would call an AI on their behalf will run.
- `data_retention_expires_at` — When this founder's data becomes due for deletion under our retention policy.
- `deletion_requested_at` — When deletion was asked for.
- `deletion_scheduled_at` — When it becomes due, after the cooling-off period.
- `deletion_executed_at` — When it actually happened. Kept apart from the date above so 'due' and 'done' can never be confused.
- `diagnosis_locked_at` — When the diagnosis was locked, after which answers can no longer be changed.
- `founder_dna_completed_at` — When the Founder DNA stage was finished. The diagnosis will not start until this is filled in.
- `founder_dna_resolved_dimensions` — Which of the fifteen traits have been settled so far.

---

## Group D — Chat with Ally

The Ally Chat conversations, the messages inside them, and the running count of how much of a founder's allowance they have used.

### 40. `conversations`

One chat with Ally -- the thread itself, plus how much of the founder's allowance it has used.

| | |
| --- | --- |
| Rows in this copy | 0 — in real use; empty only in this copy (live copy holds 74) |
| Fields | 16 |
| Protective code layer | yes (`Conversations`) |
| Used by | `api/dashboard`, `achievements`, `admin`, `ai_chat`, `core`, `models`, `privacy` |
| Shows up on | /app/journey, /app/achievements, /admin/*, /app/ally-chat, /app/profile, /privacy, /admin/privacy |
| Needs these to exist | `founders` |
| These need it | `file_uploads`, `messages`, `rag_retrieval_log`, `suggestions` |

### 41. `daily_token_usage`

Daily totals of AI usage, used for working out what it costs us.

| | |
| --- | --- |
| Rows in this copy | 0 — in real use; empty only in this copy (live copy holds 13) |
| Fields | 5 |
| Protective code layer | **none — reached by direct database commands** |
| Used by | `admin`, `plans` |
| Shows up on | /admin/*, /app/plan, /app/billing |
| Needs these to exist | `founders` |
| These need it | — nothing — |

### 42. `file_uploads`

Files a founder has attached, and whether we have finished reading them.

| | |
| --- | --- |
| Rows in this copy | 0 — in real use; empty only in this copy (live copy holds 39) |
| Fields | 21 |
| Protective code layer | yes (`FileUploads`) |
| Used by | `ai_chat`, `models` |
| Shows up on | /app/ally-chat |
| Needs these to exist | `conversations`, `founders` |
| These need it | — nothing — |

### 43. `messages`

Every individual message in a chat, from the founder and from Ally. Stored in monthly blocks so the table stays quick as it grows.

| | |
| --- | --- |
| Rows in this copy | 0 — in real use; empty only in this copy (live copy holds 133 across its monthly blocks) |
| Fields | 13 |
| Protective code layer | yes (`Message`) |
| Used by | `admin`, `ai_chat`, `models`, `privacy` |
| Shows up on | /admin/*, /app/ally-chat, /app/profile, /privacy, /admin/privacy |
| Needs these to exist | `conversations`, `founders` |
| These need it | — nothing — |

### 44. `user_token_usage`

How much chat a founder has used each day. This is what their plan's chat allowance is measured against.

| | |
| --- | --- |
| Rows in this copy | 0 — feature not switched on yet |
| Fields | 10 |
| Protective code layer | yes (`UserTokenUsage`) |
| Used by | `models`, `privacy` |
| Shows up on | /app/profile, /privacy, /admin/privacy |
| Needs these to exist | `founders` |
| These need it | — nothing — |

---

## Group E — Looking things up

The documents Ally can search when it needs background, broken into small pieces so a search can find the right passage rather than the whole file.

### 45. `rag_chunks`

Those same documents cut into small pieces. The pieces are what a search actually matches against, not the whole document.

| | |
| --- | --- |
| Rows in this copy | 0 — in real use; empty only in this copy (live copy holds 379) |
| Fields | 10 |
| Protective code layer | yes (`RagChunks`) |
| Used by | `api/ally`, `models` |
| Shows up on | — no screen; used behind the scenes — |
| Needs these to exist | `rag_documents` |
| These need it | — nothing — |

### 46. `rag_documents`

The documents Ally is able to look things up in.

| | |
| --- | --- |
| Rows in this copy | 0 — in real use; empty only in this copy (live copy holds 46) |
| Fields | 13 |
| Protective code layer | yes (`RagDocuments`) |
| Used by | `api/ally`, `models` |
| Shows up on | — no screen; used behind the scenes — |
| Needs these to exist | — nothing — |
| These need it | `rag_chunks` |

### 47. `rag_retrieval_log`

What was looked up and what came back, kept so the search can be improved.

| | |
| --- | --- |
| Rows in this copy | 0 — feature not switched on yet |
| Fields | 12 |
| Protective code layer | yes (`RagRetrievalLog`) |
| Used by | `models` |
| Shows up on | — no screen; used behind the scenes — |
| Needs these to exist | `conversations`, `founders`, `sessions` |
| These need it | — nothing — |

---

## Group F — Permission and privacy

What a founder has agreed to, when they agreed to it, and the machinery that honours it if they change their mind or ask to be deleted.

### 48. `audit_logs`

A permanent record of actions taken on founder data. Stored in monthly blocks.

| | |
| --- | --- |
| Rows in this copy | 0 — in real use; empty only in this copy (live copy holds 8 across its monthly blocks) |
| Fields | 9 |
| Protective code layer | yes (`AuditLog`) |
| Used by | `models`, `services` |
| Shows up on | — no screen; used behind the scenes — |
| Needs these to exist | `founders` |
| These need it | — nothing — |

### 49. `consent_history`

Every change to those agreements, never deleted. Withdrawing permission does not erase the record that it was once given.

| | |
| --- | --- |
| Rows in this copy | 0 — in real use; empty only in this copy (live copy holds 7) |
| Fields | 10 |
| Protective code layer | yes (`ConsentHistory`) |
| Used by | `models` |
| Shows up on | — no screen; used behind the scenes — |
| Needs these to exist | `founders` |
| These need it | — nothing — |

### 50. `consents`

What a founder has agreed to right now.

| | |
| --- | --- |
| Rows in this copy | 0 — in real use; empty only in this copy (live copy holds 7) |
| Fields | 14 |
| Protective code layer | yes (`Consents`) |
| Used by | `api/consents`, `consents`, `core`, `models` |
| Shows up on | /guided/welcome, /app/profile |
| Needs these to exist | `founders` |
| These need it | — nothing — |

### 51. `cookie_preferences`

Cookie choices.

| | |
| --- | --- |
| Rows in this copy | 0 — feature not switched on yet |
| Fields | 12 |
| Protective code layer | yes (`CookiePreferences`) |
| Used by | `api/consents`, `admin`, `models` |
| Shows up on | /guided/welcome, /app/profile, /admin/* |
| Needs these to exist | `founders` |
| These need it | — nothing — |

### 52. `data_deletion_requests`

Requests to delete an account, and where each one is: waiting for a code, inside its cooling-off period, being processed, finished, or cancelled.

| | |
| --- | --- |
| Rows in this copy | 0 — feature not switched on yet |
| Fields | 12 |
| Protective code layer | yes (`DataDeletionRequests`) |
| Used by | `models`, `notifications` |
| Shows up on | /app (global) |
| Needs these to exist | `founders` |
| These need it | — nothing — |

### 53. `founder_consents`

The permission records the diagnosis actually checks before it will start: terms, privacy, the separate permission to run a diagnosis, and age confirmation.

| | |
| --- | --- |
| Rows in this copy | 31 |
| Fields | 9 |
| Protective code layer | yes (`ConsentRow`) |
| Used by | `admin`, `consents`, `privacy` |
| Shows up on | /admin/*, /guided/welcome, /app/profile, /privacy, /admin/privacy |
| Needs these to exist | `founders` |
| These need it | — nothing — |

### 54. `privacy_requests`

Requests from founders to see, correct or export their data, and how far each one has got.

| | |
| --- | --- |
| Rows in this copy | 0 — in real use; empty only in this copy (live copy holds 42) |
| Fields | 12 |
| Protective code layer | yes (`PrivacyRequests`) |
| Used by | `admin`, `models`, `privacy`, `repositories` |
| Shows up on | /admin/*, /app/profile, /privacy, /admin/privacy |
| Needs these to exist | `founders` |
| These need it | — nothing — |

---

## Group G — The business around the product

Plans and payments, notifications, bookings, discount codes, feature switches and the launch controls. Everything that surrounds the product rather than sitting inside it.

### 55. `broadcast_reads`

Who has read which broadcast.

| | |
| --- | --- |
| Rows in this copy | 0 — feature not switched on yet |
| Fields | 3 |
| Protective code layer | **none — reached by direct database commands** |
| Used by | `admin` |
| Shows up on | /admin/* |
| Needs these to exist | `broadcasts`, `founders` |
| These need it | — nothing — |

### 56. `broadcasts`

Messages sent to many founders at once.

| | |
| --- | --- |
| Rows in this copy | 0 — feature not switched on yet |
| Fields | 11 |
| Protective code layer | **none — reached by direct database commands** |
| Used by | `admin` |
| Shows up on | /admin/* |
| Needs these to exist | — nothing — |
| These need it | `broadcast_reads` |

### 57. `calendar_connections`

Outside calendars a founder has connected to Ally.

| | |
| --- | --- |
| Rows in this copy | 0 — feature not switched on yet |
| Fields | 11 |
| Protective code layer | yes (`CalendarConnectionRow`) |
| Used by | `calendar_sync`, `notifications` |
| Shows up on | /app/discovery-call, /app (global) |
| Needs these to exist | `founders` |
| These need it | — nothing — |

### 58. `coupon_redemptions`

Who used which discount code, and when.

| | |
| --- | --- |
| Rows in this copy | 0 — feature not switched on yet |
| Fields | 8 |
| Protective code layer | **none — reached by direct database commands** |
| Used by | `coupons` |
| Shows up on | /app/billing, /admin/coupons |
| Needs these to exist | `coupons`, `founders`, `payments` |
| These need it | — nothing — |

### 59. `coupons`

Discount codes and the rules attached to them.

| | |
| --- | --- |
| Rows in this copy | 0 — feature not switched on yet |
| Fields | 15 |
| Protective code layer | **none — reached by direct database commands** |
| Used by | `coupons` |
| Shows up on | /app/billing, /admin/coupons |
| Needs these to exist | — nothing — |
| These need it | `coupon_redemptions`, `payments` |

### 60. `credit_transactions`

A running list of every credit added, spent or adjusted. It means a balance can be explained, not just shown.

| | |
| --- | --- |
| Rows in this copy | 0 — in real use; empty only in this copy (live copy holds 60) |
| Fields | 10 |
| Protective code layer | yes (`CreditTransactionRow`) |
| Used by | `admin`, `credits` |
| Shows up on | /admin/*, /app/billing, /admin/users/:id |
| Needs these to exist | `founders` |
| These need it | — nothing — |

### 61. `direct_signup_capacity`

How many sign-up places are still free. The public sign-up page checks this before letting somebody in.

| | |
| --- | --- |
| Rows in this copy | 1 |
| Fields | 3 |
| Protective code layer | yes (`DirectSignupCapacity`) |
| Used by | `api/waitlist`, `models`, `services` |
| Shows up on | /, /admin/waitlist |
| Needs these to exist | — nothing — |
| These need it | — nothing — |

### 62. `discovery_calls`

Booked calls, their time slots and their status.

| | |
| --- | --- |
| Rows in this copy | 0 — in real use; empty only in this copy (live copy holds 8) |
| Fields | 21 |
| Protective code layer | yes (`DiscoveryCalls`) |
| Used by | `api/admin`, `api/dashboard`, `api/discovery`, `models`, `privacy`, `repositories`, `services` |
| Shows up on | /admin/*, /app/journey, /app/discovery-call, /app/profile, /privacy, /admin/privacy |
| Needs these to exist | `discovery_calls`, `founders` |
| These need it | `admin_notes`, `discovery_calls` |

### 63. `feature_flag_overrides`

The same switches, set differently for one founder. This is how a new feature is tried on a few people first.

| | |
| --- | --- |
| Rows in this copy | 0 — feature not switched on yet |
| Fields | 5 |
| Protective code layer | **none — reached by direct database commands** |
| Used by | `admin` |
| Shows up on | /admin/* |
| Needs these to exist | `feature_flags`, `founders` |
| These need it | — nothing — |

### 64. `feature_flags`

Switches that turn features on and off for everybody at once.

| | |
| --- | --- |
| Rows in this copy | 0 — in real use; empty only in this copy (live copy holds 1) |
| Fields | 5 |
| Protective code layer | **none — reached by direct database commands** |
| Used by | `admin` |
| Shows up on | /admin/* |
| Needs these to exist | — nothing — |
| These need it | `feature_flag_overrides` |

### 65. `gateway_plans`

The payment provider's own plan records, matched to ours. One row per combination of provider, plan and price, so a recurring payment is set up against the right one instead of creating a duplicate every time.

| | |
| --- | --- |
| Rows in this copy | 0 — feature not switched on yet |
| Fields | 6 |
| Protective code layer | **none — reached by direct database commands** |
| Used by | `payments` |
| Shows up on | /app/billing |
| Needs these to exist | — nothing — |
| These need it | — nothing — |

### 66. `launch_state`

Where the public launch has got to -- armed, counting down, launched or stopped -- and how many launches have happened.

| | |
| --- | --- |
| Rows in this copy | 1 |
| Fields | 11 |
| Protective code layer | yes (`LaunchStateRow`) |
| Used by | `launch`, `models` |
| Shows up on | /, /admin/launch |
| Needs these to exist | — nothing — |
| These need it | — nothing — |

### 67. `notifications`

Notifications waiting for, or already sent to, a founder.

| | |
| --- | --- |
| Rows in this copy | 0 — in real use; empty only in this copy (live copy holds 7) |
| Fields | 14 |
| Protective code layer | yes (`Notifications`) |
| Used by | `models`, `notifications`, `privacy`, `repositories`, `services` |
| Shows up on | /app (global), /app/profile, /privacy, /admin/privacy |
| Needs these to exist | `founders`, `notification_types` |
| These need it | — nothing — |

### 68. `payments`

Payment attempts, and whether each one worked.

| | |
| --- | --- |
| Rows in this copy | 0 — feature not switched on yet |
| Fields | 20 |
| Protective code layer | yes (`Payments`) |
| Used by | `core`, `models`, `payments`, `schemas` |
| Shows up on | /app/billing |
| Needs these to exist | `coupons`, `founders`, `subscriptions` |
| These need it | `coupon_redemptions` |

### 69. `plan_call_usage`

Calls used up against a plan's allowance.

| | |
| --- | --- |
| Rows in this copy | 0 — in real use; empty only in this copy (live copy holds 6) |
| Fields | 4 |
| Protective code layer | **none — reached by direct database commands** |
| Used by | `plans` |
| Shows up on | /app/plan, /app/billing |
| Needs these to exist | `founders` |
| These need it | — nothing — |

### 70. `report_shares`

Secret links that let a founder show their report to somebody who does not have an account.

| | |
| --- | --- |
| Rows in this copy | 0 — in real use; empty only in this copy (live copy holds 22) |
| Fields | 10 |
| Protective code layer | yes (`ReportShares`) |
| Used by | `api/reasoning`, `api/reports`, `models` |
| Shows up on | (server-side, feeds /app/report), /app/report, /app/business-dna |
| Needs these to exist | `founders` |
| These need it | — nothing — |

### 71. `subscriptions`

A founder's plan and where its billing stands.

| | |
| --- | --- |
| Rows in this copy | 0 — feature not switched on yet |
| Fields | 16 |
| Protective code layer | yes (`Subscriptions`) |
| Used by | `api/plans`, `admin`, `models`, `notifications`, `payments` |
| Shows up on | /app/plan, /app/billing, /admin/*, /app (global) |
| Needs these to exist | `founders` |
| These need it | `payments` |

### 72. `unbilled_usage`

Usage that has happened but has not been charged for yet.

| | |
| --- | --- |
| Rows in this copy | 0 — feature not switched on yet |
| Fields | 9 |
| Protective code layer | **none — reached by direct database commands** |
| Used by | `admin`, `plans` |
| Shows up on | /admin/*, /app/plan, /app/billing |
| Needs these to exist | — nothing — |
| These need it | — nothing — |

### 73. `waitlist_registrations`

People on the waiting list, and whether they have been approved.

| | |
| --- | --- |
| Rows in this copy | 1 |
| Fields | 19 |
| Protective code layer | yes (`WaitlistRegistration`) |
| Used by | `api/admin`, `models`, `services` |
| Shows up on | /admin/* |
| Needs these to exist | — nothing — |
| These need it | — nothing — |

### 74. `waitlist_slot_openings`

Batches of waiting-list places opened up by an admin.

| | |
| --- | --- |
| Rows in this copy | 0 — feature not switched on yet |
| Fields | 6 |
| Protective code layer | yes (`WaitlistSlotOpening`) |
| Used by | `models`, `services` |
| Shows up on | — no screen; used behind the scenes — |
| Needs these to exist | — nothing — |
| These need it | — nothing — |

---

## Group H — Staff tools and monitoring

Records only staff can see, and the measurements behind the admin panel. No founder can reach anything in this group.

### 75. `admin_audit_log`

A permanent record of what staff did in the admin panel.

| | |
| --- | --- |
| Rows in this copy | 0 — in real use; empty only in this copy (live copy holds 9) |
| Fields | 13 |
| Protective code layer | **none — reached by direct database commands** |
| Used by | `admin` |
| Shows up on | /admin/* |
| Needs these to exist | — nothing — |
| These need it | — nothing — |

### 76. `admin_notes`

Staff notes about a founder. Founders can never see these.

| | |
| --- | --- |
| Rows in this copy | 0 — feature not switched on yet |
| Fields | 9 |
| Protective code layer | yes (`AdminNotes`) |
| Used by | `models` |
| Shows up on | — no screen; used behind the scenes — |
| Needs these to exist | `discovery_calls`, `founders` |
| These need it | — nothing — |

### 77. `analytics_events`

Records of how the product is being used. Stored in monthly blocks.

| | |
| --- | --- |
| Rows in this copy | 0 — feature not switched on yet |
| Fields | 10 |
| Protective code layer | yes (`AnalyticsEvent`) |
| Used by | `models` |
| Shows up on | — no screen; used behind the scenes — |
| Needs these to exist | `founders` |
| These need it | — nothing — |

### 78. `founder_feedback`

Feedback a founder sent us, and what they were looking at when they sent it.

| | |
| --- | --- |
| Rows in this copy | 0 — in real use; empty only in this copy (live copy holds 4) |
| Fields | 11 |
| Protective code layer | yes (`FounderFeedback`) |
| Used by | `api/feedback`, `admin`, `eval`, `models`, `privacy` |
| Shows up on | /app/feedback, /admin/*, (offline, no screen), /app/profile, /privacy, /admin/privacy |
| Needs these to exist | `founder_reports`, `founders`, `interventions`, `sessions` |
| These need it | — nothing — |

### 79. `llm_call_log`

Every request we make to an AI model: which job it was for, which model answered, how much text was involved, how long it took and what it cost. This is the only place real speed and spend figures can be read.

| | |
| --- | --- |
| Rows in this copy | 637 |
| Fields | 13 |
| Protective code layer | yes (`LLMCallLog`) |
| Used by | `admin`, `ai_chat`, `models`, `services` |
| Shows up on | /admin/*, /app/ally-chat |
| Needs these to exist | — nothing — |
| These need it | — nothing — |

**The fields worth understanding**

- `latency_ms` — How long the AI took to answer, in thousandths of a second. Any real figure we quote about speed comes from here.
- `estimated_cost_usd` — What that one request cost, in dollars. Added up to give cost per founder and per job.

### 80. `support_bot_misses`

Questions the help assistant could not answer, so the missing answers can be written.

| | |
| --- | --- |
| Rows in this copy | 0 — feature not switched on yet |
| Fields | 6 |
| Protective code layer | **none — reached by direct database commands** |
| Used by | `api/admin` |
| Shows up on | /admin/* |
| Needs these to exist | `founders` |
| These need it | — nothing — |

### 81. `webhook_logs`

Messages sent to us by outside services, and what we did with each one.

| | |
| --- | --- |
| Rows in this copy | 3 |
| Fields | 13 |
| Protective code layer | yes (`WebhookLogs`) |
| Used by | `api/webhooks`, `models` |
| Shows up on | (inbound, no screen) |
| Needs these to exist | `founders` |
| These need it | — nothing — |

---

## Group I — The diagnosis itself

The live diagnosis and everything it produces. This is the heart of the product: how far a diagnosis has got, every answer and its mark, the conclusions drawn, and the two reports written from them.

### 82. `answers`

Every answer a founder gave, marked green, amber or red, together with the reasoning behind the mark.

| | |
| --- | --- |
| Rows in this copy | 552 |
| Fields | 14 |
| Protective code layer | yes (`Answers`) |
| Used by | `api/current_problem`, `api/diagnosis`, `api/founder_dna`, `api/reasoning`, `api/reports`, `models`, `privacy`, `support_bot` |
| Shows up on | /app/current-problem, /app/diagnosis, /app/thinking, /app/founder-dna, /app/founder-dna-journey, (server-side, feeds /app/report), /app/report, /app/business-dna, /app/profile, /privacy, /admin/privacy, /app/help, /admin/* |
| Needs these to exist | `founders`, `questions`, `root_causes`, `sessions` |
| These need it | — nothing — |

**The fields worth understanding**

- `grade` — Green, amber or red. Decided by the system after reading the answer, not chosen by the founder.

### 83. `current_problem_answers`

Answers from the 'what's the problem right now' flow.

| | |
| --- | --- |
| Rows in this copy | 80 |
| Fields | 6 |
| Protective code layer | yes (`CurrentProblemAnswers`) |
| Used by | `api/current_problem`, `api/diagnosis`, `api/reports`, `models`, `privacy` |
| Shows up on | /app/current-problem, /app/diagnosis, /app/thinking, /app/report, /app/business-dna, /app/profile, /privacy, /admin/privacy |
| Needs these to exist | `current_problem_questions`, `founders` |
| These need it | — nothing — |

### 84. `detected_root_causes`

The final ranked list of deeper causes for one diagnosis.

| | |
| --- | --- |
| Rows in this copy | 120 |
| Fields | 13 |
| Protective code layer | yes (`DetectedRootCauses`) |
| Used by | `api/diagnosis`, `api/reports`, `eval`, `models`, `privacy` |
| Shows up on | /app/diagnosis, /app/thinking, /app/report, /app/business-dna, (offline, no screen), /app/profile, /privacy, /admin/privacy |
| Needs these to exist | `founders`, `root_causes`, `sessions` |
| These need it | — nothing — |

### 85. `founder_dna_answers`

Answers to the Founder DNA questions. These are what settle each of the fifteen traits.

| | |
| --- | --- |
| Rows in this copy | 361 |
| Fields | 6 |
| Protective code layer | yes (`FounderDnaAnswers`) |
| Used by | `api/diagnosis`, `api/founder_dna`, `api/reasoning`, `models`, `privacy` |
| Shows up on | /app/diagnosis, /app/thinking, /app/founder-dna, /app/founder-dna-journey, (server-side, feeds /app/report), /app/profile, /privacy, /admin/privacy |
| Needs these to exist | `founder_dna_questions`, `founders` |
| These need it | — nothing — |

### 86. `founder_reports`

The report the founder reads: scores, verdicts, the written explanation, and the actions it suggests.

| | |
| --- | --- |
| Rows in this copy | 15 |
| Fields | 22 |
| Protective code layer | yes (`FounderReports`) |
| Used by | `api/dashboard`, `api/feedback`, `api/reasoning`, `api/reports`, `admin`, `eval`, `models`, `notifications`, `privacy`, `quotes` |
| Shows up on | /app/journey, /app/feedback, (server-side, feeds /app/report), /app/report, /app/business-dna, /admin/*, (offline, no screen), /app (global), /app/profile, /privacy, /admin/privacy |
| Needs these to exist | `founders`, `sessions` |
| These need it | `founder_feedback`, `internal_intelligence_reports` |

**The fields worth understanding**

- `not_assessed_reason` — Why one of the six areas has no score: the founder works alone, they are too early for it to apply, or they did not answer enough questions about it. Added so an unscored area tells the founder why, instead of showing a blank box. Empty on reports written before we started recording it, which show a general line rather than a made-up reason.

### 87. `founder_visual_choices`

Answers to picture-based questions. Built, but not in use yet.

| | |
| --- | --- |
| Rows in this copy | 0 — feature not switched on yet |
| Fields | 6 |
| Protective code layer | yes (`FounderVisualChoices`) |
| Used by | `models` |
| Shows up on | — no screen; used behind the scenes — |
| Needs these to exist | `founders`, `visual_question_bank` |
| These need it | — nothing — |

### 88. `internal_intelligence_reports`

A second report on the same diagnosis, for staff only. Founders cannot see it.

| | |
| --- | --- |
| Rows in this copy | 15 |
| Fields | 14 |
| Protective code layer | yes (`InternalIntelligenceReports`) |
| Used by | `models` |
| Shows up on | — no screen; used behind the scenes — |
| Needs these to exist | `founder_reports`, `founders`, `sessions` |
| These need it | — nothing — |

### 89. `session_context_facts`

Things learned during this one diagnosis only -- for example, that a question about staff does not apply to this founder. Deliberately never saved onto their profile: it changes the rest of this diagnosis and nothing beyond it.

| | |
| --- | --- |
| Rows in this copy | 0 — empty is normal; only filled while a diagnosis runs |
| Fields | 6 |
| Protective code layer | **none — reached by direct database commands** |
| Used by | — no reference found — |
| Shows up on | — no screen; used behind the scenes — |
| Needs these to exist | — nothing — |
| These need it | — nothing — |

### 90. `sessions`

One diagnosis. This row holds how far it has got, and it is what the engine reads to work out the next question to ask.

| | |
| --- | --- |
| Rows in this copy | 23 |
| Fields | 24 |
| Protective code layer | yes (`Sessions`) |
| Used by | `api/dashboard`, `api/diagnosis`, `api/feedback`, `api/reports`, `admin`, `eval`, `models`, `notifications`, `privacy` |
| Shows up on | /app/journey, /app/diagnosis, /app/thinking, /app/feedback, /app/report, /app/business-dna, /admin/*, (offline, no screen), /app (global), /app/profile, /privacy, /admin/privacy |
| Needs these to exist | `founder_stages`, `founders`, `industries`, `questions` |
| These need it | `answers`, `detected_root_causes`, `founder_feedback`, `founder_reports`, `internal_intelligence_reports`, `rag_retrieval_log`, `stage_assessments` |

**The fields worth understanding**

- `questions_answered_count` — How many questions have been answered so far. Worked out from the answers themselves rather than counted separately, so the two can never disagree.
- `session_state_at_generation` — What state the diagnosis was in at the moment the report was written. Frozen on purpose, so later activity cannot quietly change what the report was based on.

### 91. `stage_assessments`

What stage we judged the business to be at. Earlier judgements are kept, so a re-assessment does not erase what we thought before.

| | |
| --- | --- |
| Rows in this copy | 6 |
| Fields | 9 |
| Protective code layer | yes (`StageAssessments`) |
| Used by | `api/dashboard`, `models`, `privacy` |
| Shows up on | /app/journey, /app/profile, /privacy, /admin/privacy |
| Needs these to exist | `founder_stages`, `founders`, `sessions` |
| These need it | — nothing — |

---

## Group J — What the founder does next

What happens after the report: plans, goals, tasks, reminders, daily actions and the longer-term vision work.

### 92. `achievements`

Milestones a founder has unlocked.

| | |
| --- | --- |
| Rows in this copy | 0 — feature not switched on yet |
| Fields | 8 |
| Protective code layer | yes (`AchievementRow`) |
| Used by | `achievements` |
| Shows up on | /app/achievements |
| Needs these to exist | `founders` |
| These need it | — nothing — |

### 93. `daily_actions`

The 'plan your day' list -- what a founder means to do today, and whether it got done.

| | |
| --- | --- |
| Rows in this copy | 0 — feature not switched on yet |
| Fields | 14 |
| Protective code layer | yes (`DailyActions`) |
| Used by | `api/dashboard`, `models` |
| Shows up on | /app/journey |
| Needs these to exist | `founders`, `interventions` |
| These need it | — nothing — |

### 94. `founder_daily_quotes`

The two lines chosen for each founder each night.

| | |
| --- | --- |
| Rows in this copy | 0 — feature not switched on yet |
| Fields | 6 |
| Protective code layer | **none — reached by direct database commands** |
| Used by | `quotes` |
| Shows up on | /app/journey |
| Needs these to exist | `founders` |
| These need it | — nothing — |

### 95. `founder_goals`

Goals a founder set outside of a formal plan.

| | |
| --- | --- |
| Rows in this copy | 0 — feature not switched on yet |
| Fields | 7 |
| Protective code layer | yes (`FounderGoalRow`) |
| Used by | `founder_goals` |
| Shows up on | /app/goals |
| Needs these to exist | `founders` |
| These need it | — nothing — |

### 96. `framework_usage`

Which frameworks a founder has already used, so better ones can be suggested next time.

| | |
| --- | --- |
| Rows in this copy | 0 — feature not switched on yet |
| Fields | 4 |
| Protective code layer | yes (`FrameworkUsageRow`) |
| Used by | `framework_usage` |
| Shows up on | /app/frameworks |
| Needs these to exist | `founders` |
| These need it | — nothing — |

### 97. `planning_goals`

Goals inside a plan.

| | |
| --- | --- |
| Rows in this copy | 0 — in real use; empty only in this copy (live copy holds 32) |
| Fields | 12 |
| Protective code layer | yes (`GoalRow`) |
| Used by | `notifications`, `planning`, `privacy` |
| Shows up on | /app (global), /app/next-steps, /app/goals, /app/profile, /privacy, /admin/privacy |
| Needs these to exist | `planning_plans` |
| These need it | `planning_tasks` |

### 98. `planning_plans`

A plan a founder is working through. It can be started from their diagnosis.

| | |
| --- | --- |
| Rows in this copy | 0 — in real use; empty only in this copy (live copy holds 26) |
| Fields | 7 |
| Protective code layer | yes (`PlanRow`) |
| Used by | `planning`, `privacy` |
| Shows up on | /app/next-steps, /app/goals, /app/profile, /privacy, /admin/privacy |
| Needs these to exist | `founders` |
| These need it | `planning_goals` |

### 99. `planning_reminders`

Reminders attached to a task.

| | |
| --- | --- |
| Rows in this copy | 0 — feature not switched on yet |
| Fields | 12 |
| Protective code layer | yes (`ReminderRow`) |
| Used by | `planning` |
| Shows up on | /app/next-steps, /app/goals |
| Needs these to exist | `planning_tasks` |
| These need it | — nothing — |

### 100. `planning_tasks`

Tasks under a goal, with their status and due dates.

| | |
| --- | --- |
| Rows in this copy | 0 — in real use; empty only in this copy (live copy holds 35) |
| Fields | 16 |
| Protective code layer | yes (`TaskRow`) |
| Used by | `notifications`, `planning`, `privacy` |
| Shows up on | /app (global), /app/next-steps, /app/goals, /app/profile, /privacy, /admin/privacy |
| Needs these to exist | `planning_goals` |
| These need it | `planning_reminders` |

### 101. `suggestion_feedback`

Whether a suggestion was useful, used to make later ones better.

| | |
| --- | --- |
| Rows in this copy | 0 — in real use; empty only in this copy (live copy holds 1) |
| Fields | 6 |
| Protective code layer | yes (`SuggestionFeedbackRow`) |
| Used by | `ai_chat`, `models` |
| Shows up on | /app/ally-chat |
| Needs these to exist | `founders`, `suggestions` |
| These need it | — nothing — |

### 102. `suggestions`

Suggestions made to a founder, each with the reason behind it.

| | |
| --- | --- |
| Rows in this copy | 0 — in real use; empty only in this copy (live copy holds 147) |
| Fields | 18 |
| Protective code layer | yes (`SuggestionRow`) |
| Used by | `ai_chat`, `models`, `notifications` |
| Shows up on | /app/ally-chat, /app (global) |
| Needs these to exist | `conversations`, `founders` |
| These need it | `suggestion_feedback` |

### 103. `vision_summary`

The finished result of that exercise, pulled together.

| | |
| --- | --- |
| Rows in this copy | 0 — feature not switched on yet |
| Fields | 5 |
| Protective code layer | yes (`VisionSummaryRow`) |
| Used by | `vision` |
| Shows up on | /app/vision |
| Needs these to exist | `founders` |
| These need it | — nothing — |

### 104. `vision_territories`

The separate parts of the Vision exercise.

| | |
| --- | --- |
| Rows in this copy | 0 — feature not switched on yet |
| Fields | 9 |
| Protective code layer | yes (`VisionTerritoryRow`) |
| Used by | `vision` |
| Shows up on | /app/vision |
| Needs these to exist | `founders` |
| These need it | — nothing — |

---

## Group K — Housekeeping

Not information about founders or the product. One row recording which version of the structure this copy of the database is on -- the first thing to check when two copies disagree.

### 105. `alembic_version`

A single row saying which version of the database structure this copy is on. The first thing to compare when two copies of the database disagree.

| | |
| --- | --- |
| Rows in this copy | 1 |
| Fields | 1 |
| Protective code layer | **none — reached by direct database commands** |
| Used by | — no reference found — |
| Shows up on | — no screen; used behind the scenes — |
| Needs these to exist | — nothing — |
| These need it | — nothing — |

---

## Who can see what

The database has a lock on most tables: a rule that says a founder can only ever see their own rows, enforced by the database itself rather than trusted to the code. It is the thing that stops one founder's report reaching another founder even if something above it has a bug.

The last version of this document said every table was locked. **That is no longer true, and it is not the same in all three copies of the database.** So here is what was actually measured, and where.

In the copy this document describes (`5b8e2f4a7c19`):

| | Count |
| --- | --: |
| Tables with the lock switched on | 40 of 104 |
| Rules written | 30 across 29 tables |
| **Lock on, but no rule written** | 11 |

### Those eleven tables, and why it is probably not a fault

These eleven have the lock switched on but no rule saying who may pass. In a database, that means nobody can — every read comes back empty and every write fails:

`admin_audit_log`, `alembic_version`, `broadcasts`, `coupon_redemptions`, `coupons`, `feature_flags`, `model_task_routing`, `notification_types`, `revoked_tokens`, `support_bot_answers`, `support_bot_misses`

**This is almost certainly a quirk of the test copy, not a problem in the live system.** The reason is worth understanding, because it has bitten us before. The rules are written for a specific user account that the application signs in as. Creating a rule for an account that does not exist is an error, so those steps are written to skip themselves when the account is missing — but switching the lock on is not skipped. This test copy has none of those accounts, so the locks went on and the rules were skipped.

We know that is the cause because exactly this once broke sign-up on the live site: the waiting-list table ended up locked with no rule, every new registration silently failed, and the admin panel showed an empty queue because it could not read the table either. The fix was to write those rules so they do not depend on the account existing.

**Two things follow from this.** First, the locks cannot be checked from this copy of the database — the live one has the accounts, so its rules will have been created, but somebody should confirm that rather than assume it. Second, the Supabase copy has the *opposite* problem: six tables there have no lock at all (`support_bot_answers`, `support_bot_misses`, `coupons`, `coupon_redemptions`, `notification_types`, `_perf_baseline`), which Supabase itself flags as serious, because anyone holding a public key for that project could read or change every row. Switching the locks on there without writing the rules first would recreate the sign-up outage described above, so each one needs a rule designed before the switch is thrown.

### The usual rule, and the three exceptions

Where rules do exist, nearly all say the same thing: you may see this row if it is yours. Three groups work differently:

- **Staff only.** `admin_notes`, `admin_audit_log`, `internal_intelligence_reports`, `webhook_logs` and `llm_call_log`. No founder can reach these by any route.
- **Founders may look but not touch.** The conclusions drawn from a diagnosis, such as `detected_root_causes`. A founder can read their own results and cannot alter them.
- **Shared reference material.** Everything in Group A. Readable by everyone, changed only by a database update.

## Appendix A — Where the "looked after by" and "shows up on" columns come from

Those two columns are worked out by reading the code, not written by hand, so they stay true as the code changes. A table is listed against a part of the app only because the code there genuinely mentions it. 572 files were read.

**Two honest limits, worth knowing before you rely on them.**

A table reached in an unusual way can be missed. And **"shows up on" means "this screen's code touches this table", not "this is displayed there"** — `planning_tasks` lists the privacy screen, for example, because deleting an account has to clear a founder's tasks, not because any task is shown on that page. Read the column as *where this information is involved*.

One thing we got wrong and fixed, in case the same idea comes up again: the first attempt simply searched the code for each table's name. It was useless in both directions at once. `answers` matched the payments code, `sessions` matched the sign-in code — which means a sign-in session, an entirely different thing — and anything named with an ordinary English word like `questions` or `messages` matched half the codebase through comments alone. Meanwhile `planning_tasks` came back as used by nothing, because that code never writes the table's name out. It now looks for the specific ways code really reaches a table.

**5 tables matched nothing at all**: `alembic_version`, `founder_dimension_profile`, `founder_dimensions`, `session_context_facts`, `support_bot_answers`. Of those, `alembic_version` belongs to the update tool rather than to us, `founder_dimensions` and `founder_dimension_profile` have been replaced, and `session_context_facts` and `support_bot_answers` are both genuinely in use but reached in a way this method cannot see.

## Appendix B — Tables with no protective code layer

24 of 105 tables are read and written with direct database commands, rather than through the layer of code that describes their shape and catches mistakes early. The full list is in the companion document.

The one worth attention is `question_industry_mapping`: 3,630 rows, central to choosing which questions suit which industry, and nothing checking that a change to it still fits what the rest of the code expects.

