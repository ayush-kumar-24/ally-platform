"""The action plan behind the next steps -- /reports/{id}/action-plan.

What these pin down is the SPLIT. "Next steps" and "Recommendations" used to
render the same flattened list of action lines, so the two sidebar entries
showed one list twice. The plan now answers a different question -- how to
reach each of those lines -- and the thing most worth protecting is that it is
still talking about THOSE lines: same cap, same order, one card per visible
step. A test that only checked "returns some steps" would pass while the two
pages drifted apart again.
"""

from types import SimpleNamespace

import pytest

from app.api.v1.reports.action_plan import build_action_plan
from app.api.v1.reports.generator import capped_action_lines
from app.api.v1.reports.payload import action_items


class _FakeResult:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows


class _FakeDb:
    """Returns the given intervention rows for any select, and counts calls.

    The query itself is a plain `select(...).where(id.in_(...))`; what the test
    cares about is the mapping from row to card and that the plan asks for the
    interventions ONCE rather than per step.
    """

    def __init__(self, rows):
        self.rows = rows
        self.calls = 0

    def execute(self, _stmt):
        self.calls += 1
        return _FakeResult(self.rows)


def _row(intervention_id, domain, frameworks):
    return SimpleNamespace(
        intervention_id=intervention_id,
        capability_domain=domain,
        recommended_frameworks=frameworks,
    )


def _report(confirm=(), solve=()):
    return SimpleNamespace(confirm_actions=list(confirm), solve_actions=list(solve))


FRAMEWORKS = [
    {"name": "Operating Model Canvas", "brief": "Define decision rights."},
    {"name": "RACI Matrix", "brief": "Clarify ownership."},
    {"name": "Business Capability Mapping", "brief": "Organize around capabilities."},
    {"name": "Team Topologies", "brief": "Structure teams around value streams."},
]


def test_one_card_per_visible_step_not_per_intervention():
    """Three lines from ONE intervention are three cards.

    The 3+3 cap takes LINES, so a single intervention can supply all three
    confirm lines -- which is exactly the shape the founder in the bug report
    had. Carding by intervention would collapse those three visible steps into
    one card and leave two of them unexplained.
    """
    report = _report(confirm=[{
        "intervention_id": 45,
        "priority": 1,
        "next_actions": ["Identify the five processes.",
                         "Build a RACI matrix.",
                         "List the top three bottlenecks."],
    }])
    groups = build_action_plan(_FakeDb([_row(45, "Organizational Design", FRAMEWORKS)]), report)

    assert len(groups) == 1, "three lines from one intervention are ONE job"
    assert [s.step for s in groups[0].steps] == [
        "Identify the five processes.",
        "Build a RACI matrix.",
        "List the top three bottlenecks.",
    ]
    assert groups[0].focus == "Organizational Design"
    # The methods are stated ONCE for the job, not repeated per step.
    assert len(groups[0].frameworks) == 3


def test_steps_match_the_lines_the_report_section_shows():
    """Lockstep with priority_actions: same cap, same order, same text.

    Both sides go through capped_action_lines, so this fails the moment one of
    them grows its own copy of the rule.
    """
    confirm = [{"intervention_id": 1, "priority": 1,
                "next_actions": [f"confirm {i}" for i in range(5)]}]
    solve = [{"intervention_id": 2, "priority": 2,
              "next_actions": [f"solve {i}" for i in range(5)]}]
    report = _report(confirm=confirm, solve=solve)

    expected = [
        line
        for side in (action_items(confirm), action_items(solve))
        for group in capped_action_lines(side)
        for line in group["next_actions"]
    ]
    groups = build_action_plan(_FakeDb([]), report)

    lines = [s.step for g in groups for s in g.steps]
    assert lines == expected
    assert len(expected) == 6          # the 3+3 cap, not all ten lines
    assert [g.type for g in groups] == ["confirm", "solve"]


