"""Plain-English descriptions for the two schema documents.

WRITTEN FOR SOMEBODY WHO DOES NOT WORK ON THE DATABASE. The first version of
these documents was written for an engineer and read like it: "stage-adjusted
probability multipliers", "the surrogate keys have diverged", "derived from the
answer rows". All true, all useless to anyone outside the backend team, and
these documents exist so the whole team can read them.

So the rule here is: short sentences, everyday words, and no term used before
it is explained. A technical reader loses nothing, because the exact types,
keys and constraints are printed beside every description straight from the
database.

Only 2 of 105 tables and 3 of 1,194 columns carry a COMMENT in the database,
so nothing machine-readable says what any of this is for. That is why these
are written by hand. A table with no description renders as
"-- not yet described --" rather than getting a guess.
"""

import re

#: Database types, in words. The exact type is printed next to this, so
#: precision is not lost -- this is only so a reader who does not know what
#: VARCHAR or JSONB mean is not stopped by the first column.
TYPE_PLAIN: dict[str, str] = {
    "TEXT": "long text",
    "INTEGER": "whole number",
    "BIGINT": "whole number",
    "SMALLINT": "whole number",
    "BOOLEAN": "yes or no",
    "TIMESTAMPTZ": "date and time",
    "TIMESTAMP": "date and time",
    "DATE": "date",
    "JSONB": "structured data",
    "JSON": "structured data",
    "UUID": "unique id",
    "DOUBLE": "decimal number",
    "ARRAY": "list of values",
    "VARCHAR": "short text",
}


def plain_type(type_name: str, column_name: str) -> str:
    """A words-first version of a database type."""
    if type_name.startswith("VARCHAR(") and type_name.endswith(")"):
        return f"short text, up to {type_name[8:-1]} characters"
    if type_name.startswith("DECIMAL"):
        return "decimal number"
    if type_name == "USER-DEFINED":
        # In this schema the only user-defined type is pgvector's `vector`,
        # used for the AI similarity search.
        if "embedding" in column_name:
            return "AI fingerprint, used for similarity search"
        return "special type"
    return TYPE_PLAIN.get(type_name, type_name.lower())


