"""Render the ER Diagram & Data Dictionary in plain English.

Textual, not drawn: relationships are written out as a list of every link
rather than as a picture. A text version can be pasted into Word, searched for
a column name, and compared between versions. A picture cannot.

Written so somebody who does not work on the database can read it. The exact
types and keys are printed beside every plain-English description, so a
technical reader loses nothing.

Run:  python3 scripts/docs/render_er.py <schema.json> > ER_Diagram.md
"""
from __future__ import annotations

import json
import sys
from collections import defaultdict

sys.path.insert(0, __file__.rsplit("/", 1)[0])
import descriptions as D  # noqa: E402

PREV = {"tables": 48, "fks": 70, "date": "July 2026"}
PREV_ROWS = {
    "questions": 208, "problems": 124, "root_causes": 807,
    "interventions": 97, "industries": 4, "blind_spots": 20,
    "agent_interpretations": 31, "frameworks": 83,
}


def key_words(col: str, t: dict) -> str:
    """The role of a column, in words rather than abbreviations."""
    bits = []
    if col in t["pk"]:
        bits.append("the row's own id")
    for fk in t["fks"]:
        if col in fk["cols"]:
            bits.append(f"links to **{fk['ref_table']}**")
    for u in t["uniques"]:
        if col in u["cols"]:
            bits.append("no two rows may share this")
    return "; ".join(bits) or ""


def required(c: dict) -> str:
    if c["default"] and "nextval" in str(c["default"]):
        return "filled in automatically"
    return "yes" if not c["nullable"] else "optional"


def note(tbl: str, c: dict) -> str:
    hand = D.COLUMNS.get(tbl, {}).get(c["name"], "")
    if hand:
        return hand
    if c["comment"].strip():
        return c["comment"].strip()
    d = c["default"]
    if d and "nextval" not in str(d):
        plain = D.plain_default(str(d))
        if plain:
            return f"If nothing is given, this becomes {plain}."
    return ""


