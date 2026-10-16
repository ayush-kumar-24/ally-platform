"""Render the Entity Mapping & Domain Model document.

Textual, as asked. Where the ER document answers "what columns does this
table have", this one answers "what is this entity, who writes it, who reads
it, and which screen does it end up on".

Run:  python3 scripts/docs/render_mapping.py <schema.json> <usage.json> > Entity_Mapping.md
"""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import descriptions as D  # noqa: E402

PREV = {"tables": 47, "date": "July 2026"}

RLS = {"on": 40, "total": 104, "policies": 30, "tables_with_policy": 29,
       "deny_all": ["admin_audit_log", "alembic_version", "broadcasts",
                    "coupon_redemptions", "coupons", "feature_flags",
                    "model_task_routing", "notification_types",
                    "revoked_tokens", "support_bot_answers",
                    "support_bot_misses"]}

LIFECYCLE = [
    ("Signing up", "An outside sign-in service checks who they are. We store "
     "only the link to it, never a password.",
     ["founders", "revoked_tokens"]),
    ("Giving permission", "They accept the terms and privacy notice. Running "
     "a diagnosis needs its own separate yes, which is asked for on its own. "
     "Both are recorded, and the diagnosis checks for the second one -- if "
     "there is no record, it will not start.",
     ["founder_consents", "consents", "consent_history"]),
    ("Onboarding", "Four short sections build the profile: what stage they "
     "are at and how experienced they are, what they are building, what they "
     "already know about it, and where they want to get to. Which answers "
     "are required depends on their stage, and whether onboarding counts as "
     "finished is worked out from that -- never ticked by hand.",
     ["founders", "founder_context"]),
    ("Founder DNA", "Fifteen traits settled through open-ended questions "
     "about the founder rather than the business. The diagnosis will not "
     "open until all fifteen are settled.",
     ["founder_dna_answers", "founders"], ["founder_dna_questions"]),
    ("The diagnosis", "A diagnosis begins, with a question budget set by the "
     "founder's stage -- 14 questions at idea stage, up to 32 for an "
     "established business. Each question is chosen by the six rules about "
     "who it suits, and each answer is marked green, amber or red.",
     ["sessions", "answers", "session_context_facts"],
     ["questions", "question_industry_mapping", "founder_stages"]),
    ("Working out what it means", "The finished diagnosis is scored across "
     "the six areas, the business's stage is judged, the likely deeper "
     "causes are ranked, and a founder type is settled on.",
     ["stage_assessments", "detected_root_causes"],
     ["archetypes", "root_causes", "root_cause_weights", "scoring_rules"]),
    ("The report", "Two reports are written from the same diagnosis: the one "
     "the founder reads, and a more detailed one only staff can see.",
     ["founder_reports", "internal_intelligence_reports", "report_shares"]),
    ("Acting on it", "The founder turns the report into plans, goals and "
     "daily actions, and Ally suggests things against them.",
     ["planning_plans", "planning_goals", "planning_tasks", "daily_actions",
      "suggestions"], ["interventions", "frameworks"]),
    ("Changing their mind, or leaving", "Asking us to stop using AI on their "
     "data switches off everything that would call an AI for them. Asking to "
     "be deleted starts a sequence: confirm by code, wait out a cooling-off "
     "period, then delete.",
     ["privacy_requests", "data_deletion_requests", "founders"]),
]