TABLES: dict[str, str] = {
    # ---- Part A: the reference library ---------------------------------
    "founder_stages": "The eight stages a business can be at, from 'just an idea' to 'selling up'. Each stage records what is normal at that point and how many questions a diagnosis should ask.",
    "readiness_pillars": "The six areas we score a business on. Their weights add up to 100, so together they produce the overall Business Health Score.",
    "problems": "A library of problems a founder might have. One row per problem.",
    "problem_stage_mapping": "Says which problems make sense at which stage, so someone with an idea is never matched to a problem only a large company could have.",
    "root_causes": "A library of the deeper reasons behind those problems -- the cause under the symptom.",
    "root_cause_weights": "How likely each deeper reason is at each stage. The same cause can be common early on and rare later, and this is where that difference is kept.",
    "questions": "Every question the diagnosis can ask. Each row holds the question itself, which of the six areas it scores, which stage it suits, and the rules about who should and should not be asked it.",
    "question_tags": "Short labels used to group questions.",
    "question_tag_mapping": "Joins questions to their labels. One question can carry several.",
    "question_industry_mapping": "Says which questions belong to which industry and stage. A question with no row here is asked of everybody.",
    "behaviour_patterns": "Patterns in how founders behave and communicate -- how somebody is working, rather than what they are working on.",
    "blind_spots": "Common things founders cannot see about their own business.",
    "industries": "The thirty industries a founder can choose from, each with its own benchmarks.",
    "industry_stage_thresholds": "What counts as small, medium or large revenue in each industry at each stage, in rupees. Early traction in textiles is not the same figure as in software.",
    "agent_interpretations": "Links something a founder says to the follow-up worth asking, and to what it might really mean.",
    "scoring_rules": "The numbers used when marking answers -- cut-offs, weights, multipliers. Kept as data so they can be adjusted without a code release.",
    "interventions": "Suggested actions and frameworks for each problem. The report's recommendations are built from these.",
    "frameworks": "Proven frameworks, labelled by stage, industry and underlying cause.",
    "archetypes": "The founder types a diagnosis can conclude somebody is.",
    "prompt_library": "The instructions we give the AI, kept as data so the wording can be improved without a code release.",
    "psychological_state_signals": "The signs that tell us how a founder is coping. The report is only allowed to mention stress or burnout when one of these is actually present.",
    "session_state_bands": "The overall verdicts a finished diagnosis can land in, and the caution each one carries into the report.",
    "chronic_state_inference": "Rules for telling a long-running problem apart from one bad week.",
    "stage_diagnosis_logic": "Extra rules that apply only at particular stages.",
    "model_task_routing": "Which AI model does which job. Switching a model means editing a row here, not releasing code.",
    "notification_types": "The list of notifications the product is able to send.",
    "support_bot_answers": "The answers the help assistant gives founders. Edited here, so help text can be improved without a code release.",
    "visual_question_bank": "Picture-based questions. Built, but not in use yet.",
    "founder_dna_questions": "The Founder DNA questions -- the open-ended ones asked before the diagnosis begins.",
    "current_problem_questions": "The short set of questions in the 'what's the problem right now' flow.",
    "founder_dimensions": "An older way of grouping scores. Replaced, and now empty. Kept so nothing that still points at it breaks.",
    "business_dimensions": "An older version of the six scoring areas. Replaced by readiness_pillars, and now empty.",

    # ---- Part B: sign-in ------------------------------------------------
    "revoked_tokens": "Sign-ins that have been cancelled. Checking this list is what stops an old sign-in being reused after somebody logs out.",

    # ---- Part C: the founder and their profile --------------------------
    "founders": "The founder. One row per person who signs up, holding their details, everything they told us during onboarding, their plan, and markers for which parts of the journey they have finished. The widest table we have, at 69 columns.",
    "founder_context": "Background about a founder's circumstances -- where they are, what support they have around them -- rather than about the business.",
    "founder_settings": "A founder's own preferences in the app.",
    "founder_memory": "Things Ally has learned about a founder and should still know next time they talk.",
    "founder_memory_events": "A history of how that memory changed, so any remembered fact can be traced back to where it came from.",
    "founder_dimension_profile": "Scores from the older grouping method. Replaced, and now empty.",

    # ---- Part D: chat ---------------------------------------------------
    "conversations": "One chat with Ally -- the thread itself, plus how much of the founder's allowance it has used.",
    "messages": "Every individual message in a chat, from the founder and from Ally. Stored in monthly blocks so the table stays quick as it grows.",
    "user_token_usage": "How much chat a founder has used each day. This is what their plan's chat allowance is measured against.",
    "daily_token_usage": "Daily totals of AI usage, used for working out what it costs us.",
    "file_uploads": "Files a founder has attached, and whether we have finished reading them.",

    # ---- Part E: looking things up --------------------------------------
    "rag_documents": "The documents Ally is able to look things up in.",
    "rag_chunks": "Those same documents cut into small pieces. The pieces are what a search actually matches against, not the whole document.",
    "rag_retrieval_log": "What was looked up and what came back, kept so the search can be improved.",

    # ---- Part F: permission and privacy ---------------------------------
    "consents": "What a founder has agreed to right now.",
    "consent_history": "Every change to those agreements, never deleted. Withdrawing permission does not erase the record that it was once given.",
    "founder_consents": "The permission records the diagnosis actually checks before it will start: terms, privacy, the separate permission to run a diagnosis, and age confirmation.",
    "cookie_preferences": "Cookie choices.",
    "privacy_requests": "Requests from founders to see, correct or export their data, and how far each one has got.",
    "data_deletion_requests": "Requests to delete an account, and where each one is: waiting for a code, inside its cooling-off period, being processed, finished, or cancelled.",
    "audit_logs": "A permanent record of actions taken on founder data. Stored in monthly blocks.",

    # ---- Part G: the business around the product ------------------------
    "notifications": "Notifications waiting for, or already sent to, a founder.",
    "subscriptions": "A founder's plan and where its billing stands.",
    "payments": "Payment attempts, and whether each one worked.",
    "discovery_calls": "Booked calls, their time slots and their status.",
    "report_shares": "Secret links that let a founder show their report to somebody who does not have an account.",
    "coupons": "Discount codes and the rules attached to them.",
    "coupon_redemptions": "Who used which discount code, and when.",
    "credit_transactions": "A running list of every credit added, spent or adjusted. It means a balance can be explained, not just shown.",
    "plan_call_usage": "Calls used up against a plan's allowance.",
    "unbilled_usage": "Usage that has happened but has not been charged for yet.",
    "calendar_connections": "Outside calendars a founder has connected to Ally.",
    "feature_flags": "Switches that turn features on and off for everybody at once.",
    "feature_flag_overrides": "The same switches, set differently for one founder. This is how a new feature is tried on a few people first.",
    "broadcasts": "Messages sent to many founders at once.",
    "broadcast_reads": "Who has read which broadcast.",
    "launch_state": "Where the public launch has got to -- armed, counting down, launched or stopped -- and how many launches have happened.",
    "direct_signup_capacity": "How many sign-up places are still free. The public sign-up page checks this before letting somebody in.",
    "waitlist_registrations": "People on the waiting list, and whether they have been approved.",
    "waitlist_slot_openings": "Batches of waiting-list places opened up by an admin.",
    "gateway_plans": "The payment provider's own plan records, matched to ours. One row per combination of provider, plan and price, so a recurring payment is set up against the right one instead of creating a duplicate every time.",

    # ---- Part H: staff and monitoring -----------------------------------
    "admin_notes": "Staff notes about a founder. Founders can never see these.",
    "admin_audit_log": "A permanent record of what staff did in the admin panel.",
    "analytics_events": "Records of how the product is being used. Stored in monthly blocks.",
    "webhook_logs": "Messages sent to us by outside services, and what we did with each one.",
    "llm_call_log": "Every request we make to an AI model: which job it was for, which model answered, how much text was involved, how long it took and what it cost. This is the only place real speed and spend figures can be read.",
    "founder_feedback": "Feedback a founder sent us, and what they were looking at when they sent it.",
    "support_bot_misses": "Questions the help assistant could not answer, so the missing answers can be written.",

    # ---- Part I: the diagnosis itself -----------------------------------
    "sessions": "One diagnosis. This row holds how far it has got, and it is what the engine reads to work out the next question to ask.",
    "answers": "Every answer a founder gave, marked green, amber or red, together with the reasoning behind the mark.",
    "session_context_facts": "Things learned during this one diagnosis only -- for example, that a question about staff does not apply to this founder. Deliberately never saved onto their profile: it changes the rest of this diagnosis and nothing beyond it.",
    "stage_assessments": "What stage we judged the business to be at. Earlier judgements are kept, so a re-assessment does not erase what we thought before.",
    "detected_root_causes": "The final ranked list of deeper causes for one diagnosis.",
    "founder_reports": "The report the founder reads: scores, verdicts, the written explanation, and the actions it suggests.",
    "internal_intelligence_reports": "A second report on the same diagnosis, for staff only. Founders cannot see it.",
    "founder_dna_answers": "Answers to the Founder DNA questions. These are what settle each of the fifteen traits.",
    "current_problem_answers": "Answers from the 'what's the problem right now' flow.",
    "founder_visual_choices": "Answers to picture-based questions. Built, but not in use yet.",

    # ---- Part J: what the founder does next -----------------------------
    "planning_plans": "A plan a founder is working through. It can be started from their diagnosis.",
    "planning_goals": "Goals inside a plan.",
    "planning_tasks": "Tasks under a goal, with their status and due dates.",
    "planning_reminders": "Reminders attached to a task.",
    "daily_actions": "The 'plan your day' list -- what a founder means to do today, and whether it got done.",
    "founder_goals": "Goals a founder set outside of a formal plan.",
    "achievements": "Milestones a founder has unlocked.",
    "vision_territories": "The separate parts of the Vision exercise.",
    "vision_summary": "The finished result of that exercise, pulled together.",
    "framework_usage": "Which frameworks a founder has already used, so better ones can be suggested next time.",
    "founder_daily_quotes": "The two lines chosen for each founder each night.",
    "suggestions": "Suggestions made to a founder, each with the reason behind it.",
    "suggestion_feedback": "Whether a suggestion was useful, used to make later ones better.",

    # ---- Part K: housekeeping -------------------------------------------
    "alembic_version": "A single row saying which version of the database structure this copy is on. The first thing to compare when two copies of the database disagree.",
}

