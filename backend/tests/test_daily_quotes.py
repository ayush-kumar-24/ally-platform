"""Choosing each founder's two lines: the narrowing, the parsing, the fallback.

The failure this whole feature exists to fix is "every founder reads the same
sentence", so the tests that matter most are the ones about SPREAD -- that two
founders at the same stage on the same day do not land on the same pair. A
selector that is merely deterministic passes a naive test and reintroduces the
bug.
"""

from __future__ import annotations

from datetime import date
from uuid import uuid4

import pytest

from app.quotes.catalogue import BY_ID, QUOTES, STAGES, THEMES
from app.quotes.service import (
    SURFACES,
    FounderContext,
    _parse,
    _themes_from,
    fallback_pick,
    model_pick,
    shortlist,
)

TODAY = date(2026, 9, 17)


# --- the catalogue -----------------------------------------------------------

def test_no_line_is_attributed():
    """The product renders no author, so a line carrying one in its text -- an
    em-dash credit smuggled into the sentence -- would render as part of it."""
    for q in QUOTES:
        assert "—" not in q.text, f"{q.id} looks like it carries an attribution"


def test_every_stage_has_a_real_choice():
    for stage in STAGES:
        available = [q for q in QUOTES if not q.stages or stage in q.stages]
        assert len(available) >= 12, f"{stage} has only {len(available)}"


def test_ids_are_unique():
    assert len(BY_ID) == len(QUOTES)


# --- reading the founder's challenges ----------------------------------------

def test_themes_are_read_from_a_list():
    assert "money" in _themes_from(["runway is short", "pricing"])


def test_themes_are_read_from_a_dict_of_flags():
    """`current_challenges` is a schemaless jsonb and has held both shapes."""
    assert "team" in _themes_from({"hiring": True, "something_else": False})


def test_themes_survive_a_bare_string_and_none():
    assert "customers" in _themes_from("finding customers")
    assert _themes_from(None) == ()


def test_themes_come_back_in_catalogue_order():
    """Set iteration order would make the prompt and the shortlist differ run
    to run for no reason."""
    got = _themes_from(["hiring", "runway", "customers"])
    assert list(got) == [t for t in THEMES if t in got]


# --- the shortlist -----------------------------------------------------------

def test_a_stage_filters_out_other_stages_lines():
    ctx = FounderContext(founder_id=1, stage="ideation")
    for q in shortlist(ctx):
        assert not q.stages or "ideation" in q.stages


def test_no_stage_means_everything_is_eligible():
    """A founder who never finished onboarding still gets a full card."""
    ctx = FounderContext(founder_id=1)
    assert len(shortlist(ctx)) >= 12


def test_matching_themes_rank_first():
    ctx = FounderContext(founder_id=1, themes=("money",))
    top = shortlist(ctx)[:5]
    assert any("money" in q.themes for q in top)


def test_the_shortlist_is_not_only_the_matching_theme():
    """A slice of nothing but money lines would hand this founder the same two
    every fortnight."""
    ctx = FounderContext(founder_id=1, themes=("money",))
    picked = shortlist(ctx)
    assert any("money" not in q.themes for q in picked)


def test_recently_seen_lines_are_excluded():
    ctx = FounderContext(founder_id=1, stage="growth")
    first = shortlist(ctx)
    banned = frozenset(q.id for q in first[:3])
    again = shortlist(ctx, exclude=banned)
    assert banned.isdisjoint({q.id for q in again})


def test_excluding_everything_still_returns_a_card():
    """A founder who has read the whole catalogue gets repeats, not a blank."""
    ctx = FounderContext(founder_id=1)
    assert shortlist(ctx, exclude=frozenset(q.id for q in QUOTES))


# --- the deterministic fallback ----------------------------------------------

def test_fallback_gives_two_different_lines():
    ctx = FounderContext(founder_id=7)
    picks = fallback_pick(ctx, list(QUOTES), TODAY)
    assert set(picks) == set(SURFACES)
    assert picks["compass"] != picks["plan"]


