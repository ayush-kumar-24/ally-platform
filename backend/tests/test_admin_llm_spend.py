"""The AI spend page: what the model costs us, per job.

Everything the cost work measures -- the prompt-caching saving, retries we paid
for, replies we could not use -- landed in one table and was visible nowhere.
Reading it meant database access and running a SQL script by hand, which put
one person between the team and their own numbers.

Two properties matter more than the arithmetic:

  * the dollars are OUR ESTIMATE and the page must never imply otherwise;
  * a blank is not a zero. Calls made before the counters shipped carry no
    attempt count, and reporting those as clean would claim a healthy system
    nobody measured.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.admin.llm_spend import LLMSpendService
from app.models.llm import LLMCallLog


MODEL = "claude-sonnet-5"      # $2 / $10 per million, per telemetry._PRICING

#: A model that is NOT in telemetry._PRICING and never will be, because it does
#: not exist. The tests about unpriced models were written against gpt-4o-mini,
#: then moved to gpt-5.4-nano when that rate was read, then had to move again
#: when THAT rate was read -- each time proving nothing about pricing and
#: breaking a test about something else. A name no vendor will ever publish
#: keeps those tests about what they are about.
UNPRICED_MODEL = "test-unpriced-model-v0"


@pytest.fixture
def db():
    from app.db.session import SessionLocal
    session = SessionLocal()
    session.query(LLMCallLog).delete()
    session.commit()
    yield session
    session.query(LLMCallLog).delete()
    session.commit()
    session.close()


def _call(db, **kw):
    row = LLMCallLog(
        task=kw.pop("task", "report_narrative"),
        provider=kw.pop("provider", "anthropic"),
        model_id=kw.pop("model_id", MODEL),
        status=kw.pop("status", "ok"),
        created_at=kw.pop("created_at", datetime.now(timezone.utc)),
        **kw,
    )
    db.add(row)
    db.commit()
    return row


# --- the basics --------------------------------------------------------------

def test_spend_is_grouped_by_job_biggest_first(db):
    _call(db, task="next_question_selection", input_tokens=1_000_000,
          output_tokens=0, estimated_cost_usd=Decimal("3"))
    _call(db, task="report_narrative", input_tokens=100_000,
          output_tokens=0, estimated_cost_usd=Decimal("0.3"))
    report = LLMSpendService(db).report(days=30)
    assert [t.task for t in report.by_task][0] == "next_question_selection"
    assert report.calls_month == 2


def test_the_cost_is_computed_from_the_same_price_list_as_telemetry(db):
    """One million input tokens of Sonnet 5 at $2/M. If this drifts from
    telemetry._PRICING the page and the per-call log disagree about the same
    calls."""
    _call(db, input_tokens=1_000_000, output_tokens=0)
    report = LLMSpendService(db).report(days=30)
    assert report.by_task[0].estimated_usd == pytest.approx(2.0, abs=0.001)


# --- the cache saving, which is the whole point of the caching work ----------

def test_the_cache_saving_is_what_the_cached_text_would_have_cost(db):
    """A million tokens served from cache cost a tenth of the input rate, so
    nine tenths of $2 was saved."""
    _call(db, input_tokens=0, output_tokens=0, cache_read_tokens=1_000_000)
    report = LLMSpendService(db).report(days=30)
    assert report.cache_saved_month_usd == pytest.approx(1.80, abs=0.01)


def test_the_cached_share_counts_all_prompt_text_not_just_the_uncached_part(db):
    """input_tokens is the UNCACHED REMAINDER. Dividing by it alone would
    report a share above 100%."""
    _call(db, input_tokens=250_000, output_tokens=0, cache_read_tokens=750_000)
    report = LLMSpendService(db).report(days=30)
    assert report.cached_share_pct == pytest.approx(75.0, abs=0.1)


def test_no_caching_reports_a_saving_of_zero_not_a_blank(db):
    _call(db, input_tokens=1000, output_tokens=10)
    report = LLMSpendService(db).report(days=30)
    assert report.cache_saved_month_usd == 0.0


# --- money that bought nothing ------------------------------------------------

def test_retries_we_paid_for_are_reported(db):
    _call(db, task="next_question_selection", input_tokens=1000, output_tokens=10,
          wasted_attempts=2, attempts=3, estimated_cost_usd=Decimal("0.01"))
    report = LLMSpendService(db).report(days=30)
    retry = [w for w in report.waste if w.kind == "retry"]
    assert retry and retry[0].calls == 2


def test_replies_we_could_not_use_are_reported_with_their_reason(db):
    _call(db, task="founder_dna_dimension_resolution", input_tokens=1000,
          output_tokens=10, attempts=1, unusable_reason="not_json",
          estimated_cost_usd=Decimal("0.02"))
    report = LLMSpendService(db).report(days=30)
    kinds = {w.kind: w for w in report.waste}
    assert "not_json" in kinds
    assert kinds["not_json"].estimated_usd == pytest.approx(0.02, abs=0.001)


def test_a_clean_call_is_not_reported_as_waste(db):
    _call(db, input_tokens=1000, output_tokens=10, attempts=1, wasted_attempts=0)
    assert LLMSpendService(db).report(days=30).waste == []


# --- a blank is not a zero ----------------------------------------------------

def test_calls_from_before_the_counters_are_reported_as_unmeasured(db):
    """THE POINT. Reporting these as clean would claim a healthy system that
    nobody was measuring."""
    _call(db, input_tokens=1000, output_tokens=10, attempts=None)
    _call(db, input_tokens=1000, output_tokens=10, attempts=1)
    report = LLMSpendService(db).report(days=30)
    assert report.unmeasured_calls == 1


# --- honesty about what we cannot price ---------------------------------------

def test_a_model_with_no_price_is_named_rather_than_counted_as_free(db):
    _call(db, model_id="some-new-model", input_tokens=1_000_000, output_tokens=0)
    report = LLMSpendService(db).report(days=30)
    assert report.by_task[0].estimated_usd == 0.0
    assert any("some-new-model" in note for note in report.notes)


# --- the window ---------------------------------------------------------------

def test_calls_outside_the_window_are_excluded(db):
    _call(db, input_tokens=1000, output_tokens=10,
          created_at=datetime.now(timezone.utc) - timedelta(days=40))
    assert LLMSpendService(db).report(days=7).calls_month == 0


def test_a_failed_call_does_not_inflate_the_per_job_token_counts(db):
    """status='error' rows carry no tokens. Counting them would show a job
    making calls that produced nothing, which is what the waste table is for."""
    _call(db, status="error", input_tokens=None, output_tokens=None)
    report = LLMSpendService(db).report(days=30)
    assert report.by_task == []
    # `calls_today` used to include this row while `calls_month` did not, which
    # is how a real month came to print "135 of these calls were made before we
    # started counting" under "Calls, last 30 days: 122". Both now mean
    # successful calls, and the failure is reported on its own below.
    assert report.calls_today == 0
    assert report.failed_calls == 1


# --- failures are money, and are counted where they can be seen ---------------

def test_a_failed_call_is_reported_on_its_own_with_what_it_cost(db):
    _call(db, status="error", input_tokens=None, output_tokens=None,
          estimated_cost_usd=Decimal("0.004"))
    _call(db, input_tokens=1000, output_tokens=10, estimated_cost_usd=Decimal("0.01"))

    report = LLMSpendService(db).report(days=30)

    assert report.failed_calls == 1
    assert report.failed_usd == pytest.approx(0.004)
    # A failed call still costs whatever the provider generated before it broke.
    # Folding that into spend would leave a total the per-job table cannot be
    # reconciled against, so it stays out of the headline and gets said out loud.
    assert any("failed" in note for note in report.notes)


def test_the_unmeasured_count_can_never_exceed_the_calls_it_is_a_share_of(db):
    """The 135-of-122 bug, as a property rather than an anecdote."""
    for _ in range(3):
        _call(db, input_tokens=1000, output_tokens=10, attempts=None)
    for _ in range(2):
        _call(db, status="error", input_tokens=None, output_tokens=None, attempts=None)

    report = LLMSpendService(db).report(days=30)

    assert report.unmeasured_calls <= report.calls_month
    assert report.unmeasured_calls == 3      # the failures are not in this share
    assert report.failed_calls == 2


def test_a_status_we_have_never_seen_counts_as_failed_not_successful(db):
    """An unknown status is not a success. Defaulting it into the successful
    column is how a new failure mode stays invisible."""
    _call(db, status="throttled", input_tokens=None, output_tokens=None)

    report = LLMSpendService(db).report(days=30)

    assert report.failed_calls == 1
    assert report.calls_month == 0


def test_a_model_with_no_published_price_reads_as_unknown_not_free(db):
    """The money is reported as UNKNOWN -- which is what we have -- never as
    zero, which would be a claim."""
    _call(db, task="daily_quote_selection", model_id=UNPRICED_MODEL,
          input_tokens=1_000_000, output_tokens=500)

    report = LLMSpendService(db).report(days=30)
    row = report.by_task[0]

    assert row.priced is False
    # The calls and the tokens are still real and still reported. Only the
    # dollars are withheld, because only the dollars are unknown.
    assert row.calls == 1
    assert row.input_tokens == 1_000_000
    assert row.output_tokens == 500
    assert any(UNPRICED_MODEL in note for note in report.notes)


def test_a_model_with_a_published_price_is_not_flagged_unpriced(db):
    _call(db, input_tokens=1_000_000, output_tokens=0)

    row = LLMSpendService(db).report(days=30).by_task[0]

    assert row.priced is True
    assert row.estimated_usd == pytest.approx(2.0)   # sonnet-5: $2/1M in


# --- one tab, one provider ----------------------------------------------------
#
# Asked for repeatedly: click Anthropic and see Anthropic, click OpenAI and see
# OpenAI, click All and see everything. The failure worth guarding is not a
# missing tab but a LEAKY one -- a headline that still counts every provider
# while the table under it counts one. That reads as correct and is not.

def _two_providers(db):
    _call(db, provider="anthropic", task="report_narrative",
          model_id=MODEL, input_tokens=1_000_000, output_tokens=0,
          estimated_cost_usd=Decimal("3"))
    _call(db, provider="openai", task="support_answer",
          model_id="gpt-4o-mini", input_tokens=500_000, output_tokens=0,
          estimated_cost_usd=Decimal("0.075"))


def test_a_provider_tab_scopes_every_figure_not_just_the_table(db):
    _two_providers(db)

    report = LLMSpendService(db).report(days=30, provider="anthropic")

    assert [t.provider for t in report.by_task] == ["anthropic"]
    # The headline counts too. A tab whose total silently included OpenAI would
    # be worse than having no tabs at all.
    assert report.calls_month == 1
    assert report.calls_today == 1
    assert report.spend_today_usd == pytest.approx(3.0)
    assert report.provider == "anthropic"


def test_the_all_tab_covers_every_provider(db):
    _two_providers(db)

    report = LLMSpendService(db).report(days=30)

    assert report.provider is None
    assert report.calls_month == 2
    assert sorted(t.provider for t in report.by_task) == ["anthropic", "openai"]


def test_the_tab_strip_lists_every_provider_whichever_tab_is_open(db):
    _two_providers(db)

    report = LLMSpendService(db).report(days=30, provider="anthropic")

    # Otherwise picking a tab would remove the others and there is no way back.
    assert sorted(p.provider for p in report.providers) == ["anthropic", "openai"]


def test_a_provider_with_no_calls_gets_no_tab(db):
    _call(db, provider="anthropic", input_tokens=1000, output_tokens=10)

    report = LLMSpendService(db).report(days=30)

    # A permanently empty tab teaches a reader that empty might just mean
    # broken, which is the one doubt this page cannot afford.
    assert [p.provider for p in report.providers] == ["anthropic"]


def test_a_tab_with_an_unpriced_model_does_not_present_a_partial_total(db):
    _call(db, provider="openai", model_id=UNPRICED_MODEL,
          input_tokens=500_000, output_tokens=0)

    report = LLMSpendService(db).report(days=30)
    openai_tab = next(p for p in report.providers if p.provider == "openai")

    # The tab's sum is short by this model's cost, so it says so rather than
    # showing an incomplete figure as though it were the total.
    assert openai_tab.fully_priced is False
    assert openai_tab.calls == 1


def test_failures_are_scoped_to_the_tab_as_well(db):
    _call(db, provider="openai", status="error",
          input_tokens=None, output_tokens=None)
    _call(db, provider="anthropic", input_tokens=1000, output_tokens=10)

    anthropic = LLMSpendService(db).report(days=30, provider="anthropic")
    openai = LLMSpendService(db).report(days=30, provider="openai")

    assert anthropic.failed_calls == 0
    assert openai.failed_calls == 1


# --- the price list is the weak link, so it is dated -------------------------

def test_sonnet_5_is_priced_at_the_rate_anthropic_publishes(db):
    """Recorded as $3/$15 on the assumption that the $2/$10 launch pricing was
    introductory and would lapse on 2026-08-31. Anthropic cancelled that
    increase: their pricing page states $2/$10 "is now the standard price".
    Sonnet 5 serves nearly every call Ally makes, so the panel had been
    overstating spend by roughly half."""
    _call(db, input_tokens=1_000_000, output_tokens=1_000_000)

    row = LLMSpendService(db).report(days=30).by_task[0]

    assert row.estimated_usd == pytest.approx(12.0)   # $2 in + $10 out


def test_the_prices_carry_the_date_they_were_last_checked():
    """A hand-kept price list is the one part of this page's arithmetic that can
    be wrong while every number still looks right. The date is what lets a
    reader judge that, so it must exist and must be a real date."""
    from datetime import date

    from app.services.llm.telemetry import PRICES_CHECKED_ON

    assert date.fromisoformat(PRICES_CHECKED_ON) <= date.today()


# --- a chain provider is not a vendor -----------------------------------------
#
# `auto` is the failover provider: it tries several vendors in order, so a row
# logged against it says nothing about who served the call. Left alone it put a
# tab literally named "auto" next to "Anthropic" on the live page, with a
# gpt-4o-mini call under a provider nobody has an account with.

def test_a_call_served_through_the_failover_chain_is_credited_to_its_vendor(db):
    _call(db, provider="auto", model_id="gpt-4o-mini",
          input_tokens=1000, output_tokens=100)

    report = LLMSpendService(db).report(days=30)

    assert report.by_task[0].provider == "openai"
    assert [p.provider for p in report.providers] == ["openai"]


def test_a_claude_model_on_the_chain_is_credited_to_anthropic(db):
    _call(db, provider="auto", model_id=MODEL, input_tokens=1000, output_tokens=100)

    assert LLMSpendService(db).report(days=30).by_task[0].provider == "anthropic"


def test_the_openai_tab_finds_calls_stored_against_the_chain(db):
    """The filter has to resolve the same way the label does, or clicking the
    tab returns nothing because the stored provider is "auto"."""
    _call(db, provider="auto", model_id="gpt-4o-mini",
          input_tokens=1000, output_tokens=100)
    _call(db, provider="anthropic", model_id=MODEL,
          input_tokens=1000, output_tokens=100)

    openai = LLMSpendService(db).report(days=30, provider="openai")

    assert openai.calls_month == 1
    assert [t.model_id for t in openai.by_task] == ["gpt-4o-mini"]


def test_an_anthropic_tab_does_not_pick_up_an_openai_call_on_the_chain(db):
    _call(db, provider="auto", model_id="gpt-4o-mini",
          input_tokens=1000, output_tokens=100)

    assert LLMSpendService(db).report(days=30, provider="anthropic").calls_month == 0


def test_an_unresolvable_chain_row_keeps_its_own_name(db):
    """A vendor under its own odd name is a visible prompt to fix the routing.
    A silent catch-all bucket is how it stays wrong for months."""
    _call(db, provider="auto", model_id="some-unknown-model",
          input_tokens=1000, output_tokens=100)

    assert LLMSpendService(db).report(days=30).by_task[0].provider == "auto"


# --- the daily series the chart draws ------------------------------------------

def test_the_daily_series_includes_days_with_no_calls(db):
    """THE POINT. A chart drawn only from days that had spending joins 20
    October to 27 October with a straight diagonal, which reads as a week of
    steady cost. The flat run along the baseline is the honest shape."""
    now = datetime.now(timezone.utc)
    _call(db, input_tokens=1000, output_tokens=10, created_at=now)
    _call(db, input_tokens=1000, output_tokens=10,
          created_at=now - timedelta(days=4))

    report = LLMSpendService(db).report(days=5)

    assert len(report.daily) == 5
    # Oldest first, so the chart does not have to sort it.
    assert report.daily[0].spend_date < report.daily[-1].spend_date
    assert [p.calls for p in report.daily] == [1, 0, 0, 0, 1]


def test_the_daily_series_is_scoped_to_the_selected_tab(db):
    now = datetime.now(timezone.utc)
    _call(db, provider="anthropic", model_id=MODEL,
          input_tokens=1000, output_tokens=10, created_at=now)
    _call(db, provider="auto", model_id="gpt-4o-mini",
          input_tokens=1000, output_tokens=10, created_at=now)

    openai = LLMSpendService(db).report(days=3, provider="openai")

    assert sum(p.calls for p in openai.daily) == 1


def test_a_window_with_no_calls_still_returns_every_day(db):
    """So the chart can say "no spend recorded" over a real axis, rather than
    rendering nothing and leaving the reader to guess whether it is broken."""
    report = LLMSpendService(db).report(days=7)

    assert len(report.daily) == 7
    assert all(p.calls == 0 and p.estimated_usd == 0 for p in report.daily)


# --- cache rates differ by provider -------------------------------------------

def test_an_openai_cache_read_is_priced_at_its_own_rate(db):
    """OpenAI's table lists cached input at $0.075 against $0.15 input -- HALF
    the input rate, where Anthropic charges a tenth. One global 0.10 would have
    understated a cached OpenAI prompt fivefold. It bites nothing today, since
    OpenAI reports no cache tokens for our traffic, which is exactly why it
    would have gone unnoticed."""
    _call(db, provider="openai", model_id="gpt-4o-mini",
          input_tokens=0, output_tokens=0, cache_read_tokens=1_000_000)

    row = LLMSpendService(db).report(days=30).by_task[0]

    # 1M cached tokens at half of $0.15.
    assert row.estimated_usd == pytest.approx(0.075)
    # And the saving is the other half, not nine tenths.
    assert row.cache_saved_usd == pytest.approx(0.075)


def test_an_anthropic_cache_read_keeps_the_tenth_rate(db):
    _call(db, input_tokens=0, output_tokens=0, cache_read_tokens=1_000_000)

    row = LLMSpendService(db).report(days=30).by_task[0]

    assert row.estimated_usd == pytest.approx(0.2)      # 1M at a tenth of $2
    assert row.cache_saved_usd == pytest.approx(1.8)    # nine tenths saved


# --- voice, which is billed by the minute ------------------------------------
#
# Every other figure on this page comes out of tokens x a per-million rate. A
# transcription has no tokens, so that arithmetic prices it at $0.00 -- a real
# cost rendered as free, on the one page whose whole job is what we are paying.

def _voice(db, **kw):
    from app.services.voice.telemetry import VOICE_TASK

    return _call(db, task=VOICE_TASK, provider="openai", model_id="whisper-1",
                 input_tokens=None, output_tokens=None, **kw)


def test_a_voice_job_is_priced_by_the_minute(db):
    """Ten minutes of audio at the published $0.006/minute."""
    _voice(db, audio_seconds=Decimal("600"))

    report = LLMSpendService(db).report(days=30)
    row = [t for t in report.by_task if t.task == "voice_transcription"][0]

    assert row.estimated_usd == pytest.approx(0.06)
    assert row.input_tokens == 0 and row.output_tokens == 0


def test_a_priced_voice_job_is_not_reported_as_unpriced(db):
    """It has no token rate and never will. Marking it unpriced because of that
    would put "No price on file for whisper-1" on a page that just priced it,
    and would mark the provider's whole total incomplete."""
    _voice(db, audio_seconds=Decimal("600"))

    report = LLMSpendService(db).report(days=30)
    row = [t for t in report.by_task if t.task == "voice_transcription"][0]

    assert row.priced is True
    assert all("whisper-1" not in note for note in report.notes)
    assert all(tab.fully_priced for tab in report.providers)