#: Notes on individual columns, for the tables where the detail really
#: matters. Everywhere else the column name, its type and whether it is
#: required is enough -- writing a sentence about `created_at` would pad the
#: document without telling anybody anything.
COLUMNS: dict[str, dict[str, str]] = {
    "questions": {
        "question_code": "The question's permanent name, such as IVA-061. Always use this to refer to a question, never the id number -- the id numbers are different in each copy of the database, but the code is the same everywhere.",
        "category": "Which of the six scoring areas this question counts towards.",
        "primary_stage_group": "Which set of questions this belongs to: idea stage, building stage, growing stage, or selling up. The selling-up set is extra rather than separate -- a founder preparing to sell gets those questions as well as the growing-stage ones.",
        "difficulty_level": "How hard the question is to answer. Used to decide what order to ask things in.",
        "priority": "How important this question is within its area.",
        "is_distress_tagged": "Marks a question that is genuinely asking how the founder is coping. The report may only say somebody is stressed or burnt out on the strength of a question marked here -- not on an ordinary business question that happens to sound bleak.",
        "red_flag_pattern": "What a worrying answer looks like.",
        "green_flag_pattern": "What a healthy answer looks like.",
        "follow_up_question_id": "Which question to ask next if this one strikes a nerve.",
        "industry_relevance": "Which industries this question suits. A value of \"all\" means everybody.",
        "min_team_size": "The smallest team this question makes sense for. Empty means no limit, which is the permissive setting -- we only hold a question back when we know it would not apply.",
        "max_team_size": "The largest team this question makes sense for. Used for questions written specifically for a founder who has not hired anybody yet. Empty means no limit.",
        "requires_trading": "Marks a question that assumes the founder has already sold something. Held back from founders who have not yet made a sale.",
        "requires_operating_role": "Marks a question that assumes the founder runs the business day to day, rather than selling something to businesses like it. This is what separates somebody running a clinic from somebody selling software to clinics.",
        "requires_multiple_locations": "Marks a question that assumes more than one site or branch.",
        "embedding": "A numerical fingerprint of the question's wording, used to find similar questions.",
    },
    "sessions": {
        "questions_answered_count": "How many questions have been answered so far. Worked out from the answers themselves rather than counted separately, so the two can never disagree.",
        "session_state_at_generation": "What state the diagnosis was in at the moment the report was written. Frozen on purpose, so later activity cannot quietly change what the report was based on.",
    },
    "answers": {
        "grade": "Green, amber or red. Decided by the system after reading the answer, not chosen by the founder.",
    },
    "founders": {
        "user_id": "Links this founder to their sign-in. We never store a password ourselves.",
        "stage_id": "Which stage the founder is at. This decides which set of questions their diagnosis draws from.",
        "team_size": "Team size, as a band rather than an exact number. Deliberately not required to finish onboarding: everybody who signed up before we started asking has this empty, and anything reading it has to cope with 'we don't know' anyway.",
        "current_revenue": "Monthly revenue, as a band. Only asked of founders far enough along to have any -- somebody still testing an idea has none to report, so we stop asking and stop requiring it.",
        "product_description": "What the founder says the business is, in their own words. The system reads this to work out whether they run the business or supply it.",
        "founder_reality_signals": "The five yes/no answers about the founder themselves.",
        "business_reality_signals": "The five yes/no answers about the business. Only asked once there is a business -- there is nothing to assess at idea stage.",
        "invisible_gaps": "Which of the listed blind spots the founder said rang true.",
        "profile_completed": "Whether onboarding is finished. Worked out from which answers this particular founder was required to give, never set by hand.",
        "processing_restricted_at": "Filled in when a founder asks us to stop processing their data with AI. While it is set, nothing that would call an AI on their behalf will run.",
        "data_retention_expires_at": "When this founder's data becomes due for deletion under our retention policy.",
        "deletion_requested_at": "When deletion was asked for.",
        "deletion_scheduled_at": "When it becomes due, after the cooling-off period.",
        "deletion_executed_at": "When it actually happened. Kept apart from the date above so 'due' and 'done' can never be confused.",
        "diagnosis_locked_at": "When the diagnosis was locked, after which answers can no longer be changed.",
        "founder_dna_completed_at": "When the Founder DNA stage was finished. The diagnosis will not start until this is filled in.",
        "founder_dna_resolved_dimensions": "Which of the fifteen traits have been settled so far.",
    },
    "founder_reports": {
        "not_assessed_reason": "Why one of the six areas has no score: the founder works alone, they are too early for it to apply, or they did not answer enough questions about it. Added so an unscored area tells the founder why, instead of showing a blank box. Empty on reports written before we started recording it, which show a general line rather than a made-up reason.",
    },
    "llm_call_log": {
        "latency_ms": "How long the AI took to answer, in thousandths of a second. Any real figure we quote about speed comes from here.",
        "estimated_cost_usd": "What that one request cost, in dollars. Added up to give cost per founder and per job.",
    },
}