def test_fallback_is_stable_for_the_day():
    """A refresh must not reshuffle the card."""
    ctx = FounderContext(founder_id=7)
    assert fallback_pick(ctx, list(QUOTES), TODAY) == fallback_pick(ctx, list(QUOTES), TODAY)


def test_fallback_moves_on_the_next_day():
    ctx = FounderContext(founder_id=7)
    assert fallback_pick(ctx, list(QUOTES), TODAY) != fallback_pick(ctx, list(QUOTES), date(2026, 9, 18))


def test_neighbouring_founders_do_not_read_the_same_pair():
    """THE bug this feature exists to fix, in its subtlest form: founder ids are
    sequential, so `founder_id % len` puts everyone who signed up the same
    afternoon on adjacent lines every single day."""
    seen = [tuple(fallback_pick(FounderContext(founder_id=i), list(QUOTES), TODAY).values())
            for i in range(1, 41)]
    assert len(set(seen)) >= 25, f"only {len(set(seen))} distinct pairs across 40 founders"


def test_fallback_survives_a_two_line_shortlist():
    ctx = FounderContext(founder_id=3)
    picks = fallback_pick(ctx, list(QUOTES)[:2], TODAY)
    assert picks["compass"] != picks["plan"]


def test_fallback_survives_an_empty_shortlist():
    picks = fallback_pick(FounderContext(founder_id=3), [], TODAY)
    assert picks["compass"] != picks["plan"]


# --- parsing what the model says ---------------------------------------------

ALLOWED = {"a", "b", "c"}


def test_a_clean_reply_is_accepted():
    assert _parse('{"compass": "a", "plan": "b"}', ALLOWED) == {"compass": "a", "plan": "b"}


def test_json_wrapped_in_prose_is_still_read():
    assert _parse('Sure!\n```json\n{"compass":"a","plan":"c"}\n```', ALLOWED)


def test_an_id_outside_the_shortlist_is_refused():
    """The shape a made-up line arrives in."""
    assert _parse('{"compass": "a", "plan": "invented"}', ALLOWED) is None


def test_the_same_line_on_both_pages_is_refused():
    assert _parse('{"compass": "a", "plan": "a"}', ALLOWED) is None


def test_a_missing_surface_is_refused():
    assert _parse('{"compass": "a"}', ALLOWED) is None


@pytest.mark.parametrize("reply", ["", "no json", "{bad}", "[1,2]", '"text"', '{"compass": 3, "plan": "b"}'])
def test_unusable_replies_are_refused(reply):
    assert _parse(reply, ALLOWED) is None


# --- the call ----------------------------------------------------------------

class _Boom:
    async def generate(self, request):
        raise RuntimeError("provider is down")


class _Reply:
    def __init__(self, text):
        self._text = text

    async def generate(self, request):
        class R:
            text = self._text
        return R()


def test_a_provider_failure_returns_none_rather_than_raising():
    """The nightly job falls back; the founder never learns which happened."""
    ctx = FounderContext(founder_id=1)
    assert model_pick(_Boom(), ctx, list(QUOTES)) is None


def test_a_good_reply_comes_back_parsed():
    ctx = FounderContext(founder_id=1)
    candidates = list(QUOTES)[:5]
    a, b = candidates[0].id, candidates[1].id
    provider = _Reply('{"compass": "%s", "plan": "%s"}' % (a, b))
    assert model_pick(provider, ctx, candidates) == {"compass": a, "plan": b}


def test_too_few_candidates_makes_no_call_at_all():
    assert model_pick(_Boom(), FounderContext(founder_id=1), list(QUOTES)[:1]) is None


# --- what the prompt is allowed to know --------------------------------------

def test_the_description_carries_situation_not_identity():
    ctx = FounderContext(founder_id=42, stage="growth", industry="healthtech",
                         themes=("money", "team"), flagged=True)
    described = ctx.describe()
    assert "growth" in described and "healthtech" in described and "money" in described
    # The founder's id is the key we hash on, never something the model sees.
    assert "42" not in described


def test_an_empty_profile_still_describes_something():
    assert FounderContext(founder_id=1).describe()