def test_voice_minutes_land_in_the_providers_total(db):
    """The founder-facing question is "what does OpenAI cost us", and voice is
    part of that bill."""
    _voice(db, audio_seconds=Decimal("600"))

    report = LLMSpendService(db).report(days=30)
    openai = [t for t in report.providers if t.provider.lower() == "openai"][0]

    assert openai.estimated_usd == pytest.approx(0.06)


def test_a_voice_call_with_no_duration_adds_nothing_rather_than_guessing(db):
    _voice(db, audio_seconds=None)

    report = LLMSpendService(db).report(days=30)
    row = [t for t in report.by_task if t.task == "voice_transcription"][0]

    assert row.estimated_usd == pytest.approx(0.0)
    assert row.calls == 1


def test_the_daily_quote_model_is_priced(db):
    """It is the one call Ally makes for EVERY active founder every night, and
    it read as "no price on file" for as long as its rate had not been read.
    Pinned so a silent removal from the price list shows up here rather than as
    a quiet hole in the nightly spend."""
    from app.services.llm.telemetry import _PRICING

    assert "gpt-5.4-nano" in _PRICING
    # $0.20 / $1.25 per million, read off OpenAI's own table on 2026-10-29.
    assert _PRICING["gpt-5.4-nano"] == (Decimal("0.20"), Decimal("1.25"))