def test_frameworks_are_capped_and_keep_curation_order():
    report = _report(solve=[{"intervention_id": 46, "priority": 1,
                             "next_actions": ["Document one workflow."]}])
    groups = build_action_plan(_FakeDb([_row(46, "Process Scaling", FRAMEWORKS)]), report)

    assert [f.name for f in groups[0].frameworks] == [
        "Operating Model Canvas", "RACI Matrix", "Business Capability Mapping",
    ]
    assert groups[0].frameworks[0].brief == "Define decision rights."
    assert all(f.source == "library" for f in groups[0].frameworks)


@pytest.mark.parametrize("frameworks", [None, [], [{"brief": "no name"}], [{"name": "   "}]])
def test_an_intervention_with_no_usable_frameworks_invents_nothing(frameworks):
    """Empty, not filled in. The page says it has no method for this step
    rather than printing generic advice under the founder's own diagnosis --
    the same rule the deleted hardcoded ACTIONS list was removed for."""
    report = _report(solve=[{"intervention_id": 9, "priority": 1,
                             "next_actions": ["Do the thing."]}])
    groups = build_action_plan(_FakeDb([_row(9, None, frameworks)]), report)

    assert len(groups) == 1
    assert groups[0].frameworks == []
    assert groups[0].focus is None


def test_a_bare_string_framework_is_kept_as_a_name():
    report = _report(solve=[{"intervention_id": 9, "priority": 1,
                             "next_actions": ["Do the thing."]}])
    groups = build_action_plan(_FakeDb([_row(9, "Ops", ["Jobs To Be Done"])]), report)

    assert [(f.name, f.brief) for f in groups[0].frameworks] == [("Jobs To Be Done", None)]


def test_blank_action_lines_are_dropped():
    report = _report(confirm=[{"intervention_id": 3, "priority": 1,
                               "next_actions": ["  ", "Real step.", ""]}])
    groups = build_action_plan(_FakeDb([_row(3, "Ops", [])]), report)

    assert [s.step for g in groups for s in g.steps] == ["Real step."]


def test_interventions_are_fetched_once_for_the_whole_plan():
    report = _report(
        confirm=[{"intervention_id": 1, "priority": 1, "next_actions": ["a", "b"]}],
        solve=[{"intervention_id": 2, "priority": 2, "next_actions": ["c", "d"]}],
    )
    db = _FakeDb([_row(1, "A", FRAMEWORKS), _row(2, "B", FRAMEWORKS)])
    build_action_plan(db, report)

    assert db.calls == 1


def test_a_report_with_no_actions_produces_no_plan_and_no_query():
    db = _FakeDb([])
    assert build_action_plan(db, _report()) == []
    assert db.calls == 0


@pytest.mark.parametrize("sentinel", [None, 0])
def test_generated_lines_carry_no_borrowed_method(sentinel):
    """None (balancer-authored) and 0 (LLM fallback) both mean "no library row".

    Looking either one up would miss and, worse, a lookup that silently matched
    would attach a curated method to a line nobody curated. They are dropped
    before the query, so the plan asks for nothing at all here.
    """
    report = _report(solve=[{"intervention_id": sentinel, "priority": 1,
                             "next_actions": ["Written to complete the plan."]}])
    db = _FakeDb([_row(1, "Ops", FRAMEWORKS)])
    groups = build_action_plan(db, report)

    assert db.calls == 0
    assert len(groups) == 1
    assert groups[0].frameworks == []


# --- the generated half: methods for steps the library cannot cover ---------
#
# These pin the two properties that make a generated method safe to show at
# all: it never displaces a reviewed one, and it never pretends to be one.

from app.api.v1.reasoning.engines import action_method_llm
from app.api.v1.reports import action_plan as action_plan_mod


class _FillDb(_FakeDb):
    def __init__(self, rows):
        super().__init__(rows)
        self.commits = 0

    def commit(self):
        self.commits += 1

    def rollback(self):  # pragma: no cover -- only on a storage failure
        pass


