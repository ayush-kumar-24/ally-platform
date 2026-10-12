# Founder Alley — Database Structure

### Every table, every field, and what each one is for

**GoXL Consulting Solutions Pvt. Ltd.**  
*Clarity Before Action*

CONFIDENTIAL — INTERNAL USE ONLY

Version 2 · 105 tables · 1194 fields · 113 links between tables

| | |
| --- | --- |
| **Database version** | `5b8e2f4a7c19` |
| **Written on** | 2026-10-12 |
| **Replaces** | Entity Relationship Diagram, July 2026 (48 tables) |
| **Companion document** | Entity Mapping — what each table *means* and which screens use it |

## Start here: how to read this document

This is the reference for how Ally's information is stored. You do not need to be technical to use it. Everything below is in plain English, with the exact technical detail printed beside it for anyone who needs that.

**Five words that are worth knowing before you start.** Everything else is explained as it comes up.

| Word | What it means |
| --- | --- |
| **Table** | A list of one kind of thing. The `founders` table is the list of founders; the `questions` table is the list of questions. |
| **Row** | One entry in that list. One row in `founders` is one person. |
| **Field** | One piece of information held about each entry — a founder's name, their stage, when they signed up. Also called a column. |
| **Id** | A number or code that identifies one row, so other tables can point at it without repeating all its information. |
| **Link** | One table pointing at another. An answer links to the question it answers, so we never store the question's wording twice. |

**How the field tables are laid out.** Every table below is shown the same way:

| Column heading | What it tells you |
| --- | --- |
| **Field** | The field's name as it appears in the database. |
| **What goes in it** | The kind of information, in words, with the exact technical type in brackets. |
| **Required** | *yes* — must always be filled in. *optional* — may be empty, which usually means "we don't know this yet". *filled in automatically* — the database sets it. |
| **Role** | Whether this field is the row's own id, or a link to another table, or must be unique. Blank means it is ordinary information. |
| **Notes** | What the field is actually for, and anything surprising about it. |

**A note on empty fields.** Throughout Ally, *optional* and empty means "we don't know", and the system is built to treat that gently — it never holds a question back or marks a founder down just because a fact is missing. That single rule explains a lot of the design you will see below.

**Important: read the row counts carefully.** They come from a test copy of the database, and they mean two completely different things depending on the table.

- **Group A, the reference lists** — the questions, problems, industries and so on. These figures are real and match the live system. 7,190 questions means 7,190 questions.
- **Everything else** — anything about actual founders. This copy has almost no founder data in it, so these numbers tell you nothing about how much the live system holds. **58 of the 105 tables read 0 here.**

A 0 therefore does *not* mean a feature is unused. Chat shows 0 in this copy and has 133 messages in a copy with real usage. **Appendix C explains every empty table, one by one, and says which of the three reasons applies** — in real use, not switched on yet, or replaced by something newer. Any table showing 0 below carries a short note pointing at it.

## What has changed since July 2026

The last version of this document described **48 tables**. There are now **105**. The structure has roughly doubled, and the content inside it has grown by a great deal more.

| | July 2026 | Now | Change |
| --- | --: | --: | --- |
| Tables | 48 | 105 | 57 more |
| Links between tables | 70 | 113 | 43 more |
| Fields | not recorded | 1194 | — |

Where the real growth is — the reference material the engine thinks with:

| List | July 2026 | Now | Change |
| --- | --: | --: | --- |
| `questions` | 208 | 7,190 | 35 times more |
| `root_causes` | 807 | 4,922 | 6 times more |
| `interventions` | 97 | 2,051 | 21 times more |
| `problems` | 124 | 1,039 | 8 times more |
| `frameworks` | 83 | 83 | no change |
| `industries` | 4 | 30 | 8 times more |
| `blind_spots` | 20 | 20 | no change |
| `agent_interpretations` | 31 | 0 | **not loaded in this copy** — see Appendix A |

The question bank is the headline. **208 questions became 7,190.** It also gained a fourth set of questions for founders preparing to sell up, and six new rules that decide who should and should not be asked each question — so a founder working alone is no longer asked about managing their team, and somebody who has never made a sale is no longer asked about their customers.

## All the tables, at a glance

All 105 tables, in 11 groups. The group tells you roughly what a table is for; the detail follows later in the document.

**Where a table shows 0, the reason is beside it**, so nothing here reads as broken when it is not:

| Shorthand | Meaning |
| --- | --- |
| *in use elsewhere* | Works and is used. Empty only because this copy holds almost no founder data. The real figure is in Appendix C. |
| *not live yet* | Built, but the feature is not switched on, or nobody has done the thing that creates a row. |
| *replaced* | An older table kept in place so nothing breaks. Empty on purpose. |
| *normal* | Empty is the correct state for this table. |

| # | Table | Group | Fields | Rows | What it holds |
| --: | --- | --- | --: | --: | --- |
| 1 | `agent_interpretations` | A | 11 | 0 — *in use elsewhere* | Links something a founder says to the follow-up worth asking, and to what it might really mean |
| 2 | `archetypes` | A | 13 | 8 | The founder types a diagnosis can conclude somebody is |
| 3 | `behaviour_patterns` | A | 16 | 27 | Patterns in how founders behave and communicate -- how somebody is working, rather than what... |
| 4 | `blind_spots` | A | 11 | 20 | Common things founders cannot see about their own business |
| 5 | `business_dimensions` | A | 8 | 0 — *replaced* | An older version of the six scoring areas |
| 6 | `chronic_state_inference` | A | 8 | 5 | Rules for telling a long-running problem apart from one bad week |
| 7 | `current_problem_questions` | A | 7 | 12 | The short set of questions in the 'what's the problem right now' flow |
| 8 | `founder_dimensions` | A | 10 | 0 — *replaced* | An older way of grouping scores |
| 9 | `founder_dna_questions` | A | 14 | 67 | The Founder DNA questions -- the open-ended ones asked before the diagnosis begins |
| 10 | `founder_stages` | A | 14 | 8 | The eight stages a business can be at, from 'just an idea' to 'selling up' |
| 11 | `frameworks` | A | 15 | 83 | Proven frameworks, labelled by stage, industry and underlying cause |
| 12 | `industries` | A | 18 | 30 | The thirty industries a founder can choose from, each with its own benchmarks |
| 13 | `industry_stage_thresholds` | A | 6 | 32 | What counts as small, medium or large revenue in each industry at each stage, in rupees |
| 14 | `interventions` | A | 15 | 2,051 | Suggested actions and frameworks for each problem |
| 15 | `model_task_routing` | A | 6 | 12 | Which AI model does which job |
| 16 | `notification_types` | A | 6 | 48 | The list of notifications the product is able to send |
| 17 | `problem_stage_mapping` | A | 5 | 553 | Says which problems make sense at which stage, so someone with an idea is never matched to a... |
| 18 | `problems` | A | 20 | 1,039 | A library of problems a founder might have |
| 19 | `prompt_library` | A | 10 | 7 | The instructions we give the AI, kept as data so the wording can be improved without a code ... |
| 20 | `psychological_state_signals` | A | 12 | 20 | The signs that tell us how a founder is coping |
| 21 | `question_industry_mapping` | A | 7 | 3,630 | Says which questions belong to which industry and stage |
| 22 | `question_tag_mapping` | A | 3 | 3,506 | Joins questions to their labels |
| 23 | `question_tags` | A | 5 | 88 | Short labels used to group questions |
| 24 | `questions` | A | 26 | 7,190 | Every question the diagnosis can ask |
| 25 | `readiness_pillars` | A | 12 | 6 | The six areas we score a business on |
| 26 | `root_cause_weights` | A | 5 | 16,256 | How likely each deeper reason is at each stage |
| 27 | `root_causes` | A | 16 | 4,922 | A library of the deeper reasons behind those problems -- the cause under the symptom |
| 28 | `scoring_rules` | A | 9 | 47 | The numbers used when marking answers -- cut-offs, weights, multipliers |
| 29 | `session_state_bands` | A | 10 | 4 | The overall verdicts a finished diagnosis can land in, and the caution each one carries into... |
| 30 | `stage_diagnosis_logic` | A | 9 | 3 | Extra rules that apply only at particular stages |
| 31 | `support_bot_answers` | A | 18 | 300 | The answers the help assistant gives founders |
| 32 | `visual_question_bank` | A | 14 | 0 — *not live yet* | Picture-based questions |
| 33 | `revoked_tokens` | B | 3 | 552 | Sign-ins that have been cancelled |
| 34 | `founder_context` | C | 11 | 0 — *not live yet* | Background about a founder's circumstances -- where they are, what support they have around ... |
| 35 | `founder_dimension_profile` | C | 10 | 0 — *replaced* | Scores from the older grouping method |
| 36 | `founder_memory` | C | 18 | 15 | Things Ally has learned about a founder and should still know next time they talk |
| 37 | `founder_memory_events` | C | 9 | 15 | A history of how that memory changed, so any remembered fact can be traced back to where it ... |
| 38 | `founder_settings` | C | 10 | 0 — *in use elsewhere* | A founder's own preferences in the app |
| 39 | `founders` | C | 69 | 34 | The founder |
| 40 | `conversations` | D | 16 | 0 — *in use elsewhere* | One chat with Ally -- the thread itself, plus how much of the founder's allowance it has used |
| 41 | `daily_token_usage` | D | 5 | 0 — *in use elsewhere* | Daily totals of AI usage, used for working out what it costs us |
| 42 | `file_uploads` | D | 21 | 0 — *in use elsewhere* | Files a founder has attached, and whether we have finished reading them |
| 43 | `messages` | D | 13 | 0 — *in use elsewhere* | Every individual message in a chat, from the founder and from Ally |
| 44 | `user_token_usage` | D | 10 | 0 — *not live yet* | How much chat a founder has used each day |
| 45 | `rag_chunks` | E | 10 | 0 — *in use elsewhere* | Those same documents cut into small pieces |
| 46 | `rag_documents` | E | 13 | 0 — *in use elsewhere* | The documents Ally is able to look things up in |
| 47 | `rag_retrieval_log` | E | 12 | 0 — *not live yet* | What was looked up and what came back, kept so the search can be improved |
| 48 | `audit_logs` | F | 9 | 0 — *in use elsewhere* | A permanent record of actions taken on founder data |
| 49 | `consent_history` | F | 10 | 0 — *in use elsewhere* | Every change to those agreements, never deleted |
| 50 | `consents` | F | 14 | 0 — *in use elsewhere* | What a founder has agreed to right now |
| 51 | `cookie_preferences` | F | 12 | 0 — *not live yet* | Cookie choices |
| 52 | `data_deletion_requests` | F | 12 | 0 — *not live yet* | Requests to delete an account, and where each one is: waiting for a code, inside its cooling... |
| 53 | `founder_consents` | F | 9 | 31 | The permission records the diagnosis actually checks before it will start: terms, privacy, t... |
| 54 | `privacy_requests` | F | 12 | 0 — *in use elsewhere* | Requests from founders to see, correct or export their data, and how far each one has got |
| 55 | `broadcast_reads` | G | 3 | 0 — *not live yet* | Who has read which broadcast |
| 56 | `broadcasts` | G | 11 | 0 — *not live yet* | Messages sent to many founders at once |
| 57 | `calendar_connections` | G | 11 | 0 — *not live yet* | Outside calendars a founder has connected to Ally |
| 58 | `coupon_redemptions` | G | 8 | 0 — *not live yet* | Who used which discount code, and when |
| 59 | `coupons` | G | 15 | 0 — *not live yet* | Discount codes and the rules attached to them |
| 60 | `credit_transactions` | G | 10 | 0 — *in use elsewhere* | A running list of every credit added, spent or adjusted |
| 61 | `direct_signup_capacity` | G | 3 | 1 | How many sign-up places are still free |
| 62 | `discovery_calls` | G | 21 | 0 — *in use elsewhere* | Booked calls, their time slots and their status |
| 63 | `feature_flag_overrides` | G | 5 | 0 — *not live yet* | The same switches, set differently for one founder |
| 64 | `feature_flags` | G | 5 | 0 — *in use elsewhere* | Switches that turn features on and off for everybody at once |
| 65 | `gateway_plans` | G | 6 | 0 — *not live yet* | The payment provider's own plan records, matched to ours |
| 66 | `launch_state` | G | 11 | 1 | Where the public launch has got to -- armed, counting down, launched or stopped -- and how m... |
| 67 | `notifications` | G | 14 | 0 — *in use elsewhere* | Notifications waiting for, or already sent to, a founder |
| 68 | `payments` | G | 20 | 0 — *not live yet* | Payment attempts, and whether each one worked |
| 69 | `plan_call_usage` | G | 4 | 0 — *in use elsewhere* | Calls used up against a plan's allowance |
| 70 | `report_shares` | G | 10 | 0 — *in use elsewhere* | Secret links that let a founder show their report to somebody who does not have an account |
| 71 | `subscriptions` | G | 16 | 0 — *not live yet* | A founder's plan and where its billing stands |
| 72 | `unbilled_usage` | G | 9 | 0 — *not live yet* | Usage that has happened but has not been charged for yet |
| 73 | `waitlist_registrations` | G | 19 | 1 | People on the waiting list, and whether they have been approved |
| 74 | `waitlist_slot_openings` | G | 6 | 0 — *not live yet* | Batches of waiting-list places opened up by an admin |
| 75 | `admin_audit_log` | H | 13 | 0 — *in use elsewhere* | A permanent record of what staff did in the admin panel |
| 76 | `admin_notes` | H | 9 | 0 — *not live yet* | Staff notes about a founder |
| 77 | `analytics_events` | H | 10 | 0 — *not live yet* | Records of how the product is being used |
| 78 | `founder_feedback` | H | 11 | 0 — *in use elsewhere* | Feedback a founder sent us, and what they were looking at when they sent it |
| 79 | `llm_call_log` | H | 13 | 637 | Every request we make to an AI model: which job it was for, which model answered, how much t... |
| 80 | `support_bot_misses` | H | 6 | 0 — *not live yet* | Questions the help assistant could not answer, so the missing answers can be written |
| 81 | `webhook_logs` | H | 13 | 3 | Messages sent to us by outside services, and what we did with each one |
| 82 | `answers` | I | 14 | 552 | Every answer a founder gave, marked green, amber or red, together with the reasoning behind ... |
| 83 | `current_problem_answers` | I | 6 | 80 | Answers from the 'what's the problem right now' flow |
| 84 | `detected_root_causes` | I | 13 | 120 | The final ranked list of deeper causes for one diagnosis |
| 85 | `founder_dna_answers` | I | 6 | 361 | Answers to the Founder DNA questions |
| 86 | `founder_reports` | I | 22 | 15 | The report the founder reads: scores, verdicts, the written explanation, and the actions it ... |
| 87 | `founder_visual_choices` | I | 6 | 0 — *not live yet* | Answers to picture-based questions |
| 88 | `internal_intelligence_reports` | I | 14 | 15 | A second report on the same diagnosis, for staff only |
| 89 | `session_context_facts` | I | 6 | 0 — *normal* | Things learned during this one diagnosis only -- for example, that a question about staff do... |
| 90 | `sessions` | I | 24 | 23 | One diagnosis |
| 91 | `stage_assessments` | I | 9 | 6 | What stage we judged the business to be at |
| 92 | `achievements` | J | 8 | 0 — *not live yet* | Milestones a founder has unlocked |
| 93 | `daily_actions` | J | 14 | 0 — *not live yet* | The 'plan your day' list -- what a founder means to do today, and whether it got done |
| 94 | `founder_daily_quotes` | J | 6 | 0 — *not live yet* | The two lines chosen for each founder each night |
| 95 | `founder_goals` | J | 7 | 0 — *not live yet* | Goals a founder set outside of a formal plan |
| 96 | `framework_usage` | J | 4 | 0 — *not live yet* | Which frameworks a founder has already used, so better ones can be suggested next time |
| 97 | `planning_goals` | J | 12 | 0 — *in use elsewhere* | Goals inside a plan |
| 98 | `planning_plans` | J | 7 | 0 — *in use elsewhere* | A plan a founder is working through |
| 99 | `planning_reminders` | J | 12 | 0 — *not live yet* | Reminders attached to a task |
| 100 | `planning_tasks` | J | 16 | 0 — *in use elsewhere* | Tasks under a goal, with their status and due dates |
| 101 | `suggestion_feedback` | J | 6 | 0 — *in use elsewhere* | Whether a suggestion was useful, used to make later ones better |
| 102 | `suggestions` | J | 18 | 0 — *in use elsewhere* | Suggestions made to a founder, each with the reason behind it |
| 103 | `vision_summary` | J | 5 | 0 — *not live yet* | The finished result of that exercise, pulled together |
| 104 | `vision_territories` | J | 9 | 0 — *not live yet* | The separate parts of the Vision exercise |
| 105 | `alembic_version` | K | 1 | 1 | A single row saying which version of the database structure this copy is on |

## How the tables connect

All 113 links, written out. **This is the relationship diagram, in words.** Each row reads: *this table*, through *this field*, points at *that table*.

To find everything that depends on a table, read down the **Points at** column. To find everything a table depends on, read down **Table**.

The last column says what happens to the row if the thing it points at is deleted. *Goes too* means deleting a founder deletes their answers with them — which is what makes an account deletion actually work. *Blocked* means the database refuses the deletion while anything still points at it.