# --- the nightly sweep -------------------------------------------------------
#
# `assign_daily_quotes` had no test at all, which is how its model call came to
# be logged against nobody: the sweep builds ONE provider for every founder (a
# routing query and an HTTP client per founder is four dozen of each for a
# sentence), so there was no founder on it to log.

class _Inner:
    """Stands in for the vendor adapter. These tests are about which founder
    the call is attributed to, not about the call."""

    name = "fake"

    async def generate(self, request):  # pragma: no cover - never reached here
        raise AssertionError("model_pick is patched in these tests")


def _logging_provider():
    from app.services.llm.telemetry import LoggingLLMProvider

    return LoggingLLMProvider(
        _Inner(), task="daily_quote_selection", provider="openai",
        model_id="gpt-4o-mini",
    )


@pytest.fixture
def sweep_db():
    """A real session plus two founders to sweep, removed afterwards."""
    from sqlalchemy import text as sql

    from app.db.session import SessionLocal

    session = SessionLocal()
    made: list[int] = []

    def founder() -> tuple[int, str]:
        uid = str(uuid4())
        session.execute(sql("insert into auth.users (id, email) values (:u, :e)"),
                        {"u": uid, "e": f"{uid[:8]}@quotes.test"})
        fid = session.execute(
            sql("insert into founders (user_id, full_name, email, plan_type) "
                "values (cast(:u as uuid), 'Quote Sweep', :e, 'free') "
                "returning founder_id"),
            {"u": uid, "e": f"{uid[:8]}@quotes.test"},
        ).scalar_one()
        session.commit()
        made.append(fid)
        return fid, uid

    yield session, founder

    for fid in made:
        session.execute(sql("delete from founder_daily_quotes where founder_id = :f"),
                        {"f": fid})
        session.execute(sql("delete from founders where founder_id = :f"), {"f": fid})
    session.commit()
    session.close()


def test_the_sweep_names_the_founder_on_each_model_call(sweep_db, monkeypatch):
    """THE POINT. One provider, but every call carries the founder it was made
    for -- id AND uuid, because the RLS policy on llm_call_log resolves the
    founder from the uuid and refuses a row that carries only the id."""
    from app.quotes import jobs

    session, make_founder = sweep_db
    a_fid, a_uuid = make_founder()
    b_fid, b_uuid = make_founder()

    handed: list = []
    monkeypatch.setattr(jobs.settings, "DAILY_QUOTES_LLM", True)
    monkeypatch.setattr(jobs, "provider_for_task", lambda *a, **k: _logging_provider())
    # Returning None sends each founder down the deterministic fallback, so the
    # sweep completes without a model call actually being made.
    monkeypatch.setattr(jobs, "model_pick",
                        lambda provider, *a, **k: handed.append(provider) or None)

    jobs.assign_daily_quotes(session)

    named = {(p._founder_id, p._founder_uuid) for p in handed}
    assert (a_fid, str(a_uuid)) in named
    assert (b_fid, str(b_uuid)) in named


def test_the_sweep_shares_one_provider_across_founders(sweep_db, monkeypatch):
    """The reason the founder is attached per call rather than per provider: a
    provider built per founder costs a routing query and an HTTP client each
    time, which is what the single build exists to avoid."""
    from app.quotes import jobs

    session, make_founder = sweep_db
    make_founder()
    make_founder()

    builds = []
    handed = []

    def _build(*a, **k):
        builds.append(1)
        return _logging_provider()

    monkeypatch.setattr(jobs.settings, "DAILY_QUOTES_LLM", True)
    monkeypatch.setattr(jobs, "provider_for_task", _build)
    monkeypatch.setattr(jobs, "model_pick",
                        lambda provider, *a, **k: handed.append(provider) or None)

    jobs.assign_daily_quotes(session)

    assert len(builds) == 1
    assert len(handed) >= 2
    # Each founder got their own wrapper, all sharing the one vendor client.
    assert len({id(p) for p in handed}) == len(handed)
    assert len({id(p._inner) for p in handed}) == 1