def _fillable_report(confirm=(), solve=(), methods=None):
    """A real (unsaved) FounderReport, not a namespace.

    `ensure_action_methods` calls `flag_modified` to mark the jsonb dirty --
    a mutated dict is invisible to SQLAlchemy otherwise, and the cache would
    silently never persist -- and that needs an instrumented instance.
    """
    from app.models import FounderReport

    return FounderReport(
        founder_id=7,
        confirm_actions=list(confirm),
        solve_actions=list(solve),
        action_methods=methods if methods is not None else {},
    )


@pytest.fixture
def llm_on(monkeypatch):
    monkeypatch.setattr(action_plan_mod.settings, "ACTION_PLAN_METHODS_LLM", True)


def test_a_curated_method_is_never_replaced_by_a_generated_one(llm_on):
    """The cache is consulted only where the library said nothing. A reviewed
    method outranks anything a model wrote, so a cache entry that collides with
    a curated step must lose."""
    report = _fillable_report(
        solve=[{"intervention_id": 46, "priority": 1, "next_actions": ["Document one workflow."]}],
        methods={"Document one workflow.": [{"name": "Generated Thing", "brief": "no"}]},
    )
    groups = build_action_plan(_FakeDb([_row(46, "Process Scaling", FRAMEWORKS)]), report)

    assert [f.name for f in groups[0].frameworks] == [
        "Operating Model Canvas", "RACI Matrix", "Business Capability Mapping",
    ]
    assert all(f.source == "library" for f in groups[0].frameworks)


def test_a_generated_method_is_labelled_as_generated(llm_on):
    report = _fillable_report(
        solve=[{"intervention_id": None, "priority": 1, "next_actions": ["Written to fill the plan."]}],
        methods={"Written to fill the plan.": [{"name": "Five Whys", "brief": "Ask why until the cause stops moving."}]},
    )
    groups = build_action_plan(_FillDb([]), report)

    method = groups[0].steps[0].method
    assert (method.name, method.source) == ("Five Whys", "ally")
    assert method.brief == "Ask why until the cause stops moving."


def test_nothing_is_pending_while_the_flag_is_off(monkeypatch):
    monkeypatch.setattr(action_plan_mod.settings, "ACTION_PLAN_METHODS_LLM", False)
    report = _fillable_report(solve=[{"intervention_id": None, "priority": 1,
                                      "next_actions": ["Do the thing."]}])
    groups = build_action_plan(_FillDb([]), report)

    assert all(s.method is None for s in groups[0].steps)
    assert action_plan_mod.pending_steps(report, groups) == []


def test_a_step_the_model_declined_is_asked_about_once(llm_on):
    """A decline is stored as an empty list. `_cached_methods` drops it, so
    without the raw-key check it would look identical to a never-tried step and
    be re-sent on every view forever."""
    report = _fillable_report(
        solve=[{"intervention_id": None, "priority": 1, "next_actions": ["Do the thing."]}],
        methods={"Do the thing.": []},
    )
    groups = build_action_plan(_FillDb([]), report)

    assert groups[0].steps[0].method is None
    assert action_plan_mod.pending_steps(report, groups) == []