| Table | Through field | Points at | If the other row is deleted |
| --- | --- | --- | --- |
| `achievements` | `founder_id` | `founders` | goes too |
| `admin_notes` | `founder_id` | `founders` | blocked |
| `admin_notes` | `linked_call_id` | `discovery_calls` | blocked |
| `analytics_events` | `founder_id` | `founders` | link is emptied |
| `answers` | `session_id` | `sessions` | goes too |
| `answers` | `founder_id` | `founders` | goes too |
| `answers` | `question_id` | `questions` | blocked |
| `answers` | `root_cause_hypothesis_id` | `root_causes` | blocked |
| `answers` | `triggered_follow_up_id` | `questions` | blocked |
| `audit_logs` | `founder_id` | `founders` | link is emptied |
| `broadcast_reads` | `broadcast_id` | `broadcasts` | goes too |
| `broadcast_reads` | `founder_id` | `founders` | goes too |
| `calendar_connections` | `founder_id` | `founders` | goes too |
| `consent_history` | `founder_id` | `founders` | blocked |
| `consents` | `founder_id` | `founders` | goes too |
| `conversations` | `founder_id` | `founders` | goes too |
| `cookie_preferences` | `founder_id` | `founders` | link is emptied |
| `coupon_redemptions` | `coupon_id` | `coupons` | blocked |
| `coupon_redemptions` | `founder_id` | `founders` | blocked |
| `coupon_redemptions` | `payment_id` | `payments` | blocked |
| `credit_transactions` | `user_id` | `founders` | goes too |
| `current_problem_answers` | `founder_id` | `founders` | goes too |
| `current_problem_answers` | `current_problem_question_id` | `current_problem_questions` | blocked |
| `daily_actions` | `founder_id` | `founders` | goes too |
| `daily_actions` | `linked_intervention_id` | `interventions` | blocked |
| `daily_token_usage` | `founder_id` | `founders` | goes too |
| `data_deletion_requests` | `founder_id` | `founders` | blocked |
| `detected_root_causes` | `session_id` | `sessions` | goes too |
| `detected_root_causes` | `founder_id` | `founders` | goes too |
| `detected_root_causes` | `root_cause_id` | `root_causes` | blocked |
| `discovery_calls` | `founder_id` | `founders` | blocked |
| `discovery_calls` | `rescheduled_from_call_id` | `discovery_calls` | blocked |
| `feature_flag_overrides` | `key` | `feature_flags` | goes too |
| `feature_flag_overrides` | `founder_id` | `founders` | goes too |
| `file_uploads` | `conversation_id` | `conversations` | blocked |
| `file_uploads` | `founder_id` | `founders` | blocked |
| `founder_consents` | `founder_id` | `founders` | goes too |
| `founder_context` | `founder_id` | `founders` | goes too |
| `founder_daily_quotes` | `founder_id` | `founders` | goes too |
| `founder_dimension_profile` | `dimension_id` | `founder_dimensions` | blocked |
| `founder_dimension_profile` | `founder_id` | `founders` | goes too |
| `founder_dna_answers` | `founder_id` | `founders` | goes too |
| `founder_dna_answers` | `founder_dna_question_id` | `founder_dna_questions` | blocked |
| `founder_feedback` | `founder_id` | `founders` | goes too |
| `founder_feedback` | `intervention_id` | `interventions` | blocked |
| `founder_feedback` | `report_id` | `founder_reports` | link is emptied |
| `founder_feedback` | `session_id` | `sessions` | link is emptied |
| `founder_goals` | `founder_id` | `founders` | goes too |
| `founder_memory` | `founder_id` | `founders` | goes too |
| `founder_memory_events` | `founder_id` | `founders` | goes too |
| `founder_reports` | `session_id` | `sessions` | goes too |
| `founder_reports` | `founder_id` | `founders` | goes too |
| `founder_settings` | `founder_id` | `founders` | goes too |
| `founder_visual_choices` | `visual_question_id` | `visual_question_bank` | blocked |
| `founder_visual_choices` | `founder_id` | `founders` | goes too |
| `founders` | `industry_mapped_id` | `industries` | blocked |
| `founders` | `stage_id` | `founder_stages` | blocked |
| `framework_usage` | `founder_id` | `founders` | goes too |
| `industry_stage_thresholds` | `industry_id` | `industries` | blocked |
| `industry_stage_thresholds` | `stage_id` | `founder_stages` | blocked |
| `internal_intelligence_reports` | `founder_id` | `founders` | goes too |
| `internal_intelligence_reports` | `report_id` | `founder_reports` | link is emptied |
| `internal_intelligence_reports` | `session_id` | `sessions` | goes too |
| `interventions` | `problem_id` | `problems` | blocked |
| `messages` | `conversation_id` | `conversations` | goes too |
| `messages` | `founder_id` | `founders` | blocked |
| `notifications` | `founder_id` | `founders` | goes too |
| `notifications` | `type` | `notification_types` | blocked |
| `payments` | `coupon_id` | `coupons` | blocked |
| `payments` | `founder_id` | `founders` | blocked |
| `payments` | `subscription_id` | `subscriptions` | blocked |
| `plan_call_usage` | `founder_id` | `founders` | goes too |
| `planning_goals` | `plan_id` | `planning_plans` | goes too |
| `planning_plans` | `founder_id` | `founders` | goes too |
| `planning_reminders` | `task_id` | `planning_tasks` | goes too |
| `planning_tasks` | `goal_id` | `planning_goals` | goes too |
| `privacy_requests` | `founder_id` | `founders` | blocked |
| `problem_stage_mapping` | `problem_id` | `problems` | blocked |
| `problem_stage_mapping` | `stage_id` | `founder_stages` | blocked |
| `problems` | `pillar_id` | `readiness_pillars` | blocked |
| `question_industry_mapping` | `question_id` | `questions` | blocked |
| `question_industry_mapping` | `industry_code` | `industries` | blocked |
| `question_tag_mapping` | `question_id` | `questions` | blocked |
| `question_tag_mapping` | `tag_id` | `question_tags` | blocked |
| `questions` | `problem_id` | `problems` | blocked |
| `questions` | `follow_up_question_id` | `questions` | blocked |
| `questions` | `root_cause_id` | `root_causes` | blocked |
| `rag_chunks` | `document_id` | `rag_documents` | goes too |
| `rag_retrieval_log` | `conversation_id` | `conversations` | link is emptied |
| `rag_retrieval_log` | `founder_id` | `founders` | goes too |
| `rag_retrieval_log` | `session_id` | `sessions` | link is emptied |
| `report_shares` | `founder_id` | `founders` | blocked |
| `root_cause_weights` | `root_cause_id` | `root_causes` | blocked |
| `root_cause_weights` | `stage_id` | `founder_stages` | blocked |
| `root_causes` | `problem_id` | `problems` | blocked |
| `sessions` | `current_question_id` | `questions` | blocked |
| `sessions` | `founder_id` | `founders` | goes too |
| `sessions` | `founder_industry_id` | `industries` | blocked |
| `sessions` | `founder_stage_id` | `founder_stages` | blocked |
| `stage_assessments` | `founder_id` | `founders` | goes too |
| `stage_assessments` | `session_id` | `sessions` | link is emptied |
| `stage_assessments` | `stage_id` | `founder_stages` | blocked |
| `subscriptions` | `founder_id` | `founders` | blocked |
| `suggestion_feedback` | `suggestion_id` | `suggestions` | goes too |
| `suggestion_feedback` | `founder_id` | `founders` | goes too |
| `suggestions` | `conversation_id` | `conversations` | goes too |
| `suggestions` | `founder_id` | `founders` | goes too |
| `support_bot_misses` | `founder_id` | `founders` | goes too |
| `user_token_usage` | `founder_id` | `founders` | goes too |
| `vision_summary` | `founder_id` | `founders` | goes too |
| `vision_territories` | `founder_id` | `founders` | goes too |
| `visual_question_bank` | `primary_dimension_id` | `founder_dimensions` | blocked |
| `webhook_logs` | `founder_id` | `founders` | link is emptied |

**The tables most depended on.** These are the centre of the structure — change one of them and a lot of other things feel it:

| Table | How many tables point at it |
| --- | --: |
| `founders` | 53 |
| `sessions` | 7 |
| `questions` | 6 |
| `founder_stages` | 6 |
| `root_causes` | 4 |
| `conversations` | 4 |
| `industries` | 4 |
| `problems` | 4 |
| `discovery_calls` | 2 |
| `coupons` | 2 |

---

## Group A — The reference library

Everything that is loaded in before any founder signs up, and read but never changed while a diagnosis runs. This is the material the engine reasons with: the questions it can ask, the problems and causes it knows about, and the benchmarks it compares a business against.

*32 tables.*

### Table 1 — `agent_interpretations`

Links something a founder says to the follow-up worth asking, and to what it might really mean.

*11 fields · **0 rows** — in real use; empty only in this copy (live copy holds 31) · identified by `interpretation_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `interpretation_id` | whole number | filled in automatically | the row's own id |  |
| `category` | short text, up to 100 characters | yes |  |  |
| `founder_statement` | long text | yes |  |  |
| `surface_risk` | long text | yes |  |  |
| `probe_question` | long text | yes |  |  |
| `likely_root_cause` | long text | yes |  |  |
| `linked_root_cause_ids` | structured data | optional |  | If nothing is given, this becomes an empty list. |
| `linked_problem_ids` | structured data | optional |  | If nothing is given, this becomes an empty list. |
| `embedding` | AI fingerprint, used for similarity search | optional |  |  |
| `created_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |
| `updated_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |

### Table 2 — `archetypes`

The founder types a diagnosis can conclude somebody is.

*13 fields · 8 rows · identified by `archetype_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `archetype_id` | whole number | filled in automatically | the row's own id |  |
| `archetype_code` | short text, up to 20 characters | yes | no two rows may share this |  |
| `archetype_name` | short text, up to 100 characters | yes |  |  |
| `description` | long text | yes |  |  |
| `key_traits` | structured data | yes |  | If nothing is given, this becomes an empty list. |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `updated_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `assignment_criteria` | long text | optional |  |  |
| `linked_founder_dimension_ids` | structured data | optional |  | If nothing is given, this becomes an empty list. |
| `embedding` | AI fingerprint, used for similarity search | optional |  |  |
| `embedding_model` | long text | optional |  |  |
| `embedding_version` | long text | optional |  |  |
| `embedding_dimension` | whole number | optional |  |  |

**No two rows may repeat:** `archetype_code`

### Table 3 — `behaviour_patterns`

Patterns in how founders behave and communicate -- how somebody is working, rather than what they are working on.

*16 fields · 27 rows · identified by `pattern_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `pattern_id` | whole number | filled in automatically | the row's own id |  |
| `pattern_name` | short text, up to 100 characters | yes |  |  |
| `pattern_type` | short text, up to 50 characters | yes |  |  |
| `description` | long text | yes |  |  |
| `observable_signals` | structured data | yes |  | If nothing is given, this becomes an empty list. |
| `language_cues` | structured data | yes |  | If nothing is given, this becomes an empty list. |
| `what_they_say` | long text | optional |  |  |
| `what_they_mean` | long text | optional |  |  |
| `empathy_response` | long text | optional |  |  |
| `linked_root_cause_ids` | structured data | optional |  | If nothing is given, this becomes an empty list. |
| `embedding` | AI fingerprint, used for similarity search | optional |  |  |
| `created_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |
| `updated_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |
| `embedding_model` | long text | optional |  |  |
| `embedding_version` | long text | optional |  |  |
| `embedding_dimension` | whole number | optional |  |  |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `pattern_type` must be one of: **communication_style**, **stress_response**, **burnout_stage**, **language_signal**

### Table 4 — `blind_spots`

Common things founders cannot see about their own business.

*11 fields · 20 rows · identified by `blind_spot_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `blind_spot_id` | whole number | filled in automatically | the row's own id |  |
| `blind_spot_name` | short text, up to 200 characters | yes |  |  |
| `blind_spot_type` | short text, up to 50 characters | yes |  |  |
| `what_founder_says` | long text | yes |  |  |
| `what_founder_thinks` | long text | yes |  |  |
| `what_it_actually_is` | long text | yes |  |  |
| `probe_questions` | structured data | yes |  | If nothing is given, this becomes an empty list. |
| `linked_problem_ids` | structured data | optional |  | If nothing is given, this becomes an empty list. |
| `linked_root_cause_ids` | structured data | optional |  | If nothing is given, this becomes an empty list. |
| `created_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |
| `updated_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `blind_spot_type` must be one of: **external_to_internal**, **internal_to_external**

### Table 5 — `business_dimensions`

An older version of the six scoring areas. Replaced by readiness_pillars, and now empty.

*8 fields · **0 rows** — replaced by something newer · identified by `dimension_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `dimension_id` | whole number | filled in automatically | the row's own id |  |
| `dimension_code` | short text, up to 20 characters | yes | no two rows may share this |  |
| `dimension_name` | short text, up to 100 characters | yes |  |  |
| `description` | long text | yes |  |  |
| `scoring_rubric` | structured data | yes |  | If nothing is given, this becomes an empty list. |
| `display_order` | whole number | yes |  | If nothing is given, this becomes `0`. |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `updated_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |

**No two rows may repeat:** `dimension_code`

### Table 6 — `chronic_state_inference`

Rules for telling a long-running problem apart from one bad week.

*8 fields · 5 rows · identified by `chronic_state_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `chronic_state_id` | whole number | filled in automatically | the row's own id |  |
| `chronic_state` | long text | yes |  |  |
| `acute_signal_pattern_required` | long text | yes |  |  |
| `question_bank_confirmation_signals` | long text | yes |  |  |
| `diagnostic_impact` | long text | yes |  |  |
| `recommended_report_adjustment` | long text | yes |  |  |
| `source_document` | long text | optional |  | If nothing is given, this becomes `Doc 10 Part 3`. |
| `created_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |

### Table 7 — `current_problem_questions`

The short set of questions in the 'what's the problem right now' flow.

*7 fields · 12 rows · identified by `current_problem_question_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `current_problem_question_id` | whole number | filled in automatically | the row's own id |  |
| `stage_group` | short text, up to 20 characters | yes |  |  |
| `arc_position` | whole number | yes |  | If nothing is given, this becomes `0`. |
| `question_text` | long text | yes |  |  |
| `is_symptom` | yes or no | yes |  | If nothing is given, this becomes `false`. |
| `is_active` | yes or no | yes |  | If nothing is given, this becomes `true`. |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `stage_group` must be one of: **Stage 0**, **Stage 0→1**, **Stage 1→10+**

### Table 8 — `founder_dimensions`

An older way of grouping scores. Replaced, and now empty. Kept so nothing that still points at it breaks.

*10 fields · **0 rows** — replaced by something newer · identified by `dimension_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `dimension_id` | whole number | filled in automatically | the row's own id |  |
| `dimension_code` | short text, up to 20 characters | yes | no two rows may share this |  |
| `dimension_name` | short text, up to 100 characters | yes |  |  |
| `description` | long text | yes |  |  |
| `scoring_rubric` | structured data | yes |  | If nothing is given, this becomes an empty list. |
| `display_order` | whole number | yes |  | If nothing is given, this becomes `0`. |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `updated_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `dimension_type` | short text, up to 20 characters | optional |  |  |
| `why_it_matters` | long text | optional |  |  |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `dimension_type` must be one of: **categorical**, **narrative**, **behavioral_inferred**

**No two rows may repeat:** `dimension_code`

### Table 9 — `founder_dna_questions`

The Founder DNA questions -- the open-ended ones asked before the diagnosis begins.

*14 fields · 67 rows · identified by `founder_dna_question_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `founder_dna_question_id` | whole number | filled in automatically | the row's own id |  |
| `dimension_code` | short text, up to 30 characters | yes |  |  |
| `stage_group` | short text, up to 20 characters | yes |  |  |
| `format` | short text, up to 20 characters | yes |  | If nothing is given, this becomes `narrative`. |
| `question_text` | long text | yes |  |  |
| `is_active` | yes or no | yes |  | If nothing is given, this becomes `true`. |
| `arc_position` | whole number | yes |  | If nothing is given, this becomes `0`. |
| `is_closing` | yes or no | yes |  | If nothing is given, this becomes `false`. |
| `options` | structured data | optional |  |  |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `updated_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `embedding_model` | long text | optional |  |  |
| `embedding_version` | long text | optional |  |  |
| `embedding_dimension` | whole number | optional |  |  |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `stage_group` must be one of: **Stage 0**, **Stage 0→1**, **Stage 1→10+**
- `format` must be one of: **narrative**, **scenario**, **forced_choice**
- `dimension_code` must be one of: **archetype**, **core_motivation**, **origin**, **purpose_mission**, **vision**, **core_values**, **mindset_excellence**, **strengths_blind_spots**, **energy_patterns**, **stress_response**, **decision_style**, **communication_preference**, **focus_attention**, **emotional_intelligence**, **risk_appetite**

### Table 10 — `founder_stages`

The eight stages a business can be at, from 'just an idea' to 'selling up'. Each stage records what is normal at that point and how many questions a diagnosis should ask.