def test_a_cached_quote_token_costs_a_tenth_not_a_half(db):
    """OpenAI's cached-input rate is PER MODEL: $0.02 against $0.20 here (a
    tenth), $0.075 against $0.15 for gpt-4o-mini (a half). Applying one
    vendor-wide ratio would misprice one of them by five times."""
    from app.services.llm.telemetry import cache_read_multiplier

    assert cache_read_multiplier("gpt-5.4-nano") == Decimal("0.10")
    assert cache_read_multiplier("gpt-4o-mini") == Decimal("0.50")


# --- why calls failed --------------------------------------------------------
#
# `failed_calls` was a bare number: "72 failed" and nothing else. The error
# text had been stored on every failed row since telemetry shipped and nothing
# read it back, so the one question the number provokes -- which job, and why --
# was the one the page could not answer, and finding out meant someone writing
# SQL by hand against production.

def test_the_failure_breakdown_says_which_job_and_what_the_provider_said(db):
    _call(db, task="diagnosis_reasoning", status="error",
          error="anthropic: HTTP 401 invalid x-api-key", attempts=1)
    report = LLMSpendService(db).report(days=30)

    assert len(report.failures) == 1
    row = report.failures[0]
    assert row.task == "diagnosis_reasoning"
    assert row.model_id == MODEL
    assert "401" in row.error