def test_every_step_is_asked_about_and_carries_the_reviewed_options(llm_on, monkeypatch):
    """Every step without a method, not only the ones the library misses.

    The reviewed methods belong to the INTERVENTION, which here covers two
    steps, so the library has no opinion about which of them fits which step.
    That pick is the judgement the curation never made. The reviewed names ride
    along as `options` so the answer is a choice among them wherever one fits,
    rather than something invented beside them.
    """
    sent = {}

    def _fake_methods(provider, steps, **kw):
        sent["steps"] = steps
        return {0: {"name": "RACI Matrix", "brief": "Write who owns what.", "source": "library"}}

    monkeypatch.setattr(action_plan_mod, "provider_for_task", lambda *a, **k: object())
    monkeypatch.setattr(action_plan_mod, "methods_for_steps", _fake_methods)

    report = _fillable_report(
        confirm=[{"intervention_id": 45, "priority": 1,
                  "next_actions": ["Covered step.", "Second covered step."]}],
    )
    db = _FillDb([_row(45, "Organizational Design", FRAMEWORKS)])
    action_plan_mod.ensure_action_methods(db, report)

    assert [s["step"] for s in sent["steps"]] == ["Covered step.", "Second covered step."]
    # The reviewed list is offered, not imposed.
    assert [o["name"] for o in sent["steps"][0]["options"]][:2] == [
        "Operating Model Canvas", "RACI Matrix",
    ]
    assert report.action_methods["Covered step."]["name"] == "RACI Matrix"
    assert db.commits == 1


def test_a_step_with_no_method_falls_back_to_the_job_list(llm_on):
    """Until a step has its own, the group's reviewed methods are what shows.

    A list for the whole job beats nothing, and it is exactly what the page
    showed before per-step methods existed -- so the first view of a report is
    the old page, not an empty one.
    """
    report = _fillable_report(
        confirm=[{"intervention_id": 45, "priority": 1, "next_actions": ["A step."]}])
    groups = build_action_plan(_FillDb([_row(45, "Ops", FRAMEWORKS)]), report)

    assert groups[0].steps[0].method is None
    assert [f.name for f in groups[0].frameworks][:1] == ["Operating Model Canvas"]


def test_a_declined_job_is_recorded_so_it_is_not_re_sent(llm_on, monkeypatch):
    """A partial result records the jobs the model passed on. Two uncovered
    groups, one answered: the other is stored as [] rather than left absent,
    so it is asked once instead of on every view forever."""
    monkeypatch.setattr(action_plan_mod, "provider_for_task", lambda *a, **k: object())
    monkeypatch.setattr(action_plan_mod, "methods_for_steps",
                        lambda provider, steps, **kw: {0: [{"name": "Five Whys", "brief": None}]})

    report = _fillable_report(
        confirm=[{"intervention_id": None, "priority": 1, "next_actions": ["First job."]}],
        solve=[{"intervention_id": None, "priority": 2, "next_actions": ["Second job."]}],
    )
    db = _FillDb([])
    action_plan_mod.ensure_action_methods(db, report)

    assert report.action_methods["Second job."] == {}
    assert action_plan_mod.pending_steps(report, build_action_plan(db, report)) == []


def test_a_failed_call_records_nothing_and_stays_retryable(llm_on, monkeypatch):
    """Nothing-at-all is treated as the failure. A call that errors must leave
    the steps pending; only a partial result records declines."""
    monkeypatch.setattr(action_plan_mod, "provider_for_task", lambda *a, **k: object())
    monkeypatch.setattr(action_plan_mod, "methods_for_steps", lambda *a, **k: {})

    report = _fillable_report(solve=[{"intervention_id": None, "priority": 1,
                                      "next_actions": ["Do the thing."]}])
    db = _FillDb([])
    action_plan_mod.ensure_action_methods(db, report)

    assert report.action_methods == {}
    assert db.commits == 0
    assert len(action_plan_mod.pending_steps(report, build_action_plan(db, report))) == 1


def test_a_provider_that_raises_never_reaches_the_caller(llm_on, monkeypatch):
    def _boom(*a, **k):
        raise RuntimeError("no routing row")

    monkeypatch.setattr(action_plan_mod, "provider_for_task", _boom)
    report = _fillable_report(solve=[{"intervention_id": None, "priority": 1,
                                      "next_actions": ["Do the thing."]}])

    action_plan_mod.ensure_action_methods(_FillDb([]), report)   # must not raise
    assert report.action_methods == {}


# --- the engine's reply parsing ---------------------------------------------