*14 fields · 8 rows · identified by `stage_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `stage_id` | whole number | filled in automatically | the row's own id |  |
| `stage_name` | short text, up to 100 characters | yes |  |  |
| `stage_order` | whole number | yes |  |  |
| `description` | long text | yes |  |  |
| `key_characteristics` | structured data | yes |  | If nothing is given, this becomes an empty list. |
| `min_criteria` | structured data | yes |  | If nothing is given, this becomes an empty list. |
| `max_criteria` | structured data | yes |  | If nothing is given, this becomes an empty list. |
| `top_operational_problems` | structured data | yes |  | If nothing is given, this becomes an empty list. |
| `top_psychological_challenges` | structured data | yes |  | If nothing is given, this becomes an empty list. |
| `criteria_version` | whole number | yes |  | If nothing is given, this becomes `1`. |
| `onboarding_label` | short text, up to 100 characters | optional |  |  |
| `created_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |
| `updated_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |
| `question_budget` | whole number | optional |  |  |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `question_budget` must be more than 0

### Table 11 — `frameworks`

Proven frameworks, labelled by stage, industry and underlying cause.

*15 fields · 83 rows · identified by `framework_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `framework_id` | whole number | filled in automatically | the row's own id |  |
| `framework_code` | short text, up to 30 characters | yes | no two rows may share this |  |
| `framework_name` | short text, up to 200 characters | yes |  |  |
| `category` | short text, up to 100 characters | yes |  |  |
| `what_it_is` | long text | yes |  |  |
| `problem_it_solves` | long text | yes |  |  |
| `stage_relevance` | structured data | yes |  | If nothing is given, this becomes an empty list. |
| `industry_relevance` | structured data | yes |  | If nothing is given, this becomes an empty list. |
| `how_alley_uses_it` | long text | yes |  |  |
| `linked_root_cause_ids` | structured data | yes |  | If nothing is given, this becomes an empty list. |
| `creator` | short text, up to 200 characters | optional |  |  |
| `linked_intervention_ids` | structured data | optional |  | If nothing is given, this becomes an empty list. |
| `source_reference` | short text, up to 300 characters | optional |  |  |
| `created_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |
| `updated_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |

**No two rows may repeat:** `framework_code`

### Table 12 — `industries`

The thirty industries a founder can choose from, each with its own benchmarks.

*18 fields · 30 rows · identified by `industry_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `industry_id` | whole number | filled in automatically | the row's own id |  |
| `industry_code` | short text, up to 20 characters | yes | no two rows may share this |  |
| `industry_name` | short text, up to 100 characters | yes |  |  |
| `description` | long text | yes |  |  |
| `defining_characteristics` | structured data | yes |  | If nothing is given, this becomes an empty list. |
| `top_pain_point_weights` | structured data | yes |  | If nothing is given, this becomes an empty list. |
| `key_metrics` | structured data | yes |  | If nothing is given, this becomes an empty list. |
| `red_flags` | structured data | yes |  | If nothing is given, this becomes an empty list. |
| `empathy_language` | structured data | yes |  | If nothing is given, this becomes an empty list. |
| `recommended_benchmarks` | structured data | yes |  | If nothing is given, this becomes an empty list. |
| `created_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |
| `updated_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |
| `industry_subtitle` | short text, up to 200 characters | optional |  |  |
| `why_industry_context_matters` | long text | optional |  |  |
| `top_pain_points` | structured data | optional |  | If nothing is given, this becomes an empty list. |
| `diagnostic_adjustments` | structured data | optional |  | If nothing is given, this becomes an empty list. |
| `red_flags_description` | long text | optional |  |  |
| `stage_thresholds_inr` | structured data | optional |  | If nothing is given, this becomes an empty list. |

**No two rows may repeat:** `industry_code`

### Table 13 — `industry_stage_thresholds`

What counts as small, medium or large revenue in each industry at each stage, in rupees. Early traction in textiles is not the same figure as in software.

*6 fields · 32 rows · identified by `threshold_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `threshold_id` | whole number | filled in automatically | the row's own id |  |
| `industry_id` | whole number | yes | links to **industries**; no two rows may share this |  |
| `stage_id` | whole number | yes | links to **founder_stages**; no two rows may share this |  |
| `stage_entry_criteria` | structured data | yes |  | If nothing is given, this becomes an empty list. |
| `stage_exit_criteria` | structured data | yes |  | If nothing is given, this becomes an empty list. |
| `notes` | long text | optional |  |  |

**No two rows may repeat:** `industry_id`, `stage_id`

### Table 14 — `interventions`

Suggested actions and frameworks for each problem. The report's recommendations are built from these.

*15 fields · 2,051 rows · identified by `intervention_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `intervention_id` | whole number | filled in automatically | the row's own id |  |
| `intervention_code` | short text, up to 20 characters | yes | no two rows may share this |  |
| `problem_id` | whole number | yes | links to **problems** |  |
| `root_cause_ids` | structured data | yes |  | If nothing is given, this becomes an empty list. |
| `capability_domain` | short text, up to 100 characters | yes |  |  |
| `section` | short text, up to 100 characters | yes |  |  |
| `recommended_frameworks` | structured data | yes |  | If nothing is given, this becomes an empty list. |
| `immediate_next_steps` | structured data | yes |  | If nothing is given, this becomes an empty list. |
| `framework_codes` | structured data | optional |  | If nothing is given, this becomes an empty list. |
| `stage_relevance` | structured data | optional |  | If nothing is given, this becomes an empty list. |
| `industry_relevance` | structured data | optional |  | If nothing is given, this becomes an empty list. |
| `design_principles` | structured data | optional |  | If nothing is given, this becomes an empty list. |
| `created_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |
| `updated_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |
| `secondary_root_cause_ids` | structured data | yes |  | If nothing is given, this becomes an empty list. |

**No two rows may repeat:** `intervention_code`

### Table 15 — `model_task_routing`

Which AI model does which job. Switching a model means editing a row here, not releasing code.

*6 fields · 12 rows · identified by `task`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `task` | short text, up to 50 characters | yes | the row's own id |  |
| `provider` | short text, up to 30 characters | yes |  |  |
| `model_id` | short text, up to 100 characters | yes |  |  |
| `is_active` | yes or no | yes |  | If nothing is given, this becomes `true`. |
| `notes` | long text | optional |  |  |
| `updated_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |

### Table 16 — `notification_types`

The list of notifications the product is able to send.

*6 fields · 48 rows · identified by `type`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `type` | short text, up to 50 characters | yes | the row's own id |  |
| `label` | short text, up to 100 characters | yes |  |  |
| `description` | long text | optional |  |  |
| `is_active` | yes or no | yes |  | If nothing is given, this becomes `true`. |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `email_enabled` | yes or no | yes |  | If nothing is given, this becomes `true`. |

### Table 17 — `problem_stage_mapping`

Says which problems make sense at which stage, so someone with an idea is never matched to a problem only a large company could have.

*5 fields · 553 rows · identified by `mapping_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `mapping_id` | whole number | filled in automatically | the row's own id |  |
| `problem_id` | whole number | yes | links to **problems**; no two rows may share this |  |
| `stage_id` | whole number | yes | links to **founder_stages**; no two rows may share this |  |
| `prevalence_score` | whole number | yes |  |  |
| `notes` | long text | optional |  |  |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `prevalence_score` must be at least 1

**No two rows may repeat:** `problem_id`, `stage_id`

### Table 18 — `problems`

A library of problems a founder might have. One row per problem.

*20 fields · 1,039 rows · identified by `problem_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `problem_id` | whole number | filled in automatically | the row's own id |  |
| `problem_code` | short text, up to 20 characters | yes | no two rows may share this |  |
| `problem_name` | short text, up to 200 characters | yes |  |  |
| `category` | short text, up to 100 characters | yes |  |  |
| `layer` | short text, up to 20 characters | yes |  |  |
| `description` | long text | yes |  |  |
| `severity_min` | whole number | yes |  |  |
| `severity_max` | whole number | yes |  |  |
| `symptoms` | structured data | yes |  | If nothing is given, this becomes an empty list. |
| `pillar_id` | whole number | yes | links to **readiness_pillars** |  |
| `subcategory` | short text, up to 100 characters | optional |  |  |
| `related_problem_ids` | structured data | optional |  | If nothing is given, this becomes an empty list. |
| `embedding` | AI fingerprint, used for similarity search | optional |  |  |
| `created_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |
| `updated_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |
| `embedding_model` | short text | optional |  |  |
| `embedding_version` | short text | optional |  |  |
| `embedding_dimension` | whole number | optional |  |  |
| `dimension_code` | short text, up to 40 characters | optional |  |  |
| `industry_relevance` | structured data | optional |  | If nothing is given, this becomes `["all"]`. |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `dimension_code` must be empty, or one of: **skill_stage_fit**, **time_allocation_reality**, **founder_dependency**, **problem_definition**, **customer_definition**, **competitive_awareness**, **market_sizing_reality**, **demand_reality**, **revenue_model_clarity**, **revenue_concentration**, **pricing_confidence**, **build_demand_alignment**, **execution_velocity**, **reliability_real_world**, **team_structure_role_clarity**, **decision_rights**, **hiring_repeatability**, **plan_to_vision_alignment**, **prioritization_discipline**, **institutional_memory**
- `layer` must be one of: **external**, **internal**
- `severity_max` must be at least 1
- `severity_min` must be at least 1

**No two rows may repeat:** `problem_code`

### Table 19 — `prompt_library`

The instructions we give the AI, kept as data so the wording can be improved without a code release.

*10 fields · 7 rows · identified by `prompt_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `prompt_id` | whole number | filled in automatically | the row's own id |  |
| `prompt_code` | short text, up to 50 characters | yes | no two rows may share this |  |
| `prompt_name` | short text, up to 150 characters | yes |  |  |
| `category` | short text, up to 30 characters | yes |  |  |
| `purpose` | long text | yes |  |  |
| `prompt_text` | long text | yes |  |  |
| `version` | whole number | yes |  | If nothing is given, this becomes `1`. |
| `is_active` | yes or no | yes |  | If nothing is given, this becomes `true`. |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `updated_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `category` must be one of: **diagnosis**, **report**, **chat**, **distress**, **recommendation**, **planning**, **other**

**No two rows may repeat:** `prompt_code`

### Table 20 — `psychological_state_signals`

The signs that tell us how a founder is coping. The report is only allowed to mention stress or burnout when one of these is actually present.

*12 fields · 20 rows · identified by `signal_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `signal_id` | whole number | filled in automatically | the row's own id |  |
| `state_code` | long text | yes |  |  |
| `state_name` | long text | yes |  |  |
| `signal_type` | long text | yes |  |  |
| `observable_indicator` | long text | yes |  |  |
| `example_phrases` | long text | optional |  |  |
| `score_per_instance` | whole number | yes |  |  |
| `trigger_threshold` | long text | yes |  |  |
| `protocol_adjustment` | long text | yes |  |  |
| `source_document` | long text | optional |  | If nothing is given, this becomes `Doc 10 Part 1`. |
| `is_active` | yes or no | optional |  | If nothing is given, this becomes `true`. |
| `created_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |

### Table 21 — `question_industry_mapping`

Says which questions belong to which industry and stage. A question with no row here is asked of everybody.

*7 fields · 3,630 rows · identified by `id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `id` | whole number | filled in automatically | the row's own id |  |
| `question_id` | whole number | yes | links to **questions**; no two rows may share this |  |
| `industry_code` | short text | yes | links to **industries**; no two rows may share this |  |
| `stage_group` | short text | yes | no two rows may share this |  |
| `applicability_type` | short text | yes |  |  |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `updated_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `applicability_type` must be one of: **primary**, **supporting**

**No two rows may repeat:** `question_id`, `industry_code`, `stage_group`

### Table 22 — `question_tag_mapping`

Joins questions to their labels. One question can carry several.

*3 fields · 3,506 rows · identified by `mapping_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `mapping_id` | whole number | filled in automatically | the row's own id |  |
| `question_id` | whole number | yes | links to **questions**; no two rows may share this |  |
| `tag_id` | whole number | yes | links to **question_tags**; no two rows may share this |  |

**No two rows may repeat:** `question_id`, `tag_id`

### Table 23 — `question_tags`

Short labels used to group questions.

*5 fields · 88 rows · identified by `tag_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `tag_id` | whole number | filled in automatically | the row's own id |  |
| `tag_name` | short text, up to 100 characters | yes | no two rows may share this |  |
| `tag_description` | long text | optional |  |  |
| `created_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |
| `precondition_token` | short text | optional |  | Nullable. If set (e.g. has_team, fundraising_intent), a question with this tag should only be shown when that condition is known to be true. NULL means no precondition -- do not set this on every tag automatically, only where genuinely required. |

**No two rows may repeat:** `tag_name`

### Table 24 — `questions`

Every question the diagnosis can ask. Each row holds the question itself, which of the six areas it scores, which stage it suits, and the rules about who should and should not be asked it.

*26 fields · 7,190 rows · identified by `question_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `question_id` | whole number | filled in automatically | the row's own id |  |
| `question_code` | short text, up to 100 characters | yes | no two rows may share this | The question's permanent name, such as IVA-061. Always use this to refer to a question, never the id number -- the id numbers are different in each copy of the database, but the code is the same everywhere. |
| `category` | short text, up to 100 characters | yes |  | Which of the six scoring areas this question counts towards. |
| `question_text` | long text | yes |  |  |
| `problem_id` | whole number | yes | links to **problems** |  |
| `root_cause_id` | whole number | yes | links to **root_causes** |  |
| `question_type` | short text, up to 30 characters | yes |  |  |
| `difficulty_level` | whole number | yes |  | How hard the question is to answer. Used to decide what order to ask things in. |
| `priority` | short text, up to 20 characters | yes |  | How important this question is within its area. |
| `is_distress_tagged` | yes or no | yes |  | Marks a question that is genuinely asking how the founder is coping. The report may only say somebody is stressed or burnt out on the strength of a question marked here -- not on an ordinary business question that happens to sound bleak. |
| `red_flag_pattern` | long text | optional |  | What a worrying answer looks like. |
| `green_flag_pattern` | long text | optional |  | What a healthy answer looks like. |
| `follow_up_question_id` | whole number | optional | links to **questions** | Which question to ask next if this one strikes a nerve. |
| `embedding` | AI fingerprint, used for similarity search | optional |  | A numerical fingerprint of the question's wording, used to find similar questions. |
| `created_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |
| `updated_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |
| `primary_stage_group` | short text, up to 20 characters | optional |  | Which set of questions this belongs to: idea stage, building stage, growing stage, or selling up. The selling-up set is extra rather than separate -- a founder preparing to sell gets those questions as well as the growing-stage ones. |
| `embedding_model` | short text | optional |  |  |
| `embedding_version` | short text | optional |  |  |
| `embedding_dimension` | whole number | optional |  |  |
| `industry_relevance` | structured data | optional |  | Which industries this question suits. A value of "all" means everybody. |
| `min_team_size` | short text, up to 20 characters | optional |  | The smallest team this question makes sense for. Empty means no limit, which is the permissive setting -- we only hold a question back when we know it would not apply. |
| `requires_trading` | yes or no | yes |  | Marks a question that assumes the founder has already sold something. Held back from founders who have not yet made a sale. |
| `max_team_size` | short text, up to 20 characters | optional |  | The largest team this question makes sense for. Used for questions written specifically for a founder who has not hired anybody yet. Empty means no limit. |
| `requires_operating_role` | yes or no | yes |  | Marks a question that assumes the founder runs the business day to day, rather than selling something to businesses like it. This is what separates somebody running a clinic from somebody selling software to clinics. |
| `requires_multiple_locations` | yes or no | yes |  | Marks a question that assumes more than one site or branch. |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `min_team_size` must be empty, or one of: **solo**, **2_5**, **6_10**, **11_25**, **26_plus**, **26_50**, **50_plus**
- `question_type` must be one of: **open_text**, **rating_scale**, **yes_no**, **multiple_choice**
- `priority` must be one of: **CORE**, **SUPPLEMENTARY**
- `max_team_size` must be empty, or one of: **solo**, **2_5**, **6_10**, **11_25**, **26_plus**, **26_50**, **50_plus**
- `primary_stage_group` must be one of: **Stage 0**, **Stage 0→1**, **Stage 1→10+**, **Exit**
- `difficulty_level` must be at least 1

**No two rows may repeat:** `question_code`

### Table 25 — `readiness_pillars`

The six areas we score a business on. Their weights add up to 100, so together they produce the overall Business Health Score.

*12 fields · 6 rows · identified by `pillar_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `pillar_id` | whole number | filled in automatically | the row's own id |  |
| `pillar_name` | short text, up to 100 characters | yes |  |  |
| `pillar_description` | long text | yes |  |  |
| `pillar_weightage` | decimal number | yes |  |  |
| `pillar_order` | whole number | yes |  |  |
| `created_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |
| `updated_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |
| `what_falls_under` | structured data | optional |  | If nothing is given, this becomes an empty list. |
| `score_bands` | structured data | optional |  | If nothing is given, this becomes an empty list. |
| `stage_behaviour` | structured data | optional |  | If nothing is given, this becomes an empty list. |
| `red_flag_threshold` | decimal number | optional |  |  |
| `red_flag_note` | long text | optional |  |  |

### Table 26 — `root_cause_weights`

How likely each deeper reason is at each stage. The same cause can be common early on and rare later, and this is where that difference is kept.

*5 fields · 16,256 rows · identified by `weight_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `weight_id` | whole number | filled in automatically | the row's own id |  |
| `root_cause_id` | whole number | yes | links to **root_causes**; no two rows may share this |  |
| `stage_id` | whole number | yes | links to **founder_stages**; no two rows may share this |  |
| `stage_weight` | decimal number | yes |  |  |
| `notes` | long text | optional |  |  |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `stage_weight` must be one of: **0.5**, **1.0**, **1.5**, **2.0**

**No two rows may repeat:** `root_cause_id`, `stage_id`

### Table 27 — `root_causes`

A library of the deeper reasons behind those problems -- the cause under the symptom.