def test_identical_failures_are_one_row_not_thirty(db):
    """Thirty identical 401s are ONE fault. A page that prints them thirty
    times buries the second fault underneath the first."""
    for _ in range(30):
        _call(db, task="diagnosis_reasoning", status="error",
              error="anthropic: HTTP 401 invalid x-api-key", attempts=1)
    report = LLMSpendService(db).report(days=30)

    assert len(report.failures) == 1
    assert report.failures[0].calls == 30


def test_different_faults_stay_apart(db):
    """The whole point of grouping on the message: a revoked key and a wrong
    model name need different people to fix them."""
    _call(db, task="diagnosis_reasoning", status="error",
          error="anthropic: HTTP 401 invalid x-api-key")
    _call(db, task="daily_quote_selection", status="error",
          error="openai: HTTP 404 model not found")
    report = LLMSpendService(db).report(days=30)

    assert {f.task for f in report.failures} == {
        "diagnosis_reasoning", "daily_quote_selection"}


def test_retried_failures_report_what_we_actually_paid_for(db):
    """THE MONEY. A busy provider is tried four times before we give up; a
    rejected key is not retried at all. Twenty failures can be twenty attempts
    or eighty, and `calls` alone cannot tell those apart."""
    _call(db, status="error", error="anthropic: failed after 4 attempts", attempts=4)
    _call(db, status="error", error="anthropic: failed after 4 attempts", attempts=4)
    report = LLMSpendService(db).report(days=30)

    assert report.failures[0].calls == 2
    assert report.failures[0].paid_attempts == 8