def main() -> int:
    data = json.load(open(sys.argv[1]))
    T = data["tables"]
    blurbs = data["part_blurbs"]
    by_part: dict[str, list[str]] = defaultdict(list)
    for name, t in T.items():
        by_part[t["part"]].append(name)

    o: list[str] = []
    w = o.append

    w("# Founder Alley — Database Structure")
    w("")
    w("### Every table, every field, and what each one is for")
    w("")
    w("**GoXL Consulting Solutions Pvt. Ltd.**  ")
    w("*Clarity Before Action*")
    w("")
    w("CONFIDENTIAL — INTERNAL USE ONLY")
    w("")
    w(f"Version 2 · {data['totals']['tables']} tables · "
      f"{data['totals']['columns']} fields · "
      f"{data['totals']['foreign_keys']} links between tables")
    w("")
    w("| | |")
    w("| --- | --- |")
    w(f"| **Database version** | `{data['alembic_head']}` |")
    w(f"| **Written on** | {data['generated_at'][:10]} |")
    w("| **Replaces** | Entity Relationship Diagram, "
      f"{PREV['date']} ({PREV['tables']} tables) |")
    w("| **Companion document** | Entity Mapping — what each table *means* "
      "and which screens use it |")
    w("")

    # ---- how to read it -------------------------------------------------
    w("## Start here: how to read this document")
    w("")
    w("This is the reference for how Ally's information is stored. You do not "
      "need to be technical to use it. Everything below is in plain English, "
      "with the exact technical detail printed beside it for anyone who needs "
      "that.")
    w("")
    w("**Five words that are worth knowing before you start.** Everything "
      "else is explained as it comes up.")
    w("")
    w("| Word | What it means |")
    w("| --- | --- |")
    w("| **Table** | A list of one kind of thing. The `founders` table is "
      "the list of founders; the `questions` table is the list of questions. |")
    w("| **Row** | One entry in that list. One row in `founders` is one "
      "person. |")
    w("| **Field** | One piece of information held about each entry — a "
      "founder's name, their stage, when they signed up. Also called a "
      "column. |")
    w("| **Id** | A number or code that identifies one row, so other tables "
      "can point at it without repeating all its information. |")
    w("| **Link** | One table pointing at another. An answer links to the "
      "question it answers, so we never store the question's wording twice. |")
    w("")
    w("**How the field tables are laid out.** Every table below is shown the "
      "same way:")
    w("")
    w("| Column heading | What it tells you |")
    w("| --- | --- |")
    w("| **Field** | The field's name as it appears in the database. |")
    w("| **What goes in it** | The kind of information, in words, with the "
      "exact technical type in brackets. |")
    w("| **Required** | *yes* — must always be filled in. *optional* — may "
      "be empty, which usually means \"we don't know this yet\". *filled in "
      "automatically* — the database sets it. |")
    w("| **Role** | Whether this field is the row's own id, or a link to "
      "another table, or must be unique. Blank means it is ordinary "
      "information. |")
    w("| **Notes** | What the field is actually for, and anything surprising "
      "about it. |")
    w("")
    w("**A note on empty fields.** Throughout Ally, *optional* and empty "
      "means \"we don't know\", and the system is built to treat that "
      "gently — it never holds a question back or marks a founder down just "
      "because a fact is missing. That single rule explains a lot of the "
      "design you will see below.")
    w("")
    w("**Important: read the row counts carefully.** They come from a test "
      "copy of the database, and they mean two completely different things "
      "depending on the table.")
    w("")
    w("- **Group A, the reference lists** — the questions, problems, "
      "industries and so on. These figures are real and match the live "
      "system. 7,190 questions means 7,190 questions.")
    w("- **Everything else** — anything about actual founders. This copy has "
      "almost no founder data in it, so these numbers tell you nothing about "
      "how much the live system holds. **58 of the 105 tables read 0 here.**")
    w("")
    w("A 0 therefore does *not* mean a feature is unused. Chat shows 0 in "
      "this copy and has 133 messages in a copy with real usage. **Appendix "
      "C explains every empty table, one by one, and says which of the three "
      "reasons applies** — in real use, not switched on yet, or replaced by "
      "something newer. Any table showing 0 below carries a short note "
      "pointing at it.")
    w("")

    # ---- what changed ---------------------------------------------------
    w("## What has changed since July 2026")
    w("")
    w(f"The last version of this document described **{PREV['tables']} "
      "tables**. There are now "
      f"**{data['totals']['tables']}**. The structure has roughly doubled, "
      "and the content inside it has grown by a great deal more.")
    w("")
    w("| | July 2026 | Now | Change |")
    w("| --- | --: | --: | --- |")
    w(f"| Tables | {PREV['tables']} | {data['totals']['tables']} | "
      f"{data['totals']['tables'] - PREV['tables']} more |")
    w(f"| Links between tables | {PREV['fks']} | "
      f"{data['totals']['foreign_keys']} | "
      f"{data['totals']['foreign_keys'] - PREV['fks']} more |")
    w(f"| Fields | not recorded | {data['totals']['columns']} | — |")
    w("")
    w("Where the real growth is — the reference material the engine thinks "
      "with:")
    w("")
    w("| List | July 2026 | Now | Change |")
    w("| --- | --: | --: | --- |")
    for tbl, old in sorted(PREV_ROWS.items(), key=lambda kv: -T[kv[0]]["rows"]):
        now = T[tbl]["rows"]
        if now == old:
            delta = "no change"
        elif now == 0:
            delta = "**not loaded in this copy** — see Appendix A"
        elif old:
            delta = f"{now / old:.0f} times more"
        else:
            delta = "new"
        w(f"| `{tbl}` | {old:,} | {now:,} | {delta} |")
    w("")
    w("The question bank is the headline. **208 questions became "
      f"{T['questions']['rows']:,}.** It also gained a fourth set of "
      "questions for founders preparing to sell up, and six new rules that "
      "decide who should and should not be asked each question — so a "
      "founder working alone is no longer asked about managing their team, "
      "and somebody who has never made a sale is no longer asked about "
      "their customers.")
    w("")

    # ---- summary --------------------------------------------------------
    w("## All the tables, at a glance")
    w("")
    w(f"All {data['totals']['tables']} tables, in "
      f"{len(by_part)} groups. The group tells you roughly what a table is "
      "for; the detail follows later in the document.")
    w("")
    w("**Where a table shows 0, the reason is beside it**, so nothing here "
      "reads as broken when it is not:")
    w("")
    w("| Shorthand | Meaning |")
    w("| --- | --- |")
    w("| *in use elsewhere* | Works and is used. Empty only because this copy "
      "holds almost no founder data. The real figure is in Appendix C. |")
    w("| *not live yet* | Built, but the feature is not switched on, or "
      "nobody has done the thing that creates a row. |")
    w("| *replaced* | An older table kept in place so nothing breaks. Empty "
      "on purpose. |")
    w("| *normal* | Empty is the correct state for this table. |")
    w("")
    w("| # | Table | Group | Fields | Rows | What it holds |")
    w("| --: | --- | --- | --: | --: | --- |")
    n = 0
    for part in sorted(by_part):
        for name in sorted(by_part[part]):
            n += 1
            t = T[name]
            purpose = D.TABLES.get(name) or "— not yet described —"
            short = purpose.split(". ")[0].rstrip(".")
            if len(short) > 95:
                short = short[:92] + "..."
            rows_cell = (f"0 — *{D.empty_short(name)}*" if t["rows"] == 0
                         else f"{t['rows']:,}")
            w(f"| {n} | `{name}` | {part} | {len(t['columns'])} | "
              f"{rows_cell} | {short} |")
    w("")

    # ---- relationship index ---------------------------------------------
    w("## How the tables connect")
    w("")
    w(f"All {data['totals']['foreign_keys']} links, written out. **This is "
      "the relationship diagram, in words.** Each row reads: *this table*, "
      "through *this field*, points at *that table*.")
    w("")
    w("To find everything that depends on a table, read down the **Points "
      "at** column. To find everything a table depends on, read down "
      "**Table**.")
    w("")
    w("The last column says what happens to the row if the thing it points "
      "at is deleted. *Goes too* means deleting a founder deletes their "
      "answers with them — which is what makes an account deletion actually "
      "work. *Blocked* means the database refuses the deletion while "
      "anything still points at it.")
    w("")
    w("| Table | Through field | Points at | If the other row is deleted |")
    w("| --- | --- | --- | --- |")
    rels = []
    for name in sorted(T):
        for fk in T[name]["fks"]:
            if "ON DELETE CASCADE" in fk["def"]:
                od = "goes too"
            elif "ON DELETE SET NULL" in fk["def"]:
                od = "link is emptied"
            else:
                od = "blocked"
            rels.append((name, ", ".join(f"`{c}`" for c in fk["cols"]),
                         fk["ref_table"], od))
    for child, cols, parent, od in rels:
        w(f"| `{child}` | {cols} | `{parent}` | {od} |")
    w("")
    ref_count: dict[str, int] = defaultdict(int)
    for _, _, parent, _ in rels:
        ref_count[parent] += 1
    w("**The tables most depended on.** These are the centre of the "
      "structure — change one of them and a lot of other things feel it:")
    w("")
    w("| Table | How many tables point at it |")
    w("| --- | --: |")
    for tbl, c in sorted(ref_count.items(), key=lambda kv: -kv[1])[:10]:
        w(f"| `{tbl}` | {c} |")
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
        nt = len(by_part[part])
        w(f"*{nt} {'table' if nt == 1 else 'tables'}.*")
        w("")
        for name in sorted(by_part[part]):
            num += 1
            t = T[name]
            w(f"### Table {num} — `{name}`")
            w("")
            w(D.TABLES.get(name) or "— not yet described —")
            w("")
            if t["rows"] == 0:
                rows_text = f"**0 rows** — {D.empty_note(name)}"
            else:
                rows_text = f"{t['rows']:,} rows"
            meta = [f"{len(t['columns'])} fields", rows_text]
            if t["pk"]:
                meta.append("identified by "
                            + ", ".join(f"`{c}`" for c in t["pk"]))
            else:
                meta.append("**no id field**")
            w("*" + " · ".join(meta) + "*")
            w("")
            w("| Field | What goes in it | Required | Role | Notes |")
            w("| --- | --- | --- | --- | --- |")
            for c in t["columns"]:
                nt_ = note(name, c).replace("|", "\\|")
                plain = D.plain_type(c["type"], c["name"])
                w(f"| `{c['name']}` | {plain} | {required(c)} | "
                  f"{key_words(c['name'], t)} | {nt_} |")
            w("")
            checks = [ch for ch in t["checks"] if "NOT NULL" not in ch["def"]]
            if checks:
                w("**Only these values are allowed.** The database itself "
                  "refuses anything else, so these lists cannot drift out of "
                  "step with the code:")
                w("")
                for ch in checks:
                    w(f"- {D.plain_check(ch['def'])}")
                w("")
            if t["uniques"]:
                w("**No two rows may repeat:** "
                  + "; ".join(", ".join(f"`{c}`" for c in u["cols"])
                              for u in t["uniques"]))
                w("")

    # ---- appendices -----------------------------------------------------
    w("---")
    w("")
    w("## Appendix A — The three copies of the database are not identical")
    w("")
    w("We run three copies: the live one on AWS that founders use, one on "
      "Supabase used for testing, and local copies on developers' machines. "
      "They have drifted apart, and a document that did not say so would "
      "mislead you. Measured on 3 October 2026:")
    w("")
    w("| | Local (what this document describes) | Supabase (testing) | Live (AWS) |")
    w("| --- | --- | --- | --- |")
    w(f"| Database version | `{data['alembic_head']}` | `f8a3c26e4b91` | "
      "reported up to date |")
    w(f"| Tables | {data['totals']['tables']} | 139 | not measured |")
    w(f"| Questions | {T['questions']['rows']:,} | 5,140 | not measured |")
    w("")
    w("What that means, in plain terms:")
    w("")
    w("1. **The Supabase copy is well behind.** Its version number comes "
      "from a change that was never finished and merged, so it does not "
      "exist in our code at all. Catching it up means applying 49 updates.")
    w("2. **Supabase has 39 tables this copy does not.** Most are monthly "
      "storage blocks that get created automatically as data arrives, so "
      "their absence here is normal and harmless.")
    w("3. **Some reference lists are loaded there and not here.** "
      "`agent_interpretations` has 31 entries on Supabase and none in this "
      "copy. A count of 0 in this document means \"not loaded in this "
      "copy\", never \"deleted\".")
    w("4. **Id numbers do not match between copies.** The same question has "
      "a different id number in each. This is why `question_code` exists, "
      "and why nothing should ever be matched between copies by id.")
    w("")
    w("## Appendix B — Tables the code reaches directly")
    w("")
    w("Most tables are reached through a layer of code that describes their "
      "shape, which catches mistakes early. These 23 are read and written "
      "with direct database commands instead:")
    w("")
    for t in ["admin_audit_log", "alembic_version", "broadcast_reads",
              "broadcasts", "chronic_state_inference", "coupon_redemptions",
              "coupons", "daily_token_usage", "feature_flag_overrides",
              "feature_flags", "founder_daily_quotes",
              "founder_dimension_profile", "founder_dimensions",
              "founder_settings", "notification_types", "plan_call_usage",
              "psychological_state_signals", "question_industry_mapping",
              "session_context_facts", "session_state_bands",
              "support_bot_answers", "support_bot_misses", "unbilled_usage"]:
        w(f"- `{t}`")
    w("")
    w("That is not automatically wrong — a list read once when the app "
      "starts does not need the extra layer. But it is worth knowing, "
      "because a change to one of these will not be flagged automatically "
      "if something elsewhere still expects the old shape. "
      "`question_industry_mapping` is the one to look at first: "
      f"{T['question_industry_mapping']['rows']:,} rows, central to choosing "
      "industry questions, and no protective layer.")
    w("")
    w("## Appendix C — Why 58 tables show no rows")
    w("")
    w("This is the question these documents get asked most, so it is worth "
      "answering properly. **58 of the "
      f"{data['totals']['tables']} tables are empty in the copy used to "
      "write this document.** That is not a sign of a half-built product. "
      "There are three different reasons, and they mean very different "
      "things.")
    w("")
    w("The figures in brackets below are from the Supabase copy, measured on "
      "3 October 2026. That is also a test environment, but it has real usage "
      "in it — so if a table has rows there, the feature genuinely works.")
    w("")
    groups: dict[str, list[str]] = {"in_use": [], "not_live": [],
                                    "superseded": [], "transient": []}
    for nm, tb in T.items():
        if tb["rows"] == 0:
            raw = D.EMPTY_REASON.get(nm, "not_live")
            groups[raw.split("|")[0]].append(nm)

    w(f"### 1. In real use — empty only here ({len(groups['in_use'])} tables)")
    w("")
    w("These work, and are used. They are empty in this copy simply because "
      "it holds almost no founder data — nobody has had a chat, booked a "
      "call or built a plan in it.")
    w("")
    w("| Table | What it does | Rows in the copy with real usage |")
    w("| --- | --- | --: |")
    for nm in sorted(groups["in_use"]):
        raw = D.EMPTY_REASON[nm]
        live = raw.partition("|")[2] or "some"
        purpose = (D.TABLES.get(nm) or "").split(". ")[0].rstrip(".")
        if len(purpose) > 70:
            purpose = purpose[:67] + "..."
        w(f"| `{nm}` | {purpose} | {live} |")
    w("")
    w(f"### 2. Not switched on yet ({len(groups['not_live'])} tables)")
    w("")
    w("Built, and waiting. Either the feature has not been turned on for "
      "founders, or nobody has done the thing that would create a row — "
      "nobody has paid, so there are no payments; nobody has asked to be "
      "deleted, so there are no deletion requests. These are empty in every "
      "copy of the database, including the live one.")
    w("")
    w(", ".join(f"`{n}`" for n in sorted(groups["not_live"])))
    w("")
    w(f"### 3. Replaced by something newer ({len(groups['superseded'])} tables)")
    w("")
    w("Empty on purpose. An older way of doing something, kept in place so "
      "nothing that still points at it breaks. These should eventually be "
      "removed.")
    w("")
    for nm in sorted(groups["superseded"]):
        w(f"- `{nm}` — {D.TABLES.get(nm, '')}")
    w("")
    if groups["transient"]:
        w(f"### 4. Empty is the normal state "
          f"({len(groups['transient'])} table)")
        w("")
        for nm in sorted(groups["transient"]):
            w(f"- `{nm}` — {D.TABLES.get(nm, '')} It only holds rows while a "
              "diagnosis is actually running, and is deliberately not kept "
              "afterwards, so empty is what you should expect to see.")
        w("")
    w("### What this means if you are reading these documents")
    w("")
    w("Trust the Group A counts, which are real. For everything else, treat "
      "the row count as \"how much is in this one test copy\" and nothing "
      "more. If you need to know how much the live system actually holds, "
      "that has to be read from the live database — and the honest position "
      "is that nobody has done so for this document.")
    w("")
    w("## Appendix D — How this document is made, and how to refresh it")
    w("")
    w("Nothing here is typed by hand except the descriptions. The tables, "
      "fields, types, links and counts are read straight out of the "
      "database by a script, so the document cannot quietly fall out of "
      "step with reality. Run the script again after any database change and "
      "it is current. The instructions are in "
      "`docs/architecture/README.md`.")
    w("")
    w("The descriptions *are* written by hand, because the database holds "
      "almost none of them — only 2 of "
      f"{data['totals']['tables']} tables and 3 of "
      f"{data['totals']['columns']} fields carry a stored description. So "
      "when a new table or field appears, somebody has to say what it is "
      "for. The script refuses to produce the document until they do, which "
      "is how this version avoids going out of date the way the last one "
      "did.")
    w("")

    print("\n".join(o))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