*16 fields · 4,922 rows · identified by `root_cause_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `root_cause_id` | whole number | filled in automatically | the row's own id |  |
| `root_cause_code` | short text, up to 20 characters | yes | no two rows may share this |  |
| `problem_id` | whole number | yes | links to **problems** |  |
| `root_cause_name` | short text, up to 200 characters | yes |  |  |
| `root_cause_category` | short text, up to 50 characters | yes |  |  |
| `explanation` | long text | yes |  |  |
| `confidence_weight` | decimal number | yes |  |  |
| `layer` | short text, up to 20 characters | yes |  |  |
| `embedding` | AI fingerprint, used for similarity search | optional |  |  |
| `created_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |
| `updated_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |
| `primary_stage_group` | short text, up to 20 characters | optional |  |  |
| `embedding_model` | short text | optional |  |  |
| `embedding_version` | short text | optional |  |  |
| `embedding_dimension` | whole number | optional |  |  |
| `industry_relevance` | structured data | optional |  | If nothing is given, this becomes `["all"]`. |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `primary_stage_group` must be one of: **Stage 0**, **Stage 0→1**, **Stage 1→10+**
- `root_cause_category` must be one of: **Psychological**, **Knowledge**, **Behavioural**, **Strategic**, **Operational**
- `confidence_weight` must be at least 0
- `layer` must be one of: **internal**, **external**

**No two rows may repeat:** `root_cause_code`

### Table 28 — `scoring_rules`

The numbers used when marking answers -- cut-offs, weights, multipliers. Kept as data so they can be adjusted without a code release.

*9 fields · 47 rows · identified by `rule_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `rule_id` | whole number | filled in automatically | the row's own id |  |
| `rule_code` | short text, up to 50 characters | yes | no two rows may share this |  |
| `rule_name` | short text, up to 200 characters | yes |  |  |
| `rule_value` | decimal number | yes |  |  |
| `rule_description` | long text | yes |  |  |
| `source_document` | long text | yes |  |  |
| `is_active` | yes or no | yes |  | If nothing is given, this becomes `true`. |
| `created_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |
| `updated_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |

**No two rows may repeat:** `rule_code`

### Table 29 — `session_state_bands`

The overall verdicts a finished diagnosis can land in, and the caution each one carries into the report.

*10 fields · 4 rows · identified by `band_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `band_id` | whole number | filled in automatically | the row's own id |  |
| `session_state` | long text | yes |  |  |
| `score_min` | whole number | yes |  |  |
| `score_max` | whole number | optional |  |  |
| `meaning` | long text | yes |  |  |
| `closing_protocol_adjustment` | long text | yes |  |  |
| `report_framing_adjustment` | long text | yes |  |  |
| `reliability_factor` | numeric | optional |  |  |
| `source_document` | long text | optional |  | If nothing is given, this becomes `Doc 10 Part 2`. |
| `created_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |

### Table 30 — `stage_diagnosis_logic`

Extra rules that apply only at particular stages.

*9 fields · 3 rows · identified by `logic_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `logic_id` | whole number | filled in automatically | the row's own id |  |
| `stage_group` | short text, up to 20 characters | yes |  |  |
| `common_symptom` | long text | yes |  |  |
| `what_it_actually_hides` | long text | yes |  |  |
| `linked_root_cause_ids` | structured data | yes |  | If nothing is given, this becomes an empty list. |
| `display_order` | whole number | yes |  | If nothing is given, this becomes `0`. |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `updated_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `tone_guidance` | long text | optional |  |  |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `stage_group` must be one of: **Stage 0**, **Stage 0→1**, **Stage 1→10+**

### Table 31 — `support_bot_answers`

The answers the help assistant gives founders. Edited here, so help text can be improved without a code release.

*18 fields · 300 rows · identified by `question_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `question_id` | whole number | yes | the row's own id |  |
| `group_number` | whole number | yes |  |  |
| `group_slug` | long text | yes |  |  |
| `group_title` | long text | yes |  |  |
| `question` | long text | yes |  |  |
| `answer` | long text | optional |  |  |
| `answer_type` | long text | yes |  | If nothing is given, this becomes `walked`. |
| `status` | long text | yes |  | If nothing is given, this becomes `answered`. |
| `is_published` | yes or no | yes |  | If nothing is given, this becomes `false`. |
| `blocked_by` | long text | optional |  |  |
| `links` | list of values | yes |  | If nothing is given, this becomes an empty list. |
| `verified_on` | date | optional |  |  |
| `verified_how` | long text | optional |  |  |
| `finding` | long text | optional |  |  |
| `note` | long text | optional |  |  |
| `source_file` | long text | optional |  |  |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `updated_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |

### Table 32 — `visual_question_bank`

Picture-based questions. Built, but not in use yet.

*14 fields · **0 rows** — feature not switched on yet · identified by `visual_question_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `visual_question_id` | whole number | filled in automatically | the row's own id |  |
| `visual_question_code` | short text, up to 30 characters | yes | no two rows may share this |  |
| `situation_context` | long text | yes |  |  |
| `option_a_label` | short text, up to 150 characters | yes |  |  |
| `option_a_meaning` | long text | yes |  |  |
| `option_b_label` | short text, up to 150 characters | yes |  |  |
| `option_b_meaning` | long text | yes |  |  |
| `is_active` | yes or no | yes |  | If nothing is given, this becomes `false`. |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `updated_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `option_a_image_url` | long text | optional |  |  |
| `option_b_image_url` | long text | optional |  |  |
| `primary_dimension_id` | whole number | optional | links to **founder_dimensions** |  |
| `primary_stage_group` | short text, up to 20 characters | optional |  |  |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `primary_stage_group` must be one of: **Stage 0**, **Stage 0→1**, **Stage 1→10+**

**No two rows may repeat:** `visual_question_code`

---

## Group B — Signing in

Who somebody is. Handled by an outside sign-in service; we only keep the link to it, never a password.

*1 table.*

### Table 33 — `revoked_tokens`

Sign-ins that have been cancelled. Checking this list is what stops an old sign-in being reused after somebody logs out.

*3 fields · 552 rows · identified by `jti`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `jti` | short text, up to 64 characters | yes | the row's own id |  |
| `revoked_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `expires_at` | date and time | yes |  |  |

---

## Group C — The founder and their profile

Who the founder is and everything they told us before any diagnosis ran. Every later stage reads from here.

*6 tables.*

### Table 34 — `founder_context`

Background about a founder's circumstances -- where they are, what support they have around them -- rather than about the business.

*11 fields · **0 rows** — feature not switched on yet · identified by `context_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `context_id` | whole number | filled in automatically | the row's own id |  |
| `founder_id` | whole number | yes | links to **founders**; no two rows may share this |  |
| `geographic_type` | short text, up to 30 characters | optional |  |  |
| `economic_background` | short text, up to 50 characters | optional |  |  |
| `education_level` | short text, up to 50 characters | optional |  |  |
| `industry_exposure` | short text, up to 50 characters | optional |  |  |
| `language_comfort` | short text, up to 50 characters | optional |  |  |
| `network_access` | short text, up to 20 characters | optional |  |  |
| `context_notes` | long text | optional |  |  |
| `created_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |
| `updated_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `network_access` must be one of: **strong**, **moderate**, **limited**, **none**
- `economic_background` must be one of: **business_family**, **salaried**, **financial_stress**, **stable**
- `education_level` must be one of: **no_degree**, **technical**, **business**, **first_gen_graduate**
- `geographic_type` must be one of: **metro**, **tier2**, **tier3**, **rural**
- `industry_exposure` must be one of: **none**, **adjacent**, **deep_domain**, **first_gen_in_sector**
- `language_comfort` must be one of: **english_confident**, **regional_primary**, **bilingual**, **technical_only**

**No two rows may repeat:** `founder_id`

### Table 35 — `founder_dimension_profile`

Scores from the older grouping method. Replaced, and now empty.

*10 fields · **0 rows** — replaced by something newer · identified by `profile_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `profile_id` | whole number | filled in automatically | the row's own id |  |
| `founder_id` | whole number | yes | links to **founders** |  |
| `dimension_id` | whole number | yes | links to **founder_dimensions** |  |
| `is_current` | yes or no | yes |  | If nothing is given, this becomes `true`. |
| `recorded_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `internal_score` | decimal number | optional |  |  |
| `display_value` | long text | optional |  |  |
| `confidence_score` | decimal number | optional |  |  |
| `source` | short text, up to 30 characters | optional |  |  |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `source` must be one of: **onboarding**, **settings_update**, **behavioral_tracking**, **diagnosis_session**

### Table 36 — `founder_memory`

Things Ally has learned about a founder and should still know next time they talk.

*18 fields · 15 rows · identified by `memory_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `memory_id` | short text | yes | the row's own id |  |
| `founder_id` | whole number | yes | links to **founders** |  |
| `memory_type` | short text | yes |  |  |
| `content` | long text | yes |  |  |
| `key` | short text | optional |  |  |
| `retention` | short text | yes |  |  |
| `status` | short text | yes |  | If nothing is given, this becomes `active`. |
| `importance` | whole number | yes |  | If nothing is given, this becomes `0`. |
| `tags` | structured data | yes |  | If nothing is given, this becomes an empty list. |
| `session_id` | whole number | optional |  |  |
| `expires_at` | date and time | optional |  |  |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `updated_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `created_by` | short text | yes |  |  |
| `updated_by` | short text | yes |  |  |
| `access_count` | whole number | yes |  | If nothing is given, this becomes `0`. |
| `accessed_at` | date and time | optional |  |  |
| `archived_at` | date and time | optional |  |  |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `status` must be one of: **active**, **archived**
- `importance` must be at least 0
- `retention` must be one of: **permanent**, **temporary**, **session**
- `memory_type` must be one of: **working**, **long_term**, **session**, **strategic**, **preference**

### Table 37 — `founder_memory_events`

A history of how that memory changed, so any remembered fact can be traced back to where it came from.

*9 fields · 15 rows · identified by `event_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `event_id` | whole number | filled in automatically | the row's own id |  |
| `memory_id` | short text | yes |  |  |
| `founder_id` | whole number | yes | links to **founders** |  |
| `event_type` | short text | yes |  |  |
| `timestamp` | date and time | yes |  |  |
| `actor` | short text | yes |  |  |
| `details` | structured data | yes |  | If nothing is given, this becomes an empty list. |
| `correlation_id` | short text | optional |  |  |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `event_type` must be one of: **created**, **updated**, **accessed**, **archived**, **expired**

### Table 38 — `founder_settings`

A founder's own preferences in the app.

*10 fields · **0 rows** — in real use; empty only in this copy (live copy holds 3) · identified by `founder_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `founder_id` | whole number | yes | the row's own id; links to **founders** |  |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `updated_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `daily_reminders` | yes or no | yes |  | If nothing is given, this becomes `true`. |
| `reminder_time` | short text, up to 5 characters | yes |  | If nothing is given, this becomes `09:00`. |
| `task_reminders` | yes or no | yes |  | If nothing is given, this becomes `true`. |
| `meeting_reminders` | yes or no | yes |  | If nothing is given, this becomes `true`. |
| `goal_reminders` | yes or no | yes |  | If nothing is given, this becomes `true`. |
| `session_timeout_minutes` | whole number | yes |  | If nothing is given, this becomes `60`. |
| `login_notifications` | yes or no | yes |  | If nothing is given, this becomes `true`. |

### Table 39 — `founders`

The founder. One row per person who signs up, holding their details, everything they told us during onboarding, their plan, and markers for which parts of the journey they have finished. The widest table we have, at 69 columns.

*69 fields · 34 rows · identified by `founder_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `founder_id` | whole number | filled in automatically | the row's own id |  |
| `user_id` | unique id | yes | no two rows may share this | Links this founder to their sign-in. We never store a password ourselves. |
| `full_name` | short text, up to 200 characters | yes |  |  |
| `email` | short text, up to 200 characters | yes | no two rows may share this |  |
| `plan_type` | short text, up to 20 characters | yes |  | If nothing is given, this becomes `free`. |
| `diagnosis_used` | yes or no | yes |  | If nothing is given, this becomes `false`. |
| `profile_completed` | yes or no | yes |  | Whether onboarding is finished. Worked out from which answers this particular founder was required to give, never set by hand. |
| `onboarding_version` | short text, up to 20 characters | yes |  | If nothing is given, this becomes `v2.1-final`. |
| `diagnosis_locked_at` | date and time | optional |  | When the diagnosis was locked, after which answers can no longer be changed. |
| `onboarding_completed_at` | date and time | optional |  |  |
| `consent_version` | short text, up to 20 characters | optional |  |  |
| `data_retention_expires_at` | date and time | optional |  | When this founder's data becomes due for deletion under our retention policy. |
| `deletion_requested_at` | date and time | optional |  | When deletion was asked for. |
| `deletion_scheduled_at` | date and time | optional |  | When it becomes due, after the cooling-off period. |
| `founder_motivation` | long text | optional |  |  |
| `working_relationship` | short text, up to 100 characters | optional |  |  |
| `support_preferences` | structured data | optional |  | If nothing is given, this becomes an empty list. |
| `experience_level` | short text, up to 100 characters | optional |  |  |
| `emotional_state` | structured data | optional |  | If nothing is given, this becomes an empty list. |
| `adaptive_reflection` | long text | optional |  |  |
| `adaptive_question_id` | short text, up to 20 characters | optional |  |  |
| `decision_making_style` | short text, up to 100 characters | optional |  |  |
| `building_summary` | long text | optional |  |  |
| `problem_statement` | long text | optional |  |  |
| `customer_segment` | structured data | optional |  | If nothing is given, this becomes an empty list. |
| `customer_segment_other` | short text, up to 200 characters | optional |  |  |
| `industry` | short text, up to 100 characters | optional |  |  |
| `industry_mapped_id` | whole number | optional | links to **industries** |  |
| `current_challenges` | structured data | optional |  | If nothing is given, this becomes an empty list. |
| `goal_90_day` | long text | optional |  |  |
| `vision_1_year` | long text | optional |  |  |
| `team_size` | short text, up to 50 characters | optional |  | Team size, as a band rather than an exact number. Deliberately not required to finish onboarding: everybody who signed up before we started asking has this empty, and anything reading it has to cope with 'we don't know' anyway. |
| `current_revenue` | short text, up to 50 characters | optional |  | Monthly revenue, as a band. Only asked of founders far enough along to have any -- somebody still testing an idea has none to report, so we stop asking and stop requiring it. |
| `business_model` | short text, up to 100 characters | optional |  |  |
| `website` | short text, up to 500 characters | optional |  |  |
| `linkedin_url` | short text, up to 300 characters | optional |  |  |
| `social_profiles` | structured data | optional |  | If nothing is given, this becomes an empty list. |
| `preferred_language` | short text, up to 10 characters | optional |  | If nothing is given, this becomes `en`. |
| `notification_preferences` | structured data | optional |  | If nothing is given, this becomes `{"in_app_all": true, "email_reminders": true, "email_report_ready": true}`. |
| `created_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |
| `updated_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |
| `tour_seen_at` | date and time | optional |  |  |
| `stage_id` | whole number | optional | links to **founder_stages** | Which stage the founder is at. This decides which set of questions their diagnosis draws from. |
| `processing_restricted_at` | date and time | optional |  | Filled in when a founder asks us to stop processing their data with AI. While it is set, nothing that would call an AI on their behalf will run. |
| `phone` | short text, up to 20 characters | optional |  |  |
| `business_name` | short text, up to 200 characters | optional |  |  |
| `status` | short text, up to 20 characters | yes |  | If nothing is given, this becomes `active`. |
| `last_active_at` | date and time | optional |  |  |
| `admin_notes` | long text | optional |  |  |
| `credits_balance` | whole number | yes |  | If nothing is given, this becomes `0`. |
| `monthly_credits` | whole number | yes |  | If nothing is given, this becomes `0`. |
| `bonus_credits` | whole number | yes |  | If nothing is given, this becomes `0`. |
| `credits_expires_at` | date and time | optional |  |  |
| `credits_renewal_date` | date and time | optional |  |  |
| `monthly_credit_allowance` | whole number | yes |  | If nothing is given, this becomes `0`. |
| `first_impression` | structured data | optional |  |  |
| `first_impression_at` | date and time | optional |  |  |
| `deletion_executed_at` | date and time | optional |  | When it actually happened. Kept apart from the date above so 'due' and 'done' can never be confused. |
| `avatar_url` | short text, up to 500 characters | optional |  |  |
| `product_description` | long text | optional |  | What the founder says the business is, in their own words. The system reads this to work out whether they run the business or supply it. |
| `founder_reality_signals` | structured data | optional |  | The five yes/no answers about the founder themselves. |
| `business_reality_signals` | structured data | optional |  | The five yes/no answers about the business. Only asked once there is a business -- there is nothing to assess at idea stage. |
| `invisible_gaps` | structured data | optional |  | Which of the listed blind spots the founder said rang true. |
| `current_challenges_other` | short text, up to 200 characters | optional |  |  |
| `founder_dna_completed_at` | date and time | optional |  | When the Founder DNA stage was finished. The diagnosis will not start until this is filled in. |
| `founder_dna_resolved_dimensions` | structured data | yes |  | Which of the fifteen traits have been settled so far. |
| `current_problem_completed_at` | date and time | optional |  |  |
| `avatar_storage_path` | short text, up to 500 characters | optional |  |  |
| `cognito_sub` | short text, up to 64 characters | optional | no two rows may share this |  |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `current_revenue` must be one of: **pre_revenue**, **under_1L**, **1L_5L**, **5L_25L**, **25L_1Cr**, **above_1Cr**
- `team_size` must be one of: **solo**, **2_5**, **6_10**, **11_25**, **26_plus**, **26_50**, **50_plus**
- `plan_type` must be one of: **free**, **basic**, **starter**, **pro**, **enterprise**
- `experience_level` must be one of: **first_time**, **one_company**, **serial**, **investor**, **mentor**, **executive**
- `business_model` must be one of: **B2B**, **B2C**, **B2B2C**, **marketplace**, **D2C**, **other**
- `emotional_state` must be a list, and may only contain: **excited**, **inspired**, **confident**, **curious**, **overwhelmed**, **stuck**, **determined**, **hopeful**
- `status` must be one of: **active**, **inactive**, **suspended**, **banned**
- `credits_balance` must be at least 0
- `monthly_credits` must be at least 0
- `bonus_credits` must be at least 0
- `monthly_credit_allowance` must be at least 0
- `working_relationship` must be one of: **coach**, **cofounder**, **strategist**, **accountability**, **brainstorm**, **research**

**No two rows may repeat:** `user_id`; `cognito_sub`; `email`

---

## Group D — Chat with Ally

The Ally Chat conversations, the messages inside them, and the running count of how much of a founder's allowance they have used.

*5 tables.*

### Table 40 — `conversations`

One chat with Ally -- the thread itself, plus how much of the founder's allowance it has used.

*16 fields · **0 rows** — in real use; empty only in this copy (live copy holds 74) · identified by `conversation_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `conversation_id` | whole number | filled in automatically | the row's own id |  |
| `founder_id` | whole number | yes | links to **founders** |  |
| `conversation_type` | short text, up to 20 characters | yes |  |  |
| `status` | short text, up to 20 characters | yes |  | If nothing is given, this becomes `active`. |
| `is_locked` | yes or no | yes |  | If nothing is given, this becomes `false`. |
| `message_count` | whole number | yes |  | If nothing is given, this becomes `0`. |
| `title` | short text, up to 200 characters | optional |  |  |
| `locked_at` | date and time | optional |  |  |
| `lock_reason` | short text, up to 100 characters | optional |  |  |
| `last_message_at` | date and time | optional |  |  |
| `created_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |
| `updated_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |
| `external_id` | short text, up to 64 characters | yes | no two rows may share this |  |
| `unread_count` | whole number | yes |  | If nothing is given, this becomes `0`. |
| `token_stats` | structured data | yes |  | If nothing is given, this becomes an empty list. |
| `metadata` | structured data | yes |  | If nothing is given, this becomes an empty list. |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `status` must be one of: **active**, **completed**, **archived**, **deleted**
- `conversation_type` must be one of: **chat**, **diagnosis**