def plain_default(raw: str) -> str:
    """A database default, without the SQL noise around it."""
    v = raw.strip()
    if v in ("now()", "CURRENT_TIMESTAMP"):
        return "the current date and time"
    # 'not_tested'::character varying  ->  not_tested
    m = re.match(r"^'(.*)'::.*$", v, re.S)
    if m:
        inner = m.group(1)
        return "an empty list" if inner in ("[]", "{}") else f"`{inner}`"
    if v in ("true", "false"):
        return f"`{v}`"
    if re.match(r"^\d+$", v):
        return f"`{v}`"
    if v.startswith("nextval"):
        return ""
    return f"`{v}`"


def plain_check(definition: str) -> str:
    """A CHECK constraint as a sentence, where the shape is recognisable.

    These are almost all "this column must be one of these values", which is
    genuinely useful to a reader -- it is the real list of allowed values, and
    the database refuses anything else. But the raw SQL says it like this:

        CHECK (((confirmation_status)::text = ANY (ARRAY[('confirmed'
        ::character varying)::text, ('unconfirmed'::character varying)::text])))

    which tells a non-technical reader nothing at all. Anything whose shape is
    not recognised is returned unchanged rather than mangled.
    """
    d = " ".join(definition.split())
    col = re.search(r"\(\(?([a-z_]+)\)?(?:::text)?\s*=\s*ANY", d)
    if not col:
        col = re.search(r"\(\(?([a-z_]+)\)?\s*=\s*ANY", d)
    if col:
        values = re.findall(r"'([^']+)'", d)
        if not values:
            values = [v for v in re.findall(r"\((\d+)\)::numeric", d)]
        if values:
            seen = list(dict.fromkeys(values))
            optional = "IS NULL" in d
            lead = f"`{col.group(1)}` must be "
            lead += "empty, or " if optional else ""
            return lead + "one of: " + ", ".join(f"**{v}**" for v in seen)
    # A list drawn from a fixed set, held as structured data:
    #   jsonb_typeof(x) = 'array' AND x <@ '["a","b"]'::jsonb
    jb = re.search(r"jsonb_typeof\(([a-z_]+)\)\s*=\s*'array'", d)
    if jb:
        allowed = re.findall(r'"([^"]+)"', d)
        if allowed:
            seen = list(dict.fromkeys(allowed))
            return (f"`{jb.group(1)}` must be a list, and may only contain: "
                    + ", ".join(f"**{v}**" for v in seen))
    # Bare numbers, uncast:  stage_weight = ANY (ARRAY[0.5, 1.0, 1.5])
    bare = re.search(r"\(?([a-z_]+)\)?\s*=\s*ANY \(ARRAY\[([0-9.,\s]+)\]", d)
    if bare:
        nums = [n.strip() for n in bare.group(2).split(",") if n.strip()]
        if nums:
            return (f"`{bare.group(1)}` must be one of: "
                    + ", ".join(f"**{n}**" for n in nums))
    m = re.search(r"\(\(?([a-z_]+)\)?\s*(>=|<=|>|<)\s*(\d+)", d)
    if m:
        word = {">=": "at least", "<=": "at most", ">": "more than",
                "<": "less than"}[m.group(2)]
        return f"`{m.group(1)}` must be {word} {m.group(3)}"
    return f"`{d}`"