def test_the_parser_accepts_a_fenced_reply_and_marks_the_source():
    reply = '```json\n{"1": {"name": "Five Whys", "brief": "Ask why until it stops moving."}}\n```'
    assert action_method_llm._parse(reply, {"1"}) == {
        "1": {"name": "Five Whys", "brief": "Ask why until it stops moving.", "source": "ally"}
    }


def test_the_parser_marks_a_reviewed_name_as_library():
    """`source` is decided here, from the options that step was offered -- not
    by the model, which could otherwise promote its own invention to reviewed
    content simply by claiming it."""
    reply = '{"1": {"name": "the mom test", "brief": "Ask what they did."}}'
    out = action_method_llm._parse(reply, {"1"}, {"1": {"The Mom Test"}})
    assert out["1"]["source"] == "library"          # case-insensitive match


def test_the_parser_marks_an_invented_name_as_ally():
    reply = '{"1": {"name": "Something New", "brief": "Do the thing."}}'
    out = action_method_llm._parse(reply, {"1"}, {"1": {"The Mom Test"}})
    assert out["1"]["source"] == "ally"


def test_the_parser_takes_the_first_entry_when_a_list_comes_back():
    """Models answer with a list anyway. Its first entry is the answer, not a
    reason to leave the step with nothing."""
    reply = '{"1": [{"name": "Five Whys", "brief": "Ask why."}, {"name": "Other"}]}'
    assert action_method_llm._parse(reply, {"1"})["1"]["name"] == "Five Whys"


def test_the_parser_drops_a_step_number_nobody_asked_about():
    """A method for a step that is not in the input is the shape a hallucinated
    step arrives in -- the founder would read advice for a move they were never
    given."""
    reply = '{"1": {"name": "Real"}, "9": {"name": "Invented"}}'
    assert set(action_method_llm._parse(reply, {"1"})) == {"1"}


def test_the_parser_drops_a_nameless_method():
    """A brief with nothing to attach it to is not a method."""
    reply = '{"1": {"brief": "no name"}, "2": {"name": "Real", "brief": "x"}}'
    out = action_method_llm._parse(reply, {"1", "2"})
    assert set(out) == {"2"}


def test_the_parser_returns_nothing_for_an_unusable_reply():
    for reply in ("", "sorry, I can't help with that", "[1, 2, 3]", "{not json}"):
        assert action_method_llm._parse(reply, {"1"}) == {}


def test_the_prompt_says_whether_a_step_is_a_check_or_a_change():
    """"confirm" and "solve" mean nothing to a model that has not read the
    pipeline, and they change what a good method is."""
    body = action_method_llm._prompt([
        {"step": "Check the churn number.", "type": "confirm", "focus": "Retention"},
        {"step": "Rewrite onboarding.", "type": "solve", "focus": None},
    ])
    assert "1. [a check to run before acting] Check the churn number. (area: Retention)" in body
    assert "2. [a change to make] Rewrite onboarding." in body


# --- plain English for the curated briefs ------------------------------------
#
# The seeded briefs were written for a reader who already knows the vocabulary.
# Live on 2026-10-13, a founder's card read:
#
#     Define what you do relative to the alternative a specific person would
#     otherwise choose, in their words rather than your category's.
#
# These pin the two things that make rewriting them safe: the method NAME is
# never touched, and a brief with no rewrite keeps its curated wording rather
# than losing its explanation.


def test_a_cached_rewrite_replaces_the_brief_but_never_the_name(llm_on):
    """The name is what a founder googles. Renaming "The Mom Test" would cut
    them off from everything written about it."""
    report = _fillable_report(
        solve=[{"intervention_id": 46, "priority": 1, "next_actions": ["Do the thing."]}],
        methods={"_briefs": {"Operating Model Canvas": "Write down who decides what."}},
    )
    groups = build_action_plan(_FillDb([_row(46, "Ops", FRAMEWORKS)]), report)

    by_name = {f.name: f for f in groups[0].frameworks}
    assert by_name["Operating Model Canvas"].brief == "Write down who decides what."
    assert by_name["Operating Model Canvas"].source == "library"
    # Untouched: no rewrite cached for this one.
    assert by_name["RACI Matrix"].brief == "Clarify ownership."