**No two rows may repeat:** `external_id`

### Table 41 — `daily_token_usage`

Daily totals of AI usage, used for working out what it costs us.

*5 fields · **0 rows** — in real use; empty only in this copy (live copy holds 13) · identified by `founder_id`, `usage_date`, `source`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `founder_id` | whole number | yes | the row's own id; links to **founders** |  |
| `usage_date` | date | yes | the row's own id |  |
| `tokens_used` | whole number | yes |  | If nothing is given, this becomes `0`. |
| `updated_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `source` | short text, up to 16 characters | yes | the row's own id | If nothing is given, this becomes `chat`. |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `tokens_used` must be at least 0

### Table 42 — `file_uploads`

Files a founder has attached, and whether we have finished reading them.

*21 fields · **0 rows** — in real use; empty only in this copy (live copy holds 39) · identified by `upload_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `upload_id` | whole number | filled in automatically | the row's own id |  |
| `founder_id` | whole number | yes | links to **founders** |  |
| `conversation_id` | whole number | yes | links to **conversations** |  |
| `file_name` | short text, up to 300 characters | yes |  |  |
| `file_type` | short text, up to 150 characters | yes |  |  |
| `file_size_bytes` | whole number | yes |  |  |
| `storage_path` | short text, up to 500 characters | optional |  |  |
| `upload_category` | short text, up to 20 characters | yes |  |  |
| `is_active` | yes or no | yes |  | If nothing is given, this becomes `true`. |
| `message_id` | whole number | optional |  |  |
| `storage_url` | long text | optional |  |  |
| `created_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |
| `external_id` | short text, up to 64 characters | yes | no two rows may share this |  |
| `status` | short text, up to 20 characters | yes |  | If nothing is given, this becomes `active`. |
| `checksum` | short text, up to 64 characters | yes |  |  |
| `updated_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `archived_at` | date and time | optional |  |  |
| `deleted_at` | date and time | optional |  |  |
| `tags` | structured data | yes |  | If nothing is given, this becomes an empty list. |
| `extra` | structured data | yes |  | If nothing is given, this becomes an empty list. |
| `content` | bytea | optional |  |  |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `upload_category` must be one of: **file**, **image**
- `status` must be one of: **active**, **archived**, **deleted**

**No two rows may repeat:** `external_id`

### Table 43 — `messages`

Every individual message in a chat, from the founder and from Ally. Stored in monthly blocks so the table stays quick as it grows.

*13 fields · **0 rows** — in real use; empty only in this copy (live copy holds 133 across its monthly blocks) · identified by `message_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `message_id` | whole number | filled in automatically | the row's own id |  |
| `conversation_id` | whole number | yes | links to **conversations** |  |
| `founder_id` | whole number | yes | links to **founders** |  |
| `role` | short text, up to 20 characters | yes |  |  |
| `content` | long text | yes |  |  |
| `token_count` | whole number | optional |  |  |
| `message_type` | short text, up to 30 characters | yes |  | If nothing is given, this becomes `text`. |
| `metadata` | structured data | optional |  | If nothing is given, this becomes an empty list. |
| `is_edited` | yes or no | yes |  | If nothing is given, this becomes `false`. |
| `edited_at` | date and time | optional |  |  |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `ai_reasoning` | long text | optional |  |  |
| `confidence_score` | decimal number | optional |  |  |

### Table 44 — `user_token_usage`

How much chat a founder has used each day. This is what their plan's chat allowance is measured against.

*10 fields · **0 rows** — feature not switched on yet · identified by `usage_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `usage_id` | whole number | filled in automatically | the row's own id |  |
| `founder_id` | whole number | yes | links to **founders**; no two rows may share this |  |
| `usage_date` | date | yes | no two rows may share this |  |
| `tokens_used` | whole number | yes |  | If nothing is given, this becomes `0`. |
| `tokens_limit` | whole number | yes |  |  |
| `plan_type` | short text, up to 20 characters | yes |  |  |
| `limit_reached` | yes or no | yes |  | If nothing is given, this becomes `false`. |
| `reset_at` | date and time | yes |  |  |
| `limit_reached_at` | date and time | optional |  |  |
| `created_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |

**No two rows may repeat:** `founder_id`, `usage_date`

---

## Group E — Looking things up

The documents Ally can search when it needs background, broken into small pieces so a search can find the right passage rather than the whole file.

*3 tables.*

### Table 45 — `rag_chunks`

Those same documents cut into small pieces. The pieces are what a search actually matches against, not the whole document.

*10 fields · **0 rows** — in real use; empty only in this copy (live copy holds 379) · identified by `chunk_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `chunk_id` | whole number | filled in automatically | the row's own id |  |
| `document_id` | whole number | yes | links to **rag_documents**; no two rows may share this |  |
| `chunk_index` | whole number | yes | no two rows may share this |  |
| `chunk_text` | long text | yes |  |  |
| `embedding` | AI fingerprint, used for similarity search | yes |  |  |
| `embedding_model` | short text, up to 100 characters | yes |  | If nothing is given, this becomes `text-embedding-3-small`. |
| `is_active` | yes or no | yes |  | If nothing is given, this becomes `true`. |
| `chunk_token_count` | whole number | optional |  |  |
| `metadata_tags` | structured data | optional |  | If nothing is given, this becomes an empty list. |
| `created_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |

**No two rows may repeat:** `document_id`, `chunk_index`

### Table 46 — `rag_documents`

The documents Ally is able to look things up in.

*13 fields · **0 rows** — in real use; empty only in this copy (live copy holds 46) · identified by `document_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `document_id` | whole number | filled in automatically | the row's own id |  |
| `document_name` | short text, up to 300 characters | yes |  |  |
| `document_type` | short text, up to 50 characters | yes |  |  |
| `review_status` | short text, up to 30 characters | yes |  | If nothing is given, this becomes `pending`. |
| `is_active` | yes or no | yes |  | If nothing is given, this becomes `true`. |
| `source_label` | short text, up to 200 characters | optional |  |  |
| `content_summary` | long text | optional |  |  |
| `industry_tag` | short text, up to 100 characters | optional |  |  |
| `stage_relevance` | short text, up to 50 characters | optional |  |  |
| `reviewed_by` | short text, up to 100 characters | optional |  |  |
| `created_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |
| `updated_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |
| `knowledge_domain` | long text | optional |  |  |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `review_status` must be one of: **pending**, **approved**, **rejected**
- `document_type` must be one of: **client_report**, **case_study**, **consultant_note**, **playbook**, **service_offering**, **external_insight**
- `knowledge_domain` must be empty, or one of: **founder_knowledge**, **goxl_knowledge**, **business_resources**, **learning_content**

### Table 47 — `rag_retrieval_log`

What was looked up and what came back, kept so the search can be improved.

*12 fields · **0 rows** — feature not switched on yet · identified by `log_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `log_id` | whole number | filled in automatically | the row's own id |  |
| `query_text` | long text | yes |  |  |
| `retrieved_table` | short text, up to 50 characters | yes |  |  |
| `retrieved_ids` | structured data | yes |  | If nothing is given, this becomes an empty list. |
| `similarity_scores` | structured data | yes |  | If nothing is given, this becomes an empty list. |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `founder_id` | whole number | optional | links to **founders** |  |
| `session_id` | whole number | optional | links to **sessions** |  |
| `conversation_id` | whole number | optional | links to **conversations** |  |
| `message_id` | whole number | optional |  |  |
| `top_result_id` | whole number | optional |  |  |
| `top_similarity_score` | decimal number | optional |  |  |

---

## Group F — Permission and privacy

What a founder has agreed to, when they agreed to it, and the machinery that honours it if they change their mind or ask to be deleted.

*7 tables.*

### Table 48 — `audit_logs`

A permanent record of actions taken on founder data. Stored in monthly blocks.

*9 fields · **0 rows** — in real use; empty only in this copy (live copy holds 8 across its monthly blocks) · identified by `log_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `log_id` | whole number | filled in automatically | the row's own id |  |
| `founder_id` | whole number | optional | links to **founders** |  |
| `action` | short text, up to 50 characters | yes |  |  |
| `entity_type` | short text, up to 50 characters | optional |  |  |
| `entity_id` | whole number | optional |  |  |
| `action_details` | structured data | optional |  | If nothing is given, this becomes an empty list. |
| `ip_address` | short text, up to 45 characters | yes |  |  |
| `browser` | long text | optional |  |  |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |

### Table 49 — `consent_history`

Every change to those agreements, never deleted. Withdrawing permission does not erase the record that it was once given.

*10 fields · **0 rows** — in real use; empty only in this copy (live copy holds 7) · identified by `history_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `history_id` | whole number | filled in automatically | the row's own id |  |
| `founder_id` | whole number | yes | links to **founders** |  |
| `action` | short text, up to 30 characters | yes |  |  |
| `consent_type` | short text, up to 30 characters | yes |  |  |
| `new_value` | yes or no | yes |  |  |
| `privacy_policy_version` | short text, up to 20 characters | yes |  |  |
| `ip_address` | short text, up to 45 characters | yes |  |  |
| `previous_value` | yes or no | optional |  |  |
| `browser` | long text | optional |  |  |
| `created_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `action` must be one of: **accepted**, **rejected**, **withdrawn**, **updated**, **re_consented**

### Table 50 — `consents`

What a founder has agreed to right now.

*14 fields · **0 rows** — in real use; empty only in this copy (live copy holds 7) · identified by `consent_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `consent_id` | whole number | filled in automatically | the row's own id |  |
| `founder_id` | whole number | yes | links to **founders**; no two rows may share this |  |
| `privacy_policy_version` | short text, up to 20 characters | yes |  |  |
| `terms_version` | short text, up to 20 characters | yes |  |  |
| `cookie_consent` | yes or no | yes |  | If nothing is given, this becomes `false`. |
| `analytics` | yes or no | yes |  | If nothing is given, this becomes `false`. |
| `marketing` | yes or no | yes |  | If nothing is given, this becomes `false`. |
| `functional` | yes or no | yes |  | If nothing is given, this becomes `true`. |
| `diagnosis_data_consent` | yes or no | yes |  | If nothing is given, this becomes `false`. |
| `ip_address` | short text, up to 45 characters | yes |  |  |
| `consented_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `browser` | long text | optional |  |  |
| `created_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |
| `updated_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |

**No two rows may repeat:** `founder_id`

### Table 51 — `cookie_preferences`

Cookie choices.

*12 fields · **0 rows** — feature not switched on yet · identified by `preference_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `preference_id` | whole number | filled in automatically | the row's own id |  |
| `necessary` | yes or no | yes |  | If nothing is given, this becomes `true`. |
| `analytics` | yes or no | yes |  | If nothing is given, this becomes `false`. |
| `marketing` | yes or no | yes |  | If nothing is given, this becomes `false`. |
| `functional` | yes or no | yes |  | If nothing is given, this becomes `false`. |
| `banner_shown` | yes or no | yes |  | If nothing is given, this becomes `false`. |
| `founder_id` | whole number | optional | links to **founders** |  |
| `session_token` | short text, up to 200 characters | optional |  |  |
| `banner_action` | short text, up to 20 characters | optional |  |  |
| `created_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |
| `updated_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |
| `ip_address` | short text, up to 45 characters | optional |  |  |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `banner_action` must be one of: **accepted_all**, **rejected_all**, **customised**

### Table 52 — `data_deletion_requests`

Requests to delete an account, and where each one is: waiting for a code, inside its cooling-off period, being processed, finished, or cancelled.

*12 fields · **0 rows** — feature not switched on yet · identified by `deletion_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `deletion_id` | whole number | filled in automatically | the row's own id |  |
| `founder_id` | whole number | yes | links to **founders**; no two rows may share this |  |
| `requested_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `otp_verified` | yes or no | yes |  | If nothing is given, this becomes `false`. |
| `status` | short text, up to 20 characters | yes |  | If nothing is given, this becomes `pending_otp`. |
| `confirmation_email_sent` | yes or no | yes |  | If nothing is given, this becomes `false`. |
| `grace_period_ends_at` | date and time | optional |  |  |
| `otp_verified_at` | date and time | optional |  |  |
| `cancellation_requested_at` | date and time | optional |  |  |
| `deletion_completed_at` | date and time | optional |  |  |
| `data_types_deleted` | structured data | optional |  | If nothing is given, this becomes an empty list. |
| `created_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `status` must be one of: **pending_otp**, **grace_period**, **processing**, **completed**, **cancelled**

**No two rows may repeat:** `founder_id`

### Table 53 — `founder_consents`

The permission records the diagnosis actually checks before it will start: terms, privacy, the separate permission to run a diagnosis, and age confirmation.

*9 fields · 31 rows · identified by `consent_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `consent_id` | short text, up to 64 characters | yes | the row's own id |  |
| `founder_id` | whole number | yes | links to **founders** |  |
| `terms_version` | short text, up to 20 characters | yes |  |  |
| `privacy_version` | short text, up to 20 characters | yes |  |  |
| `agree_terms` | yes or no | yes |  |  |
| `agree_diagnosis` | yes or no | yes |  |  |
| `consented_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `age_confirmed` | yes or no | optional |  |  |
| `ip_address` | short text, up to 45 characters | optional |  |  |

### Table 54 — `privacy_requests`

Requests from founders to see, correct or export their data, and how far each one has got.

*12 fields · **0 rows** — in real use; empty only in this copy (live copy holds 42) · identified by `request_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `request_id` | whole number | filled in automatically | the row's own id |  |
| `founder_id` | whole number | yes | links to **founders** |  |
| `request_type` | short text, up to 30 characters | yes |  |  |
| `status` | short text, up to 20 characters | yes |  | If nothing is given, this becomes `pending`. |
| `requested_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `request_details` | long text | optional |  |  |
| `processed_by` | short text, up to 100 characters | optional |  |  |
| `processing_notes` | long text | optional |  |  |
| `rejection_reason` | long text | optional |  |  |
| `due_by` | date and time | optional |  |  |
| `completed_at` | date and time | optional |  |  |
| `created_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `status` must be one of: **pending**, **in_progress**, **completed**, **rejected**
- `request_type` must be one of: **view_data**, **download_data**, **correct_data**, **withdraw_consent**, **restrict_processing**, **portability**, **delete_account**, **cancel_deletion**, **email_change**, **grievance**

---

## Group G — The business around the product

Plans and payments, notifications, bookings, discount codes, feature switches and the launch controls. Everything that surrounds the product rather than sitting inside it.

*20 tables.*

### Table 55 — `broadcast_reads`

Who has read which broadcast.

*3 fields · **0 rows** — feature not switched on yet · identified by `broadcast_id`, `founder_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `broadcast_id` | short text, up to 64 characters | yes | the row's own id; links to **broadcasts** |  |
| `founder_id` | whole number | yes | the row's own id; links to **founders** |  |
| `read_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |

### Table 56 — `broadcasts`

Messages sent to many founders at once.

*11 fields · **0 rows** — feature not switched on yet · identified by `broadcast_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `broadcast_id` | short text, up to 64 characters | yes | the row's own id |  |
| `title` | short text, up to 200 characters | yes |  |  |
| `body` | long text | yes |  |  |
| `severity` | short text, up to 20 characters | yes |  | If nothing is given, this becomes `info`. |
| `audience` | short text, up to 30 characters | yes |  | If nothing is given, this becomes `all`. |
| `audience_plan` | short text, up to 30 characters | optional |  |  |
| `starts_at` | date and time | optional |  |  |
| `ends_at` | date and time | optional |  |  |
| `active` | yes or no | yes |  | If nothing is given, this becomes `true`. |
| `created_by` | whole number | yes |  |  |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `severity` must be one of: **info**, **warning**, **critical**
- `audience` must be one of: **all**, **plan**, **active**, **suspended**