#: Why a table is empty in the copy of the database these documents are
#: generated from. Three genuinely different reasons, and printing a bare "0"
#: for all of them was misleading -- a reader could not tell the chat feature,
#: which is in daily use, from the picture questions, which have never been
#: switched on.
#:
#: The "live" figures are from the Supabase copy, measured 3 October 2026. It
#: is a test environment too, but it has real usage in it, which is what makes
#: it useful here: if a table has rows there, the feature works.
EMPTY_REASON: dict[str, str] = {}


def _reason(kind: str, tables: dict[str, str] | list[str]) -> None:
    if isinstance(tables, list):
        for t in tables:
            EMPTY_REASON[t] = kind
    else:
        for t, extra in tables.items():
            EMPTY_REASON[t] = f"{kind}|{extra}"


# 1. In real use. Empty here only because this copy has almost no founder
#    data in it. The number is what the Supabase copy held on 3 Oct 2026.
_reason("in_use", {
    "conversations": "74", "messages": "133 across its monthly blocks",
    "file_uploads": "39", "rag_documents": "46", "rag_chunks": "379",
    "consents": "7", "consent_history": "7", "privacy_requests": "42",
    "notifications": "7", "discovery_calls": "8", "report_shares": "22",
    "planning_plans": "26", "planning_goals": "32", "planning_tasks": "35",
    "founder_feedback": "4", "suggestions": "147", "suggestion_feedback": "1",
    "credit_transactions": "60", "admin_audit_log": "9", "feature_flags": "1",
    "daily_token_usage": "13", "plan_call_usage": "6", "founder_settings": "3",
    "agent_interpretations": "31",
    "audit_logs": "8 across its monthly blocks",
})