def test_a_brief_with_no_rewrite_keeps_the_curated_wording(llm_on):
    """Dense beats absent. Dropping the explanation because it has not been
    simplified yet would make the page worse, not better."""
    report = _fillable_report(
        solve=[{"intervention_id": 46, "priority": 1, "next_actions": ["Do the thing."]}],
        methods={"_briefs": {}},
    )
    groups = build_action_plan(_FillDb([_row(46, "Ops", FRAMEWORKS)]), report)

    assert groups[0].frameworks[0].brief == "Define decision rights."


def test_generated_methods_are_not_re_translated(llm_on):
    """They were written in plain language to begin with. A second pass is a
    model paraphrasing itself, which only loses meaning."""
    report = _fillable_report(
        solve=[{"intervention_id": None, "priority": 1, "next_actions": ["Do the thing."]}],
        methods={
            "Do the thing.": {"name": "Five Whys", "brief": "Ask why until it stops moving."},
            "_briefs": {"Five Whys": "SOMETHING ELSE"},
        },
    )
    groups = build_action_plan(_FillDb([]), report)

    assert groups[0].steps[0].method.brief == "Ask why until it stops moving."


def test_only_un_attempted_curated_briefs_are_sent(llm_on):
    report = _fillable_report(
        solve=[{"intervention_id": 46, "priority": 1, "next_actions": ["Do the thing."]}],
        methods={"_briefs": {"Operating Model Canvas": "already done"}},
    )
    groups = build_action_plan(_FillDb([_row(46, "Ops", FRAMEWORKS)]), report)

    pending = action_plan_mod.pending_briefs(report, groups)
    assert "Operating Model Canvas" not in pending
    assert pending["RACI Matrix"] == "Clarify ownership."


def test_a_declined_brief_is_asked_about_once(llm_on, monkeypatch):
    """Recorded as an empty string. `_cached_briefs` drops it, so without the
    raw-key check it would look identical to a never-tried one."""
    monkeypatch.setattr(action_plan_mod, "provider_for_task", lambda *a, **k: object())
    monkeypatch.setattr(action_plan_mod, "methods_for_steps", lambda *a, **k: {})
    monkeypatch.setattr(action_plan_mod, "plain_briefs",
                        lambda provider, briefs, **kw: {"Operating Model Canvas": "Write who decides."})

    report = _fillable_report(
        solve=[{"intervention_id": 46, "priority": 1, "next_actions": ["Do the thing."]}])
    db = _FillDb([_row(46, "Ops", FRAMEWORKS)])
    action_plan_mod.ensure_action_methods(db, report)

    stored = report.action_methods["_briefs"]
    assert stored["Operating Model Canvas"] == "Write who decides."
    assert stored["RACI Matrix"] == ""            # declined, recorded, not re-sent
    assert action_plan_mod.pending_briefs(report, build_action_plan(db, report)) == {}


def test_a_failed_rewrite_call_records_nothing_and_stays_retryable(llm_on, monkeypatch):
    monkeypatch.setattr(action_plan_mod, "provider_for_task", lambda *a, **k: object())
    monkeypatch.setattr(action_plan_mod, "methods_for_steps", lambda *a, **k: {})
    monkeypatch.setattr(action_plan_mod, "plain_briefs", lambda *a, **k: {})

    report = _fillable_report(
        solve=[{"intervention_id": 46, "priority": 1, "next_actions": ["Do the thing."]}])
    db = _FillDb([_row(46, "Ops", FRAMEWORKS)])
    action_plan_mod.ensure_action_methods(db, report)

    assert report.action_methods == {}
    assert db.commits == 0
    assert action_plan_mod.pending_briefs(report, build_action_plan(db, report))