def main() -> int:
    schema = json.load(open(sys.argv[1]))
    usage = json.load(open(sys.argv[2]))
    T = schema["tables"]
    blurbs = schema["part_blurbs"]
    by_part: dict[str, list[str]] = defaultdict(list)
    for name, t in T.items():
        by_part[t["part"]].append(name)

    o: list[str] = []
    w = o.append

    w("# Founder Alley — What Each Part of the Database Is For")
    w("")
    w("### The plain-English guide to how a founder's information moves "
      "through Ally")
    w("")
    w("**GoXL Consulting Solutions Pvt. Ltd.**  ")
    w("*Clarity Before Action*")
    w("")
    w("CONFIDENTIAL — INTERNAL USE ONLY")
    w("")
    w(f"Version 2 · {schema['totals']['tables']} tables · "
      "written for everybody, not only engineers")
    w("")
    w("| | |")
    w("| --- | --- |")
    w(f"| **Database version** | `{schema['alembic_head']}` |")
    w(f"| **Written on** | {schema['generated_at'][:10]} |")
    w("| **Companion document** | Database Structure — the exact fields "
      "inside every table |")
    w(f"| **Replaces** | Database Entity Mapping, {PREV['date']} "
      f"({PREV['tables']} tables) |")
    w("")
    w("## Start here: what this document is for")
    w("")
    w("The companion document lists every field in the database. **This one "
      "explains what it all means.** For each table it answers four "
      "questions a new joiner actually asks:")
    w("")
    w("1. What is this, in one sentence?")
    w("2. Which part of Ally fills it in?")
    w("3. Which screens does it show up on?")
    w("4. What breaks if it goes wrong — what depends on it?")
    w("")
    w("You do not need to be technical to read it. Where a technical term is "
      "unavoidable it is explained the first time it appears.")
    w("")
    w("**One thing to know before you start: many tables show 0 rows.** The "
      "figures come from a test copy of the database that holds almost no "
      "founder data, so 58 of the 105 tables are empty in it. **A 0 does not "
      "mean a feature is unused** — chat reads 0 here and has 133 messages in "
      "a copy with real usage. Every empty table below carries a short note "
      "saying which of three reasons applies: in real use, not switched on "
      "yet, or replaced by something newer. The companion document lists them "
      "all with the real figures.")
    w("")

    # ---- what changed ---------------------------------------------------
    w("## What has changed since July 2026")
    w("")
    w(f"- **{PREV['tables']} tables became {schema['totals']['tables']}.** "
      "Whole areas of the product did not exist yet: Founder DNA, plans and "
      "goals, the vision exercise, credits and discount codes, feature "
      "switches, broadcasts, launch controls, the help assistant, and the "
      "record of what we spend on AI.")
    w("- **The question bank went from 208 questions to "
      f"{T['questions']['rows']:,}**, gained a fourth set for founders "
      "preparing to sell up, and gained six rules that decide who should and "
      "should not be asked each question.")
    w("- **A whole new stage was added to the journey.** Founder DNA now "
      "sits between onboarding and the diagnosis, and the diagnosis will not "
      "start until it is finished. Any description of the journey that goes "
      "straight from signing up to the diagnosis is now out of date.")
    w("- **Who can see what is no longer the same everywhere.** The last "
      "version said every table was locked down. That is no longer true, and "
      "it now differs between the three copies of the database. The section "
      "on access below says exactly what was measured and where.")
    w("")

    # ---- the domain model -----------------------------------------------
    w("## The eleven groups, and what each is for")
    w("")
    w(f"The {schema['totals']['tables']} tables fall into "
      f"{len(by_part)} groups. Read this first — it is the shape of the "
      "whole thing before any detail.")
    w("")
    for part in sorted(by_part):
        title, blurb = blurbs[part]
        rows = sum(T[n]["rows"] for n in by_part[part])
        nt = len(by_part[part])
        n_empty = sum(1 for n in by_part[part] if T[n]["rows"] == 0)
        extra = f" · {n_empty} empty here" if n_empty else ""
        w(f"**Group {part} — {title}** · {nt} "
          f"{'table' if nt == 1 else 'tables'} · "
          f"{rows:,} {'row' if rows == 1 else 'rows'}{extra}")
        w("")
        w(blurb)
        w("")
    w("**Two tables hold the whole thing together.**")
    w("")
    w("`founders` is the centre. Almost everything about a person points "
      "back at their row in it, and is set to be deleted along with it. That "
      "is precisely what makes \"delete my account\" work as a single, "
      "reliable action rather than a hunt through a hundred tables.")
    w("")
    w("`sessions` is the second centre. One diagnosis is one row in it, and "
      "the answers, the conclusions and both reports all hang off that row. "
      "That is why a diagnosis can be looked at, re-run, or thrown away as "
      "one whole thing.")
    w("")

    # ---- lifecycle ------------------------------------------------------
    w("## The founder data lifecycle")
    w("")
    w("The path a founder's data actually travels, in order. Each step names "
      "the tables it writes.")
    w("")
    for i, step in enumerate(LIFECYCLE, 1):
        name, text, writes = step[0], step[1], step[2]
        reads = step[3] if len(step) > 3 else []
        w(f"**{i}. {name}** — {text}")
        w("")
        w("  Writes: " + ", ".join(f"`{t}`" for t in writes))
        if reads:
            w("")
            w("  Reads: " + ", ".join(f"`{t}`" for t in reads))
        w("")
    w("**The order is enforced, not just conventional.** Onboarding has to "
      "be finished before Founder DNA can start, and Founder DNA has to be "
      "finished before a diagnosis can start. Five separate checks sit in "
      "front of the diagnosis and it will refuse to begin unless all five "
      "pass:")
    w("")
    w("1. The founder\'s plan includes a diagnosis")
    w("2. Onboarding is complete")
    w("3. They have given permission for a diagnosis specifically")
    w("4. They have not asked us to stop processing their data with AI")
    w("5. Founder DNA is finished")
    w("")
    w("Worth knowing because it is a common surprise: four of those five can "
      "be found by reading the code, and the fifth only shows up when you "
      "actually try to start a diagnosis.")
    w("")

    # ---- complete mapping -----------------------------------------------
    w("## Every table, and where it is used")
    w("")
    w(f"All {schema['totals']['tables']} tables. **Looked after by** is the "
      "part of the code that fills the table in. **Shows up on** is the "
      "screens where that information is involved — see the note at the end "
      "about what that does and does not mean.")
    w("")
    w("| # | Table | Group | What it holds | Looked after by | Shows up on |")
    w("| --: | --- | --- | --- | --- | --- |")
    n = 0
    for part in sorted(by_part):
        for name in sorted(by_part[part]):
            n += 1
            purpose = (D.TABLES.get(name) or "— not yet described —")
            short = purpose.split(". ")[0].rstrip(".")
            if len(short) > 85:
                short = short[:82] + "..."
            areas = usage["api_areas"][name] + usage["service_areas"][name]
            owned = ", ".join(f"`{a}`" for a in areas[:3]) or "—"
            if len(areas) > 3:
                owned += f" +{len(areas) - 3}"
            scr = usage["screens"][name]
            reach = ", ".join(scr[:3]) or "—"
            if len(scr) > 3:
                reach += f" +{len(scr) - 3}"
            if T[name]["rows"] == 0:
                short = f"{short} · **0 rows: {D.empty_short(name)}**"
            w(f"| {n} | `{name}` | {part} | {short} | {owned} | {reach} |")
    w("")

    # ---- per-part detail ------------------------------------------------
    num = 0
    for part in sorted(by_part):
        title, blurb = blurbs[part]
        w("---")
        w("")
        w(f"## Group {part} — {title}")
        w("")
        w(blurb)
        w("")
        for name in sorted(by_part[part]):
            num += 1
            t = T[name]
            w(f"### {num}. `{name}`")
            w("")
            w(D.TABLES.get(name) or "— not yet described —")
            w("")
            parents = sorted({fk["ref_table"] for fk in t["fks"]})
            children = sorted({c for c in T
                               if any(fk["ref_table"] == name
                                      for fk in T[c]["fks"])})
            areas = usage["api_areas"][name] + usage["service_areas"][name]
            w("| | |")
            w("| --- | --- |")
            if t["rows"] == 0:
                w(f"| Rows in this copy | 0 — {D.empty_note(name)} |")
            else:
                w(f"| Rows in this copy | {t['rows']:,} |")
            w(f"| Fields | {len(t['columns'])} |")
            w("| Protective code layer | "
              + (f"yes (`{usage['orm_classes'][name]}`)"
                 if name in usage["orm_classes"]
                 else "**none — reached by direct database commands**") + " |")
            w("| Used by | "
              + (", ".join(f"`{a}`" for a in areas) or "— no reference found —")
              + " |")
            w("| Shows up on | "
              + (", ".join(usage["screens"][name])
                 or "— no screen; used behind the scenes —") + " |")
            w("| Needs these to exist | "
              + (", ".join(f"`{p}`" for p in parents) or "— nothing —") + " |")
            w("| These need it | "
              + (", ".join(f"`{c}`" for c in children) or "— nothing —") + " |")
            w("")
            cols = D.COLUMNS.get(name)
            if cols:
                w("**The fields worth understanding**")
                w("")
                for cn, desc in cols.items():
                    w(f"- `{cn}` — {desc}")
                w("")

    # ---- access ---------------------------------------------------------
    w("---")
    w("")
    w("## Who can see what")
    w("")
    w("The database has a lock on most tables: a rule that says a founder "
      "can only ever see their own rows, enforced by the database itself "
      "rather than trusted to the code. It is the thing that stops one "
      "founder\'s report reaching another founder even if something above "
      "it has a bug.")
    w("")
    w("The last version of this document said every table was locked. **That "
      "is no longer true, and it is not the same in all three copies of the "
      "database.** So here is what was actually measured, and where.")
    w("")
    w(f"In the copy this document describes (`{schema['alembic_head']}`):")
    w("")
    w("| | Count |")
    w("| --- | --: |")
    w(f"| Tables with the lock switched on | {RLS['on']} of {RLS['total']} |")
    w(f"| Rules written | {RLS['policies']} across "
      f"{RLS['tables_with_policy']} tables |")
    w(f"| **Lock on, but no rule written** | {len(RLS['deny_all'])} |")
    w("")
    w("### Those eleven tables, and why it is probably not a fault")
    w("")
    w("These eleven have the lock switched on but no rule saying who may "
      "pass. In a database, that means nobody can — every read comes back "
      "empty and every write fails:")
    w("")
    w(", ".join(f"`{t}`" for t in RLS["deny_all"]))
    w("")
    w("**This is almost certainly a quirk of the test copy, not a problem in "
      "the live system.** The reason is worth understanding, because it has "
      "bitten us before. The rules are written for a specific user account "
      "that the application signs in as. Creating a rule for an account that "
      "does not exist is an error, so those steps are written to skip "
      "themselves when the account is missing — but switching the lock on is "
      "not skipped. This test copy has none of those accounts, so the locks "
      "went on and the rules were skipped.")
    w("")
    w("We know that is the cause because exactly this once broke sign-up on "
      "the live site: the waiting-list table ended up locked with no rule, "
      "every new registration silently failed, and the admin panel showed an "
      "empty queue because it could not read the table either. The fix was "
      "to write those rules so they do not depend on the account existing.")
    w("")
    w("**Two things follow from this.** First, the locks cannot be checked "
      "from this copy of the database — the live one has the accounts, so its "
      "rules will have been created, but somebody should confirm that rather "
      "than assume it. Second, the Supabase copy has the *opposite* problem: "
      "six tables there have no lock at all "
      "(`support_bot_answers`, `support_bot_misses`, `coupons`, "
      "`coupon_redemptions`, `notification_types`, `_perf_baseline`), which "
      "Supabase itself flags as serious, because anyone holding a public key "
      "for that project could read or change every row. Switching the locks "
      "on there without writing the rules first would recreate the sign-up "
      "outage described above, so each one needs a rule designed before the "
      "switch is thrown.")
    w("")
    w("### The usual rule, and the three exceptions")
    w("")
    w("Where rules do exist, nearly all say the same thing: you may see this "
      "row if it is yours. Three groups work differently:")
    w("")
    w("- **Staff only.** `admin_notes`, `admin_audit_log`, "
      "`internal_intelligence_reports`, `webhook_logs` and `llm_call_log`. "
      "No founder can reach these by any route.")
    w("- **Founders may look but not touch.** The conclusions drawn from a "
      "diagnosis, such as `detected_root_causes`. A founder can read their "
      "own results and cannot alter them.")
    w("- **Shared reference material.** Everything in Group A. Readable by "
      "everyone, changed only by a database update.")
    w("")
    w("## Appendix A — Where the \"looked after by\" and \"shows up on\" "
      "columns come from")
    w("")
    w("Those two columns are worked out by reading the code, not written by "
      "hand, so they stay true as the code changes. A table is listed "
      "against a part of the app only because the code there genuinely "
      f"mentions it. {usage['files_scanned']} files were read.")
    w("")
    w("**Two honest limits, worth knowing before you rely on them.**")
    w("")
    w("A table reached in an unusual way can be missed. And **\"shows up "
      "on\" means \"this screen\'s code touches this table\", not "
      "\"this is displayed there\"** — `planning_tasks` lists the privacy "
      "screen, for example, because deleting an account has to clear a "
      "founder\'s tasks, not because any task is shown on that page. Read "
      "the column as *where this information is involved*.")
    w("")
    w("One thing we got wrong and fixed, in case the same idea comes up "
      "again: the first attempt simply searched the code for each table\'s "
      "name. It was useless in both directions at once. `answers` matched "
      "the payments code, `sessions` matched the sign-in code — which means "
      "a sign-in session, an entirely different thing — and anything named "
      "with an ordinary English word like `questions` or `messages` matched "
      "half the codebase through comments alone. Meanwhile `planning_tasks` "
      "came back as used by nothing, because that code never writes the "
      "table\'s name out. It now looks for the specific ways code really "
      "reaches a table.")
    w("")
    nr = usage["no_reference"]
    w(f"**{len(nr)} tables matched nothing at all**: "
      + ", ".join(f"`{t}`" for t in nr) + ". Of those, `alembic_version` "
      "belongs to the update tool rather than to us, `founder_dimensions` "
      "and `founder_dimension_profile` have been replaced, and "
      "`session_context_facts` and `support_bot_answers` are both genuinely "
      "in use but reached in a way this method cannot see.")
    w("")
    w("## Appendix B — Tables with no protective code layer")
    w("")
    w(f"{usage['orm_coverage']['total'] - usage['orm_coverage']['with_model']} "
      f"of {usage['orm_coverage']['total']} tables are read and written with "
      "direct database commands, rather than through the layer of code that "
      "describes their shape and catches mistakes early. The full list is in "
      "the companion document.")
    w("")
    w("The one worth attention is `question_industry_mapping`: "
      f"{T['question_industry_mapping']['rows']:,} rows, central to choosing "
      "which questions suit which industry, and nothing checking that a "
      "change to it still fits what the rest of the code expects.")
    w("")
    print("\n".join(o))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