### Table 57 — `calendar_connections`

Outside calendars a founder has connected to Ally.

*11 fields · **0 rows** — feature not switched on yet · identified by `connection_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `connection_id` | short text, up to 64 characters | yes | the row's own id |  |
| `founder_id` | whole number | yes | links to **founders**; no two rows may share this |  |
| `provider` | short text, up to 20 characters | yes | no two rows may share this | If nothing is given, this becomes `google`. |
| `account_email` | short text, up to 320 characters | yes |  | If nothing is given, this becomes ``. |
| `access_token_encrypted` | long text | yes |  | If nothing is given, this becomes ``. |
| `refresh_token_encrypted` | long text | yes |  | If nothing is given, this becomes ``. |
| `token_expires_at` | date and time | optional |  |  |
| `status` | short text, up to 20 characters | yes |  | If nothing is given, this becomes `active`. |
| `last_error` | long text | yes |  | If nothing is given, this becomes ``. |
| `connected_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `updated_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |

**No two rows may repeat:** `founder_id`, `provider`

### Table 58 — `coupon_redemptions`

Who used which discount code, and when.

*8 fields · **0 rows** — feature not switched on yet · identified by `redemption_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `redemption_id` | whole number | filled in automatically | the row's own id |  |
| `coupon_id` | whole number | yes | links to **coupons** |  |
| `founder_id` | whole number | yes | links to **founders** |  |
| `payment_id` | whole number | yes | links to **payments**; no two rows may share this |  |
| `status` | short text, up to 10 characters | yes |  | If nothing is given, this becomes `pending`. |
| `discount_inr` | whole number | yes |  |  |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `confirmed_at` | date and time | optional |  |  |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `status` must be one of: **pending**, **confirmed**, **released**

**No two rows may repeat:** `payment_id`

### Table 59 — `coupons`

Discount codes and the rules attached to them.

*15 fields · **0 rows** — feature not switched on yet · identified by `coupon_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `coupon_id` | whole number | filled in automatically | the row's own id |  |
| `code` | short text, up to 40 characters | yes |  |  |
| `description` | long text | optional |  |  |
| `discount_type` | short text, up to 10 characters | yes |  |  |
| `discount_value` | whole number | yes |  |  |
| `applies_to` | list of values | optional |  |  |
| `max_redemptions` | whole number | optional |  |  |
| `max_per_founder` | whole number | yes |  | If nothing is given, this becomes `1`. |
| `valid_from` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `valid_until` | date and time | yes |  |  |
| `is_active` | yes or no | yes |  | If nothing is given, this becomes `true`. |
| `created_by_admin_id` | whole number | optional |  |  |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `updated_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `trial_days` | whole number | optional |  |  |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `discount_type` must be one of: **percent**, **fixed**
- `discount_value` must be at least 1
- `max_per_founder` must be at least 1
- `CHECK ((valid_until > valid_from))`
- `max_redemptions` must be at least 1
- `trial_days` must be at least 1

### Table 60 — `credit_transactions`

A running list of every credit added, spent or adjusted. It means a balance can be explained, not just shown.

*10 fields · **0 rows** — in real use; empty only in this copy (live copy holds 60) · identified by `id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `id` | whole number | filled in automatically | the row's own id |  |
| `user_id` | whole number | yes | links to **founders** |  |
| `admin_id` | whole number | yes |  |  |
| `type` | short text, up to 20 characters | yes |  |  |
| `amount` | whole number | yes |  |  |
| `balance_before` | whole number | yes |  |  |
| `balance_after` | whole number | yes |  |  |
| `reason` | long text | yes |  |  |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `bucket` | short text, up to 10 characters | yes |  | If nothing is given, this becomes `bonus`. |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `balance_after` must be at least 0
- `type` must be one of: **add**, **remove**, **set**, **bonus**, **expire**, **renew**, **consume**
- `bucket` must be one of: **monthly**, **bonus**

### Table 61 — `direct_signup_capacity`

How many sign-up places are still free. The public sign-up page checks this before letting somebody in.

*3 fields · 1 rows · identified by `id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `id` | yes or no | yes | the row's own id | If nothing is given, this becomes `true`. |
| `remaining` | whole number | yes |  | If nothing is given, this becomes `0`. |
| `updated_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `CHECK (id)`
- `remaining` must be at least 0

### Table 62 — `discovery_calls`

Booked calls, their time slots and their status.

*21 fields · **0 rows** — in real use; empty only in this copy (live copy holds 8) · identified by `call_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `call_id` | whole number | filled in automatically | the row's own id |  |
| `founder_id` | whole number | yes | links to **founders** |  |
| `status` | short text, up to 20 characters | yes |  | If nothing is given, this becomes `pending`. |
| `scheduled_at` | date and time | yes |  |  |
| `duration_minutes` | whole number | yes |  | If nothing is given, this becomes `30`. |
| `timezone` | short text, up to 100 characters | yes |  | If nothing is given, this becomes `Asia/Kolkata`. |
| `reminder_sent_24h` | yes or no | yes |  | If nothing is given, this becomes `false`. |
| `reminder_sent_1h` | yes or no | yes |  | If nothing is given, this becomes `false`. |
| `meeting_link` | short text, up to 500 characters | optional |  |  |
| `goxml_host` | short text, up to 100 characters | optional |  |  |
| `booking_source` | short text, up to 50 characters | optional |  |  |
| `report_id` | whole number | optional |  |  |
| `notes_pre_call` | long text | optional |  |  |
| `notes_post_call` | long text | optional |  |  |
| `cancelled_at` | date and time | optional |  |  |
| `cancellation_reason` | long text | optional |  |  |
| `rescheduled_from_call_id` | whole number | optional | links to **discovery_calls** |  |
| `completed_at` | date and time | optional |  |  |
| `created_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |
| `updated_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |
| `is_priority` | yes or no | yes |  | If nothing is given, this becomes `false`. |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `status` must be one of: **pending**, **confirmed**, **completed**, **cancelled**, **rescheduled**, **no_show**

### Table 63 — `feature_flag_overrides`

The same switches, set differently for one founder. This is how a new feature is tried on a few people first.

*5 fields · **0 rows** — feature not switched on yet · identified by `key`, `founder_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `key` | short text, up to 60 characters | yes | the row's own id; links to **feature_flags** |  |
| `founder_id` | whole number | yes | the row's own id; links to **founders** |  |
| `enabled` | yes or no | yes |  |  |
| `updated_by` | whole number | optional |  |  |
| `updated_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |

### Table 64 — `feature_flags`

Switches that turn features on and off for everybody at once.

*5 fields · **0 rows** — in real use; empty only in this copy (live copy holds 1) · identified by `key`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `key` | short text, up to 60 characters | yes | the row's own id |  |
| `description` | long text | yes |  | If nothing is given, this becomes ``. |
| `enabled` | yes or no | yes |  | If nothing is given, this becomes `false`. |
| `updated_by` | whole number | optional |  |  |
| `updated_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |

### Table 65 — `gateway_plans`

The payment provider's own plan records, matched to ours. One row per combination of provider, plan and price, so a recurring payment is set up against the right one instead of creating a duplicate every time.

*6 fields · **0 rows** — feature not switched on yet · identified by `gateway_plan_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `gateway_plan_id` | short text, up to 200 characters | yes | the row's own id |  |
| `gateway` | short text, up to 50 characters | yes | no two rows may share this |  |
| `plan_tier` | short text, up to 20 characters | yes | no two rows may share this |  |
| `amount_inr` | whole number | yes | no two rows may share this |  |
| `period` | short text, up to 20 characters | yes | no two rows may share this |  |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |

**No two rows may repeat:** `gateway`, `plan_tier`, `amount_inr`, `period`

### Table 66 — `launch_state`

Where the public launch has got to -- armed, counting down, launched or stopped -- and how many launches have happened.

*11 fields · 1 rows · identified by `id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `id` | whole number | yes | the row's own id |  |
| `state` | short text, up to 20 characters | yes |  | If nothing is given, this becomes `open`. |
| `countdown_seconds` | whole number | yes |  | If nothing is given, this becomes `10`. |
| `countdown_started_at` | date and time | optional |  |  |
| `countdown_ends_at` | date and time | optional |  |  |
| `launched_at` | date and time | optional |  |  |
| `launched_by` | whole number | optional |  |  |
| `updated_by` | whole number | optional |  |  |
| `updated_at` | date and time | optional |  |  |
| `launch_count` | whole number | yes |  | If nothing is given, this becomes `0`. |
| `max_launches` | whole number | yes |  | If nothing is given, this becomes `3`. |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `countdown_seconds` must be at least 3
- `CHECK ((id = 1))`
- `launch_count` must be at least 0
- `state` must be one of: **open**, **armed**, **counting**, **launched**
- `CHECK ((launch_count <= max_launches))`
- `max_launches` must be at least 1

### Table 67 — `notifications`

Notifications waiting for, or already sent to, a founder.

*14 fields · **0 rows** — in real use; empty only in this copy (live copy holds 7) · identified by `notification_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `notification_id` | whole number | filled in automatically | the row's own id |  |
| `founder_id` | whole number | yes | links to **founders** |  |
| `type` | short text, up to 50 characters | yes | links to **notification_types** |  |
| `channel` | short text, up to 20 characters | yes |  |  |
| `title` | short text, up to 200 characters | yes |  |  |
| `body` | long text | yes |  |  |
| `is_read` | yes or no | yes |  | If nothing is given, this becomes `false`. |
| `action_url` | short text, up to 500 characters | optional |  |  |
| `read_at` | date and time | optional |  |  |
| `sent_at` | date and time | optional |  |  |
| `metadata` | structured data | optional |  | If nothing is given, this becomes an empty list. |
| `created_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |
| `dedup_key` | short text, up to 200 characters | optional |  |  |
| `dismissed_at` | date and time | optional |  |  |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `channel` must be one of: **in_app**, **email**

### Table 68 — `payments`

Payment attempts, and whether each one worked.

*20 fields · **0 rows** — feature not switched on yet · identified by `payment_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `payment_id` | whole number | filled in automatically | the row's own id |  |
| `founder_id` | whole number | yes | links to **founders** |  |
| `amount_inr` | decimal number | yes |  |  |
| `currency` | short text, up to 5 characters | yes |  | If nothing is given, this becomes `INR`. |
| `status` | short text, up to 20 characters | yes |  |  |
| `payment_gateway` | short text, up to 50 characters | yes |  |  |
| `subscription_id` | whole number | optional | links to **subscriptions** |  |
| `gateway_payment_id` | short text, up to 200 characters | optional |  |  |
| `gateway_order_id` | short text, up to 200 characters | optional |  |  |
| `invoice_url` | long text | optional |  |  |
| `invoice_number` | short text, up to 50 characters | optional |  |  |
| `failure_reason` | long text | optional |  |  |
| `paid_at` | date and time | optional |  |  |
| `refunded_at` | date and time | optional |  |  |
| `created_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |
| `coupon_id` | whole number | optional | links to **coupons** |  |
| `list_amount_inr` | decimal number | optional |  |  |
| `discount_inr` | decimal number | optional |  |  |
| `plan_tier` | short text, up to 20 characters | optional |  |  |
| `gateway_subscription_id` | short text, up to 200 characters | optional |  |  |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `status` must be one of: **pending**, **success**, **failed**, **refunded**

### Table 69 — `plan_call_usage`

Calls used up against a plan's allowance.

*4 fields · **0 rows** — in real use; empty only in this copy (live copy holds 6) · identified by `founder_id`, `period`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `founder_id` | whole number | yes | the row's own id; links to **founders** |  |
| `period` | short text, up to 7 characters | yes | the row's own id |  |
| `free_calls_used` | whole number | yes |  | If nothing is given, this becomes `0`. |
| `updated_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `free_calls_used` must be at least 0

### Table 70 — `report_shares`

Secret links that let a founder show their report to somebody who does not have an account.

*10 fields · **0 rows** — in real use; empty only in this copy (live copy holds 22) · identified by `share_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `share_id` | whole number | filled in automatically | the row's own id |  |
| `founder_id` | whole number | yes | links to **founders** |  |
| `report_id` | whole number | yes |  |  |
| `share_token` | short text, up to 200 characters | yes | no two rows may share this |  |
| `share_url` | long text | yes |  |  |
| `expires_at` | date and time | yes |  | If nothing is given, this becomes `(now() + '30 days'::interval)`. |
| `is_active` | yes or no | yes |  | If nothing is given, this becomes `true`. |
| `access_count` | whole number | yes |  | If nothing is given, this becomes `0`. |
| `last_accessed_at` | date and time | optional |  |  |
| `created_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |

**No two rows may repeat:** `share_token`

### Table 71 — `subscriptions`

A founder's plan and where its billing stands.

*16 fields · **0 rows** — feature not switched on yet · identified by `subscription_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `subscription_id` | whole number | filled in automatically | the row's own id |  |
| `founder_id` | whole number | yes | links to **founders** |  |
| `plan_type` | short text, up to 20 characters | yes |  |  |
| `status` | short text, up to 20 characters | yes |  |  |
| `started_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `billing_cycle` | short text, up to 20 characters | optional |  |  |
| `amount_inr` | decimal number | optional |  |  |
| `expires_at` | date and time | optional |  |  |
| `cancelled_at` | date and time | optional |  |  |
| `cancellation_reason` | long text | optional |  |  |
| `trial_ends_at` | date and time | optional |  |  |
| `payment_gateway` | short text, up to 50 characters | optional |  |  |
| `gateway_subscription_id` | short text, up to 200 characters | optional |  |  |
| `created_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |
| `updated_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |
| `reminder_sent_at` | date and time | optional |  |  |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `plan_type` must be one of: **free**, **basic**, **starter**, **pro**, **enterprise**
- `billing_cycle` must be one of: **monthly**, **annual**, **one_time**
- `status` must be one of: **active**, **cancelled**, **expired**, **paused**, **trial**, **halted**

### Table 72 — `unbilled_usage`

Usage that has happened but has not been charged for yet.

*9 fields · **0 rows** — feature not switched on yet · identified by `id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `id` | whole number | filled in automatically | the row's own id |  |
| `founder_id` | whole number | yes |  |  |
| `tokens` | whole number | yes |  |  |
| `credits_owed` | whole number | yes |  |  |
| `source` | short text, up to 30 characters | yes |  | If nothing is given, this becomes `chat`. |
| `error` | long text | yes |  |  |
| `resolved` | yes or no | yes |  | If nothing is given, this becomes `false`. |
| `resolved_at` | date and time | optional |  |  |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |

### Table 73 — `waitlist_registrations`

People on the waiting list, and whether they have been approved.

*19 fields · 1 rows · identified by `registration_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `registration_id` | whole number | filled in automatically | the row's own id |  |
| `email` | short text, up to 255 characters | yes |  |  |
| `full_name` | short text, up to 200 characters | yes |  |  |
| `company` | short text, up to 200 characters | optional |  |  |
| `role_title` | short text, up to 120 characters | optional |  |  |
| `stage` | short text, up to 60 characters | optional |  |  |
| `note` | long text | optional |  |  |
| `source` | short text, up to 60 characters | optional |  |  |
| `status` | short text, up to 12 characters | yes |  | If nothing is given, this becomes `pending`. |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `decided_at` | date and time | optional |  |  |
| `decided_by_admin_id` | whole number | optional |  |  |
| `decided_by_email` | short text, up to 255 characters | optional |  |  |
| `decision_reason` | long text | optional |  |  |
| `auth_user_id` | unique id | optional |  |  |
| `access_granted_at` | date and time | optional |  |  |
| `approval_email_sent_at` | date and time | optional |  |  |
| `ip_address` | short text, up to 45 characters | optional |  |  |
| `user_agent` | long text | optional |  |  |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `status` must be one of: **pending**, **approved**, **rejected**

### Table 74 — `waitlist_slot_openings`

Batches of waiting-list places opened up by an admin.