# 2. Not switched on, or nobody has done the thing yet. Empty in every copy.
_reason("not_live", [
    "achievements", "vision_territories", "vision_summary", "framework_usage",
    "founder_goals", "daily_actions", "planning_reminders",
    "calendar_connections", "subscriptions", "payments", "coupons",
    "coupon_redemptions", "unbilled_usage", "gateway_plans", "broadcasts",
    "broadcast_reads", "feature_flag_overrides", "cookie_preferences",
    "data_deletion_requests", "support_bot_misses", "user_token_usage",
    "visual_question_bank", "founder_visual_choices", "analytics_events",
    "admin_notes", "rag_retrieval_log", "founder_context",
    # Nightly job has not run in this copy; the waitlist has never needed a
    # batch of places opened.
    "founder_daily_quotes", "waitlist_slot_openings",
])

# 3. Replaced by something newer. Empty on purpose, kept so nothing that
#    still points at them breaks.
_reason("superseded", [
    "business_dimensions", "founder_dimensions", "founder_dimension_profile",
])

# 4. Empty is the normal state. This one only holds rows while a diagnosis is
#    actually in progress, and is deliberately never kept afterwards.
_reason("transient", ["session_context_facts"])

EMPTY_LABEL = {
    "in_use": "in real use; empty only in this copy",
    "not_live": "feature not switched on yet",
    "superseded": "replaced by something newer",
    "transient": "empty is normal; only filled while a diagnosis runs",
}


def empty_note(table: str) -> str:
    """One short phrase explaining why a table has no rows."""
    raw = EMPTY_REASON.get(table)
    if not raw:
        return "reason not yet recorded"
    kind, _, extra = raw.partition("|")
    label = EMPTY_LABEL[kind]
    if extra:
        return f"{label} (live copy holds {extra})"
    return label


#: Two-or-three-word versions of empty_note(), for the big summary tables.
#: The long note is right for a table's own section; in a 105-row table that
#: somebody scans, it has to be short enough not to wreck the column -- and
#: present, because a bare "0" there is what makes a reader think a working
#: feature is dead. That is the whole reason this exists.
EMPTY_SHORT = {
    "in_use": "in use elsewhere",
    "not_live": "not live yet",
    "superseded": "replaced",
    "transient": "normal",
}


def empty_short(table: str) -> str:
    raw = EMPTY_REASON.get(table)
    if not raw:
        return "unexplained"
    return EMPTY_SHORT[raw.partition("|")[0]]
