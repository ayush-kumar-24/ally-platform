"""A Founder DNA card dropped for having no read is now accounted for.

A dimension whose answers name a moment without describing it gets no card --
a heading reading EMOTIONAL INTELLIGENCE over "Our Halol plant head, Ramesh,
2022" promises a reading its content cannot keep. Dropping it is right.

Dropping it in SILENCE was not. A founder answers fourteen dimensions and sees
nine cards; with nothing said, that reads as the report having lost their
answers rather than as a judgement made on purpose. This went live the day the
reads flag was switched on, which is why it matters now and did not before.
"""

from __future__ import annotations

from app.api.v1.reports.document import _facts_html, _unread_note


def _facts(**over):
    facts = {
        "core_values": ["A sales manager gave nine percent away without asking."],
        "_reads": {"core_values": "You mind more about the promise than the quarter."},
    }
    facts.update(over)
    return facts


# --- the note itself ---------------------------------------------------------

def test_the_founder_is_told_how_many_answers_have_no_card():
    html = _facts_html(_facts(_unread_dimensions=4))
    assert "4 more of your answers have no card here" in html


def test_one_dropped_answer_reads_as_one():
    html = _facts_html(_facts(_unread_dimensions=1))
    assert "1 more of your answer has no card here" in html


def test_the_note_says_it_was_a_choice_not_a_failure():
    """The whole point. "Ally leaves a card out" is the same promise
    _unpopulated_note makes one section down."""
    html = _facts_html(_facts(_unread_dimensions=2))
    assert "leaves a card out rather than putting a guess under a heading" in html


def test_the_note_does_not_blame_the_founder_for_their_answer():
    html = _facts_html(_facts(_unread_dimensions=2))
    for blame in ("too short", "unclear", "vague", "you did not", "failed"):
        assert blame not in html.lower()


# --- when there is nothing to say ---------------------------------------------

def test_no_note_when_every_dimension_got_a_card():
    html = _facts_html(_facts())
    assert "no card here" not in html


def test_no_note_for_a_count_of_zero():
    assert _unread_note({"_unread_dimensions": 0}) == ""


def test_a_junk_count_is_ignored_rather_than_rendered():
    """Facts are engine-owned and open-ended; a bad value must not print a
    broken sentence to a founder."""
    assert _unread_note({"_unread_dimensions": "lots"}) == ""
    assert _unread_note({"_unread_dimensions": None}) == ""
    assert _unread_note({}) == ""


# --- the shape of the page -----------------------------------------------------

def test_the_count_never_renders_as_a_card_of_its_own():
    """factList() and _facts_html both skip underscore keys. If this ever
    rendered as a row it would read "Unread Dimensions / 4"."""
    html = _facts_html(_facts(_unread_dimensions=4))
    assert "Unread Dimensions" not in html
    assert ">4<" not in html


def test_the_note_comes_after_the_cards_not_before():
    html = _facts_html(_facts(_unread_dimensions=3))
    assert html.index("You mind more") < html.index("no card here")


def test_a_section_where_everything_was_dropped_still_explains_itself():
    """The worst version of this bug, not the mildest: an empty Founder DNA
    section with no word about why."""
    html = _facts_html({"_unread_dimensions": 11})
    assert "11 more of your answers have no card here" in html


def test_other_sections_are_untouched():
    """_facts_html renders every section's facts. Only Founder DNA carries this
    key, so nothing else should gain a footnote."""
    html = _facts_html({"stated_symptom": "Margins are slipping."})
    assert "no card here" not in html


# --- end to end: the generator produces the count ----------------------------

def _dna_facts(**payload_kw):
    from app.api.v1.reports.generator import ReportNarrativeGenerator
    from app.api.v1.reports.payload import ReportPayload

    payload = ReportPayload(
        report_id=1, founder_id=1, session_id=1, founder_name="Test",
        tone_code="T", tone_persona="Auditor", session_state="stable",
        distress_acknowledged_first=False, overall_confidence_score=62.0,
        business_health_overall=31, business_health_band="Critical Gap",
        pillars=(), red_flag_pillars=(), archetype=None, top_root_causes=(),
        confirm_actions=(), solve_actions=(),
        founder_origin="2013.",
        phase2_dimensions={
            "core_values": ("A sales manager gave 9% away without asking.",),
            "emotional_intelligence": ("Our Halol plant head, Ramesh, 2022.",),
            "focus_attention": ("Monday.",),
        },
        **payload_kw,
    )
    _slots, facts = ReportNarrativeGenerator()._slots_and_facts(
        "founder_dna", payload, False)
    return facts


def test_the_generator_counts_what_it_dropped():
    facts = _dna_facts(
        reads_attempted=True,
        dimension_reads={"core_values": "You mind more about the promise."},
    )
    assert "emotional_intelligence" not in facts
    assert facts["_unread_dimensions"] >= 2        # emotional_intelligence, focus_attention


def test_a_report_from_before_reads_counts_nothing():
    """Every card is kept on an older report, so there is nothing to explain
    and the note must not appear."""
    facts = _dna_facts(reads_attempted=False, dimension_reads={})
    assert "_unread_dimensions" not in facts
    assert _unread_note(facts) == ""


def test_the_count_survives_the_founder_facing_filter():
    """generator._founder_facts strips internal keys and empty values. If it
    stripped this one the note would silently never render."""
    from app.api.v1.reports.generator import _founder_facts

    facts = _founder_facts(_dna_facts(
        reads_attempted=True,
        dimension_reads={"core_values": "You mind more about the promise."},
    ))
    assert facts.get("_unread_dimensions")
    assert "no card here" in _unread_note(facts)