*6 fields · **0 rows** — feature not switched on yet · identified by `opening_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `opening_id` | whole number | filled in automatically | the row's own id |  |
| `slots_opened` | whole number | yes |  |  |
| `approved_count` | whole number | yes |  | If nothing is given, this becomes `0`. |
| `opened_by_admin_id` | whole number | optional |  |  |
| `opened_by_email` | short text, up to 255 characters | yes |  |  |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `slots_opened` must be more than 0
- `approved_count` must be at least 0

---

## Group H — Staff tools and monitoring

Records only staff can see, and the measurements behind the admin panel. No founder can reach anything in this group.

*7 tables.*

### Table 75 — `admin_audit_log`

A permanent record of what staff did in the admin panel.

*13 fields · **0 rows** — in real use; empty only in this copy (live copy holds 9) · identified by `event_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `event_id` | short text, up to 64 characters | yes | the row's own id |  |
| `admin_id` | whole number | yes |  |  |
| `admin_email` | short text, up to 200 characters | yes |  |  |
| `admin_role` | short text, up to 20 characters | yes |  |  |
| `action` | short text, up to 80 characters | yes |  |  |
| `resource` | short text, up to 120 characters | yes |  |  |
| `target_user_id` | whole number | optional |  |  |
| `old_value` | long text | optional |  |  |
| `new_value` | long text | optional |  |  |
| `ip_address` | short text, up to 45 characters | optional |  |  |
| `result` | short text, up to 20 characters | yes |  | If nothing is given, this becomes `success`. |
| `reason` | long text | optional |  |  |
| `timestamp` | date and time | yes |  | If nothing is given, this becomes the current date and time. |

### Table 76 — `admin_notes`

Staff notes about a founder. Founders can never see these.

*9 fields · **0 rows** — feature not switched on yet · identified by `note_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `note_id` | whole number | filled in automatically | the row's own id |  |
| `founder_id` | whole number | yes | links to **founders** |  |
| `created_by` | short text, up to 100 characters | yes |  |  |
| `note_type` | short text, up to 30 characters | yes |  |  |
| `note_content` | long text | yes |  |  |
| `is_pinned` | yes or no | yes |  | If nothing is given, this becomes `false`. |
| `linked_call_id` | whole number | optional | links to **discovery_calls** |  |
| `created_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |
| `updated_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `note_type` must be one of: **general**, **pre_call**, **post_call**, **risk_flag**, **opportunity**, **follow_up**

### Table 77 — `analytics_events`

Records of how the product is being used. Stored in monthly blocks.

*10 fields · **0 rows** — feature not switched on yet · identified by `event_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `event_id` | whole number | filled in automatically | the row's own id |  |
| `founder_id` | whole number | optional | links to **founders** |  |
| `event_name` | short text, up to 100 characters | yes |  |  |
| `event_category` | short text, up to 50 characters | yes |  |  |
| `properties` | structured data | optional |  | If nothing is given, this becomes an empty list. |
| `session_id` | short text, up to 100 characters | optional |  |  |
| `device_type` | short text, up to 20 characters | optional |  |  |
| `platform` | short text, up to 20 characters | optional |  |  |
| `ip_address` | short text, up to 45 characters | optional |  |  |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |

### Table 78 — `founder_feedback`

Feedback a founder sent us, and what they were looking at when they sent it.

*11 fields · **0 rows** — in real use; empty only in this copy (live copy holds 4) · identified by `feedback_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `feedback_id` | whole number | filled in automatically | the row's own id |  |
| `founder_id` | whole number | yes | links to **founders** |  |
| `feedback_type` | short text, up to 30 characters | yes |  |  |
| `collected_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `session_id` | whole number | optional | links to **sessions** |  |
| `report_id` | whole number | optional | links to **founder_reports** |  |
| `intervention_id` | whole number | optional | links to **interventions** |  |
| `rating` | whole number | optional |  |  |
| `outcome_text` | long text | optional |  |  |
| `outcome_metrics` | structured data | optional |  | If nothing is given, this becomes an empty list. |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `rating` must be at least 1
- `feedback_type` must be one of: **report_rating**, **recommendation_helpful**, **outcome_30day**, **outcome_60day**, **outcome_90day**, **general**, **diagnosis_rating**

### Table 79 — `llm_call_log`

Every request we make to an AI model: which job it was for, which model answered, how much text was involved, how long it took and what it cost. This is the only place real speed and spend figures can be read.

*13 fields · 637 rows · identified by `call_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `call_id` | whole number | yes | the row's own id |  |
| `task` | short text, up to 50 characters | yes |  |  |
| `provider` | short text, up to 30 characters | yes |  |  |
| `model_id` | short text, up to 100 characters | yes |  |  |
| `status` | short text, up to 20 characters | yes |  |  |
| `input_tokens` | whole number | optional |  |  |
| `output_tokens` | whole number | optional |  |  |
| `latency_ms` | whole number | optional |  | How long the AI took to answer, in thousandths of a second. Any real figure we quote about speed comes from here. |
| `estimated_cost_usd` | decimal number | optional |  | What that one request cost, in dollars. Added up to give cost per founder and per job. |
| `founder_id` | whole number | optional |  |  |
| `session_id` | whole number | optional |  |  |
| `error` | long text | optional |  |  |
| `created_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |

### Table 80 — `support_bot_misses`

Questions the help assistant could not answer, so the missing answers can be written.

*6 fields · **0 rows** — feature not switched on yet · identified by `miss_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `miss_id` | whole number | filled in automatically | the row's own id |  |
| `founder_id` | whole number | yes | links to **founders** |  |
| `question` | long text | yes |  |  |
| `reason` | short text, up to 40 characters | yes |  |  |
| `asked_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |

### Table 81 — `webhook_logs`

Messages sent to us by outside services, and what we did with each one.

*13 fields · 3 rows · identified by `log_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `log_id` | whole number | filled in automatically | the row's own id |  |
| `source` | short text, up to 50 characters | yes |  |  |
| `event_type` | short text, up to 100 characters | yes |  |  |
| `gateway_event_id` | short text, up to 200 characters | yes | no two rows may share this |  |
| `payload` | structured data | yes |  |  |
| `status` | short text, up to 20 characters | yes |  | If nothing is given, this becomes `received`. |
| `retry_count` | whole number | yes |  | If nothing is given, this becomes `0`. |
| `founder_id` | whole number | optional | links to **founders** |  |
| `related_entity` | short text, up to 50 characters | optional |  |  |
| `related_entity_id` | whole number | optional |  |  |
| `error_message` | long text | optional |  |  |
| `processed_at` | date and time | optional |  |  |
| `created_at` | date and time | optional |  | If nothing is given, this becomes the current date and time. |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `status` must be one of: **received**, **processing**, **processed**, **failed**
- `source` must be one of: **razorpay**, **calendly**, **stripe**, **supabase**, **other**

**No two rows may repeat:** `gateway_event_id`

---

## Group I — The diagnosis itself

The live diagnosis and everything it produces. This is the heart of the product: how far a diagnosis has got, every answer and its mark, the conclusions drawn, and the two reports written from them.

*10 tables.*

### Table 82 — `answers`

Every answer a founder gave, marked green, amber or red, together with the reasoning behind the mark.

*14 fields · 552 rows · identified by `answer_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `answer_id` | whole number | filled in automatically | the row's own id |  |
| `session_id` | whole number | yes | links to **sessions** |  |
| `founder_id` | whole number | yes | links to **founders** |  |
| `question_id` | whole number | yes | links to **questions** |  |
| `answer_text` | long text | yes |  |  |
| `is_follow_up` | yes or no | yes |  | If nothing is given, this becomes `false`. |
| `is_distress_flagged` | yes or no | yes |  | If nothing is given, this becomes `false`. |
| `answered_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `score` | decimal number | optional |  |  |
| `score_label` | short text, up to 20 characters | optional |  |  |
| `triggered_follow_up_id` | whole number | optional | links to **questions** |  |
| `root_cause_hypothesis_id` | whole number | optional | links to **root_causes** |  |
| `confirmation_status` | short text, up to 15 characters | optional |  | If nothing is given, this becomes `not_tested`. |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `confirmation_status` must be one of: **confirmed**, **unconfirmed**, **not_tested**
- `score` must be one of: **0**, **1**, **2**
- `score_label` must be one of: **green**, **amber**, **red**, **not_applicable**

### Table 83 — `current_problem_answers`

Answers from the 'what's the problem right now' flow.

*6 fields · 80 rows · identified by `current_problem_answer_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `current_problem_answer_id` | whole number | filled in automatically | the row's own id |  |
| `founder_id` | whole number | yes | links to **founders** |  |
| `current_problem_question_id` | whole number | yes | links to **current_problem_questions** |  |
| `answer_text` | long text | yes |  |  |
| `answered_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |

### Table 84 — `detected_root_causes`

The final ranked list of deeper causes for one diagnosis.

*13 fields · 120 rows · identified by `detection_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `detection_id` | whole number | filled in automatically | the row's own id |  |
| `session_id` | whole number | yes | links to **sessions** |  |
| `founder_id` | whole number | yes | links to **founders** |  |
| `root_cause_id` | whole number | yes | links to **root_causes** |  |
| `final_weighted_score` | decimal number | yes |  |  |
| `is_top_finding` | yes or no | yes |  | If nothing is given, this becomes `false`. |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `category_risk_score` | decimal number | optional |  |  |
| `confirmation_status` | short text, up to 15 characters | optional |  |  |
| `confirmation_multiplier` | decimal number | optional |  |  |
| `stage_probability` | decimal number | optional |  |  |
| `industry_probability` | decimal number | optional |  |  |
| `rank` | whole number | optional |  |  |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `confirmation_status` must be one of: **confirmed**, **unconfirmed**, **not_tested**

### Table 85 — `founder_dna_answers`

Answers to the Founder DNA questions. These are what settle each of the fifteen traits.

*6 fields · 361 rows · identified by `founder_dna_answer_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `founder_dna_answer_id` | whole number | filled in automatically | the row's own id |  |
| `founder_id` | whole number | yes | links to **founders** |  |
| `founder_dna_question_id` | whole number | yes | links to **founder_dna_questions** |  |
| `answer_text` | long text | yes |  |  |
| `answered_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |

### Table 86 — `founder_reports`

The report the founder reads: scores, verdicts, the written explanation, and the actions it suggests.

*22 fields · 15 rows · identified by `report_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `report_id` | whole number | filled in automatically | the row's own id |  |
| `founder_id` | whole number | yes | links to **founders** |  |
| `session_id` | whole number | yes | links to **sessions** |  |
| `report_type` | short text, up to 30 characters | yes |  | If nothing is given, this becomes `full_diagnosis`. |
| `distress_acknowledged_first` | yes or no | yes |  | If nothing is given, this becomes `false`. |
| `is_active` | yes or no | yes |  | If nothing is given, this becomes `true`. |
| `generated_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `updated_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `confirm_actions` | structured data | yes |  | If nothing is given, this becomes an empty list. |
| `solve_actions` | structured data | yes |  | If nothing is given, this becomes an empty list. |
| `title` | short text, up to 255 characters | optional |  |  |
| `summary` | long text | optional |  |  |
| `founder_dna` | structured data | optional |  |  |
| `business_dna` | structured data | optional |  |  |
| `insights` | structured data | optional |  | If nothing is given, this becomes an empty list. |
| `top_root_cause_ids` | structured data | optional |  | If nothing is given, this becomes an empty list. |
| `recommended_intervention_ids` | structured data | optional |  | If nothing is given, this becomes an empty list. |
| `session_state_at_generation` | short text, up to 30 characters | optional |  |  |
| `narrative_snapshot` | structured data | optional |  |  |
| `pdf_storage_key` | long text | optional |  |  |
| `pdf_requested_at` | date and time | optional |  |  |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `report_type` must be one of: **full_diagnosis**, **founder_dna**, **business_dna**

### Table 87 — `founder_visual_choices`

Answers to picture-based questions. Built, but not in use yet.

*6 fields · **0 rows** — feature not switched on yet · identified by `choice_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `choice_id` | whole number | filled in automatically | the row's own id |  |
| `founder_id` | whole number | yes | links to **founders** |  |
| `visual_question_id` | whole number | yes | links to **visual_question_bank** |  |
| `chosen_option` | short text, up to 1 characters | yes |  |  |
| `answered_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `chosen_option` must be one of: **A**, **B**

### Table 88 — `internal_intelligence_reports`

A second report on the same diagnosis, for staff only. Founders cannot see it.

*14 fields · 15 rows · identified by `internal_report_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `internal_report_id` | whole number | filled in automatically | the row's own id |  |
| `founder_id` | whole number | yes | links to **founders** |  |
| `session_id` | whole number | yes | links to **sessions** |  |
| `flagged_for_review` | yes or no | yes |  | If nothing is given, this becomes `false`. |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `updated_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `report_id` | whole number | optional | links to **founder_reports** |  |
| `psychological_state` | short text, up to 30 characters | optional |  |  |
| `distress_signals` | structured data | optional |  | If nothing is given, this becomes an empty list. |
| `internal_notes` | long text | optional |  |  |
| `blind_spot_ids` | structured data | optional |  | If nothing is given, this becomes an empty list. |
| `behaviour_pattern_ids` | structured data | optional |  | If nothing is given, this becomes an empty list. |
| `reviewed_by` | short text, up to 100 characters | optional |  |  |
| `reviewed_at` | date and time | optional |  |  |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `psychological_state` must be one of: **stable**, **significantly_guarded**, **high_distress**

### Table 89 — `session_context_facts`

Things learned during this one diagnosis only -- for example, that a question about staff does not apply to this founder. Deliberately never saved onto their profile: it changes the rest of this diagnosis and nothing beyond it.

*6 fields · **0 rows** — empty is normal; only filled while a diagnosis runs · identified by `id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `id` | whole number | filled in automatically | the row's own id |  |
| `session_id` | short text | yes |  |  |
| `token` | short text | yes |  |  |
| `value` | short text | yes |  |  |
| `learned_from_answer_id` | whole number | optional |  |  |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |

### Table 90 — `sessions`

One diagnosis. This row holds how far it has got, and it is what the engine reads to work out the next question to ask.

*24 fields · 23 rows · identified by `session_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `session_id` | whole number | filled in automatically | the row's own id |  |
| `founder_id` | whole number | yes | links to **founders** |  |
| `status` | short text, up to 20 characters | yes |  | If nothing is given, this becomes `in_progress`. |
| `questions_answered_count` | whole number | yes |  | How many questions have been answered so far. Worked out from the answers themselves rather than counted separately, so the two can never disagree. |
| `category_risk_scores` | structured data | yes |  | If nothing is given, this becomes an empty list. |
| `session_distress_score` | decimal number | yes |  | If nothing is given, this becomes `0`. |
| `distress_mode_triggered` | yes or no | yes |  | If nothing is given, this becomes `false`. |
| `started_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `last_activity_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `updated_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `data_quality_status` | short text, up to 15 characters | yes |  | If nothing is given, this becomes `unreviewed`. |
| `current_category` | short text, up to 50 characters | optional |  |  |
| `current_question_id` | whole number | optional | links to **questions** |  |
| `session_state` | short text, up to 30 characters | optional |  | If nothing is given, this becomes `stable`. |
| `founder_stage_id` | whole number | optional | links to **founder_stages** |  |
| `founder_industry_id` | whole number | optional | links to **industries** |  |
| `completed_at` | date and time | optional |  |  |
| `overall_confidence_score` | decimal number | optional |  | Outer-layer rolled-up confidence (0-100), derived from inner-layer per-question scoring (answers.score) and the 4-factor weighted root cause ranking. Drives routing_state. |
| `routing_state` | short text, up to 20 characters | optional |  | continue (<60%) = keep asking questions. validate (60-80%) = present hypothesis to founder for confirmation. generate_report (>80%) = sufficient confidence to produce the Founder Clarity Report. |
| `reviewed_by` | short text, up to 100 characters | optional |  |  |
| `reviewed_at` | date and time | optional |  |  |
| `training_notes` | long text | optional |  |  |
| `reprompted_question_id` | whole number | optional |  |  |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `data_quality_status` must be one of: **unreviewed**, **approved**, **rejected**
- `session_state` must be one of: **stable**, **significantly_guarded**, **high_distress**
- `status` must be one of: **in_progress**, **completed**, **abandoned**
- `CHECK (((overall_confidence_score >= (0)::numeric) AND (overall_confidence_score <= (100)::numeric)))`
- `routing_state` must be one of: **continue**, **validate**, **generate_report**, **distress_support**, **monitor**

### Table 91 — `stage_assessments`

What stage we judged the business to be at. Earlier judgements are kept, so a re-assessment does not erase what we thought before.

*9 fields · 6 rows · identified by `assessment_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `assessment_id` | whole number | filled in automatically | the row's own id |  |
| `founder_id` | whole number | yes | links to **founders** |  |
| `stage_id` | whole number | yes | links to **founder_stages** |  |
| `is_current` | yes or no | yes |  | If nothing is given, this becomes `true`. |
| `assessed_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `session_id` | whole number | optional | links to **sessions** |  |
| `confidence_score` | decimal number | optional |  |  |
| `assessment_basis` | long text | optional |  |  |

---

## Group J — What the founder does next

What happens after the report: plans, goals, tasks, reminders, daily actions and the longer-term vision work.

*13 tables.*

### Table 92 — `achievements`

Milestones a founder has unlocked.

*8 fields · **0 rows** — feature not switched on yet · identified by `achievement_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `achievement_id` | short text, up to 64 characters | yes | the row's own id |  |
| `founder_id` | whole number | yes | links to **founders** |  |
| `title` | short text, up to 200 characters | yes |  |  |
| `description` | long text | yes |  | If nothing is given, this becomes ``. |
| `category` | short text, up to 50 characters | yes |  | If nothing is given, this becomes ``. |
| `occurred_on` | short text, up to 50 characters | yes |  | If nothing is given, this becomes ``. |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `updated_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |

### Table 93 — `daily_actions`

The 'plan your day' list -- what a founder means to do today, and whether it got done.