def test_the_breakdown_adds_up_to_the_total_above_it(db):
    """A breakdown that does not reconcile with its own headline is worse than
    no breakdown -- it makes a reader distrust both numbers."""
    _call(db, task="a", status="error", error="one")
    _call(db, task="b", status="error", error="two")
    _call(db, task="b", status="error", error="two")
    _call(db, task="c")  # a success, which must not appear below
    report = LLMSpendService(db).report(days=30)

    assert report.failed_calls == 3
    assert sum(f.calls for f in report.failures) == report.failed_calls
    assert "c" not in {f.task for f in report.failures}


def test_a_one_day_incident_is_distinguishable_from_a_job_broken_all_month(db):
    """The first thing worth reading. A burst on one day is probably over; the
    same count spread across the window is still broken right now, and the two
    need completely different responses."""
    now = datetime.now(timezone.utc)
    for _ in range(3):
        _call(db, task="incident", status="error", error="burst",
              created_at=now - timedelta(days=12))
    _call(db, task="ongoing", status="error", error="steady",
          created_at=now - timedelta(days=25))
    _call(db, task="ongoing", status="error", error="steady", created_at=now)

    rows = {f.task: f for f in LLMSpendService(db).report(days=30).failures}

    assert rows["incident"].first_seen == rows["incident"].last_seen
    assert rows["ongoing"].first_seen < rows["ongoing"].last_seen


def test_a_failure_with_no_message_is_still_reported(db):
    """One path logs a failure whose exception repr was empty. "No message
    recorded" is a finding of its own, not a reason to drop the row and leave
    the breakdown not adding up."""
    _call(db, task="mystery", status="error", error=None)
    report = LLMSpendService(db).report(days=30)

    assert [f.task for f in report.failures] == ["mystery"]
    assert report.failures[0].error == ""


def test_nothing_failed_means_nothing_to_explain(db):
    _call(db)
    report = LLMSpendService(db).report(days=30)
    assert report.failures == []
    assert report.failed_calls == 0


def test_the_breakdown_respects_the_provider_tab(db):
    """Same rule as every other figure on the page: selecting a provider must
    not show another provider's faults under its name."""
    _call(db, provider="anthropic", status="error", error="anthropic: HTTP 401")
    _call(db, provider="openai", model_id="gpt-4o-mini", status="error",
          error="openai: HTTP 404")
    report = LLMSpendService(db).report(days=30, provider="openai")

    assert [f.error for f in report.failures] == ["openai: HTTP 404"]