*14 fields · **0 rows** — feature not switched on yet · identified by `action_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `action_id` | whole number | filled in automatically | the row's own id |  |
| `founder_id` | whole number | yes | links to **founders** |  |
| `action_date` | date | yes |  | If nothing is given, this becomes `CURRENT_DATE`. |
| `title` | short text, up to 255 characters | yes |  |  |
| `priority` | short text, up to 20 characters | yes |  | If nothing is given, this becomes `medium`. |
| `is_completed` | yes or no | yes |  | If nothing is given, this becomes `false`. |
| `source` | short text, up to 30 characters | yes |  | If nothing is given, this becomes `manual`. |
| `display_order` | whole number | yes |  | If nothing is given, this becomes `0`. |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `updated_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `description` | long text | optional |  |  |
| `due_date` | date | optional |  |  |
| `completed_at` | date and time | optional |  |  |
| `linked_intervention_id` | whole number | optional | links to **interventions** |  |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `priority` must be one of: **high**, **medium**, **low**
- `source` must be one of: **manual**, **ai_generated**, **report_recommendation**

### Table 94 — `founder_daily_quotes`

The two lines chosen for each founder each night.

*6 fields · **0 rows** — feature not switched on yet · identified by `founder_id`, `quote_date`, `surface`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `founder_id` | whole number | yes | the row's own id; links to **founders** |  |
| `quote_date` | date | yes | the row's own id |  |
| `surface` | short text, up to 20 characters | yes | the row's own id |  |
| `quote_id` | short text, up to 64 characters | yes |  |  |
| `source` | short text, up to 20 characters | yes |  | If nothing is given, this becomes `fallback`. |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `surface` must be one of: **compass**, **plan**

### Table 95 — `founder_goals`

Goals a founder set outside of a formal plan.

*7 fields · **0 rows** — feature not switched on yet · identified by `goal_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `goal_id` | short text, up to 64 characters | yes | the row's own id |  |
| `founder_id` | whole number | yes | links to **founders** |  |
| `title` | short text, up to 200 characters | yes |  |  |
| `subtitle` | long text | yes |  | If nothing is given, this becomes ``. |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `updated_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `completed_at` | date and time | optional |  |  |

### Table 96 — `framework_usage`

Which frameworks a founder has already used, so better ones can be suggested next time.

*4 fields · **0 rows** — feature not switched on yet · identified by `founder_id`, `framework_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `founder_id` | whole number | yes | the row's own id; links to **founders** |  |
| `framework_id` | short text, up to 64 characters | yes | the row's own id |  |
| `last_used_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `note` | long text | yes |  | If nothing is given, this becomes ``. |

### Table 97 — `planning_goals`

Goals inside a plan.

*12 fields · **0 rows** — in real use; empty only in this copy (live copy holds 32) · identified by `goal_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `goal_id` | short text, up to 64 characters | yes | the row's own id |  |
| `plan_id` | short text, up to 64 characters | yes | links to **planning_plans** |  |
| `founder_id` | whole number | yes |  |  |
| `title` | short text, up to 200 characters | yes |  |  |
| `description` | long text | yes |  | If nothing is given, this becomes ``. |
| `status` | short text, up to 20 characters | yes |  | If nothing is given, this becomes `todo`. |
| `priority` | short text, up to 10 characters | yes |  | If nothing is given, this becomes `medium`. |
| `target_date` | date | optional |  |  |
| `source` | short text, up to 20 characters | yes |  | If nothing is given, this becomes `manual`. |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `updated_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `completed_at` | date and time | optional |  |  |

### Table 98 — `planning_plans`

A plan a founder is working through. It can be started from their diagnosis.

*7 fields · **0 rows** — in real use; empty only in this copy (live copy holds 26) · identified by `plan_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `plan_id` | short text, up to 64 characters | yes | the row's own id |  |
| `founder_id` | whole number | yes | links to **founders** |  |
| `title` | short text, up to 200 characters | yes |  |  |
| `description` | long text | yes |  | If nothing is given, this becomes ``. |
| `status` | short text, up to 20 characters | yes |  | If nothing is given, this becomes `active`. |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `updated_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |

### Table 99 — `planning_reminders`

Reminders attached to a task.

*12 fields · **0 rows** — feature not switched on yet · identified by `reminder_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `reminder_id` | short text, up to 64 characters | yes | the row's own id |  |
| `task_id` | short text, up to 64 characters | yes | links to **planning_tasks** |  |
| `plan_id` | short text, up to 64 characters | yes |  |  |
| `founder_id` | whole number | yes |  |  |
| `remind_at` | date and time | yes |  |  |
| `channel` | short text, up to 20 characters | yes |  | If nothing is given, this becomes `in_app`. |
| `status` | short text, up to 20 characters | yes |  | If nothing is given, this becomes `scheduled`. |
| `note` | long text | yes |  | If nothing is given, this becomes ``. |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `updated_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `sent_at` | date and time | optional |  |  |
| `source` | short text, up to 20 characters | yes |  | If nothing is given, this becomes `manual`. |

### Table 100 — `planning_tasks`

Tasks under a goal, with their status and due dates.

*16 fields · **0 rows** — in real use; empty only in this copy (live copy holds 35) · identified by `task_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `task_id` | short text, up to 64 characters | yes | the row's own id |  |
| `goal_id` | short text, up to 64 characters | yes | links to **planning_goals** |  |
| `plan_id` | short text, up to 64 characters | yes |  |  |
| `founder_id` | whole number | yes |  |  |
| `title` | short text, up to 200 characters | yes |  |  |
| `status` | short text, up to 20 characters | yes |  | If nothing is given, this becomes `todo`. |
| `priority` | short text, up to 10 characters | yes |  | If nothing is given, this becomes `medium`. |
| `due_date` | date | optional |  |  |
| `source` | short text, up to 20 characters | yes |  | If nothing is given, this becomes `manual`. |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `updated_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `completed_at` | date and time | optional |  |  |
| `due_time` | time without time zone | optional |  |  |
| `calendar_event_id` | short text, up to 256 characters | optional |  |  |
| `calendar_sync_status` | short text, up to 20 characters | yes |  | If nothing is given, this becomes `skipped`. |
| `reminder_minutes_before` | whole number | optional |  |  |

### Table 101 — `suggestion_feedback`

Whether a suggestion was useful, used to make later ones better.

*6 fields · **0 rows** — in real use; empty only in this copy (live copy holds 1) · identified by `feedback_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `feedback_id` | short text, up to 64 characters | yes | the row's own id |  |
| `suggestion_id` | short text, up to 64 characters | yes | links to **suggestions** |  |
| `founder_id` | whole number | yes | links to **founders** |  |
| `feedback_type` | short text, up to 20 characters | yes |  |  |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `note` | long text | optional |  |  |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `feedback_type` must be one of: **pending**, **accepted**, **dismissed**, **ignored**

### Table 102 — `suggestions`

Suggestions made to a founder, each with the reason behind it.

*18 fields · **0 rows** — in real use; empty only in this copy (live copy holds 147) · identified by `suggestion_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `suggestion_id` | short text, up to 64 characters | yes | the row's own id |  |
| `conversation_id` | short text, up to 64 characters | yes | links to **conversations** |  |
| `founder_id` | whole number | yes | links to **founders** |  |
| `suggestion_type` | short text, up to 30 characters | yes |  |  |
| `title` | long text | yes |  |  |
| `body` | long text | yes |  |  |
| `priority` | short text, up to 10 characters | yes |  |  |
| `source` | short text, up to 20 characters | yes |  |  |
| `reason_code` | short text, up to 50 characters | yes |  |  |
| `reason_description` | long text | yes |  |  |
| `dedup_key` | short text, up to 200 characters | yes |  |  |
| `created_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `updated_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `status` | short text, up to 20 characters | yes |  | If nothing is given, this becomes `active`. |
| `feedback` | short text, up to 20 characters | yes |  | If nothing is given, this becomes `pending`. |
| `relevance_score` | decimal number | yes |  | If nothing is given, this becomes `0`. |
| `rank` | whole number | optional |  |  |
| `meta_data` | structured data | yes |  | If nothing is given, this becomes an empty list. |

**Only these values are allowed.** The database itself refuses anything else, so these lists cannot drift out of step with the code:

- `status` must be one of: **active**, **archived**, **deleted**
- `feedback` must be one of: **pending**, **accepted**, **dismissed**, **ignored**
- `suggestion_type` must be one of: **follow_up**, **clarification**, **missing_information**, **summarization**, **attachment_review**, **link_discussion**, **continue_conversation**, **goal_reminder**
- `priority` must be one of: **low**, **medium**, **high**, **critical**
- `source` must be one of: **conversation**, **ai_response**, **attachment**, **link**, **context**, **system**

### Table 103 — `vision_summary`

The finished result of that exercise, pulled together.

*5 fields · **0 rows** — feature not switched on yet · identified by `founder_id`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `founder_id` | whole number | yes | the row's own id; links to **founders** |  |
| `target` | short text, up to 100 characters | yes |  | If nothing is given, this becomes ``. |
| `current` | short text, up to 100 characters | yes |  | If nothing is given, this becomes ``. |
| `unit` | short text, up to 100 characters | yes |  | If nothing is given, this becomes ``. |
| `updated_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |

### Table 104 — `vision_territories`

The separate parts of the Vision exercise.

*9 fields · **0 rows** — feature not switched on yet · identified by `founder_id`, `territory`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `founder_id` | whole number | yes | the row's own id; links to **founders** |  |
| `territory` | short text, up to 20 characters | yes | the row's own id |  |
| `statement` | long text | yes |  | If nothing is given, this becomes ``. |
| `tag1` | short text, up to 100 characters | yes |  | If nothing is given, this becomes ``. |
| `tag2` | short text, up to 100 characters | yes |  | If nothing is given, this becomes ``. |
| `updated_at` | date and time | yes |  | If nothing is given, this becomes the current date and time. |
| `image_url` | long text | optional |  |  |
| `image_storage_path` | long text | optional |  |  |
| `completed_at` | date and time | optional |  |  |

---

## Group K — Housekeeping

Not information about founders or the product. One row recording which version of the structure this copy of the database is on -- the first thing to check when two copies disagree.

*1 table.*

### Table 105 — `alembic_version`

A single row saying which version of the database structure this copy is on. The first thing to compare when two copies of the database disagree.

*1 fields · 1 rows · identified by `version_num`*

| Field | What goes in it | Required | Role | Notes |
| --- | --- | --- | --- | --- |
| `version_num` | short text, up to 32 characters | yes | the row's own id |  |

---

## Appendix A — The three copies of the database are not identical

We run three copies: the live one on AWS that founders use, one on Supabase used for testing, and local copies on developers' machines. They have drifted apart, and a document that did not say so would mislead you. Measured on 3 October 2026:

| | Local (what this document describes) | Supabase (testing) | Live (AWS) |
| --- | --- | --- | --- |
| Database version | `5b8e2f4a7c19` | `f8a3c26e4b91` | reported up to date |
| Tables | 105 | 139 | not measured |
| Questions | 7,190 | 5,140 | not measured |

What that means, in plain terms:

1. **The Supabase copy is well behind.** Its version number comes from a change that was never finished and merged, so it does not exist in our code at all. Catching it up means applying 49 updates.
2. **Supabase has 39 tables this copy does not.** Most are monthly storage blocks that get created automatically as data arrives, so their absence here is normal and harmless.
3. **Some reference lists are loaded there and not here.** `agent_interpretations` has 31 entries on Supabase and none in this copy. A count of 0 in this document means "not loaded in this copy", never "deleted".
4. **Id numbers do not match between copies.** The same question has a different id number in each. This is why `question_code` exists, and why nothing should ever be matched between copies by id.

## Appendix B — Tables the code reaches directly

Most tables are reached through a layer of code that describes their shape, which catches mistakes early. These 23 are read and written with direct database commands instead:

- `admin_audit_log`
- `alembic_version`
- `broadcast_reads`
- `broadcasts`
- `chronic_state_inference`
- `coupon_redemptions`
- `coupons`
- `daily_token_usage`
- `feature_flag_overrides`
- `feature_flags`
- `founder_daily_quotes`
- `founder_dimension_profile`
- `founder_dimensions`
- `founder_settings`
- `notification_types`
- `plan_call_usage`
- `psychological_state_signals`
- `question_industry_mapping`
- `session_context_facts`
- `session_state_bands`
- `support_bot_answers`
- `support_bot_misses`
- `unbilled_usage`

That is not automatically wrong — a list read once when the app starts does not need the extra layer. But it is worth knowing, because a change to one of these will not be flagged automatically if something elsewhere still expects the old shape. `question_industry_mapping` is the one to look at first: 3,630 rows, central to choosing industry questions, and no protective layer.

## Appendix C — Why 58 tables show no rows

This is the question these documents get asked most, so it is worth answering properly. **58 of the 105 tables are empty in the copy used to write this document.** That is not a sign of a half-built product. There are three different reasons, and they mean very different things.

The figures in brackets below are from the Supabase copy, measured on 3 October 2026. That is also a test environment, but it has real usage in it — so if a table has rows there, the feature genuinely works.

### 1. In real use — empty only here (25 tables)

These work, and are used. They are empty in this copy simply because it holds almost no founder data — nobody has had a chat, booked a call or built a plan in it.

| Table | What it does | Rows in the copy with real usage |
| --- | --- | --: |
| `admin_audit_log` | A permanent record of what staff did in the admin panel | 9 |
| `agent_interpretations` | Links something a founder says to the follow-up worth asking, and t... | 31 |
| `audit_logs` | A permanent record of actions taken on founder data | 8 across its monthly blocks |
| `consent_history` | Every change to those agreements, never deleted | 7 |
| `consents` | What a founder has agreed to right now | 7 |
| `conversations` | One chat with Ally -- the thread itself, plus how much of the found... | 74 |
| `credit_transactions` | A running list of every credit added, spent or adjusted | 60 |
| `daily_token_usage` | Daily totals of AI usage, used for working out what it costs us | 13 |
| `discovery_calls` | Booked calls, their time slots and their status | 8 |
| `feature_flags` | Switches that turn features on and off for everybody at once | 1 |
| `file_uploads` | Files a founder has attached, and whether we have finished reading ... | 39 |
| `founder_feedback` | Feedback a founder sent us, and what they were looking at when they... | 4 |
| `founder_settings` | A founder's own preferences in the app | 3 |
| `messages` | Every individual message in a chat, from the founder and from Ally | 133 across its monthly blocks |
| `notifications` | Notifications waiting for, or already sent to, a founder | 7 |
| `plan_call_usage` | Calls used up against a plan's allowance | 6 |
| `planning_goals` | Goals inside a plan | 32 |
| `planning_plans` | A plan a founder is working through | 26 |
| `planning_tasks` | Tasks under a goal, with their status and due dates | 35 |
| `privacy_requests` | Requests from founders to see, correct or export their data, and ho... | 42 |
| `rag_chunks` | Those same documents cut into small pieces | 379 |
| `rag_documents` | The documents Ally is able to look things up in | 46 |
| `report_shares` | Secret links that let a founder show their report to somebody who d... | 22 |
| `suggestion_feedback` | Whether a suggestion was useful, used to make later ones better | 1 |
| `suggestions` | Suggestions made to a founder, each with the reason behind it | 147 |

### 2. Not switched on yet (29 tables)

Built, and waiting. Either the feature has not been turned on for founders, or nobody has done the thing that would create a row — nobody has paid, so there are no payments; nobody has asked to be deleted, so there are no deletion requests. These are empty in every copy of the database, including the live one.

`achievements`, `admin_notes`, `analytics_events`, `broadcast_reads`, `broadcasts`, `calendar_connections`, `cookie_preferences`, `coupon_redemptions`, `coupons`, `daily_actions`, `data_deletion_requests`, `feature_flag_overrides`, `founder_context`, `founder_daily_quotes`, `founder_goals`, `founder_visual_choices`, `framework_usage`, `gateway_plans`, `payments`, `planning_reminders`, `rag_retrieval_log`, `subscriptions`, `support_bot_misses`, `unbilled_usage`, `user_token_usage`, `vision_summary`, `vision_territories`, `visual_question_bank`, `waitlist_slot_openings`

### 3. Replaced by something newer (3 tables)

Empty on purpose. An older way of doing something, kept in place so nothing that still points at it breaks. These should eventually be removed.

- `business_dimensions` — An older version of the six scoring areas. Replaced by readiness_pillars, and now empty.
- `founder_dimension_profile` — Scores from the older grouping method. Replaced, and now empty.
- `founder_dimensions` — An older way of grouping scores. Replaced, and now empty. Kept so nothing that still points at it breaks.

### 4. Empty is the normal state (1 table)

- `session_context_facts` — Things learned during this one diagnosis only -- for example, that a question about staff does not apply to this founder. Deliberately never saved onto their profile: it changes the rest of this diagnosis and nothing beyond it. It only holds rows while a diagnosis is actually running, and is deliberately not kept afterwards, so empty is what you should expect to see.

### What this means if you are reading these documents

Trust the Group A counts, which are real. For everything else, treat the row count as "how much is in this one test copy" and nothing more. If you need to know how much the live system actually holds, that has to be read from the live database — and the honest position is that nobody has done so for this document.

## Appendix D — How this document is made, and how to refresh it

Nothing here is typed by hand except the descriptions. The tables, fields, types, links and counts are read straight out of the database by a script, so the document cannot quietly fall out of step with reality. Run the script again after any database change and it is current. The instructions are in `docs/architecture/README.md`.

The descriptions *are* written by hand, because the database holds almost none of them — only 2 of 105 tables and 3 of 1194 fields carry a stored description. So when a new table or field appears, somebody has to say what it is for. The script refuses to produce the document until they do, which is how this version avoids going out of date the way the last one did.

