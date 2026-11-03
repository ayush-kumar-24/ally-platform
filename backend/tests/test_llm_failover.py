"""A second vendor behind the reasoning tier.

WHAT THIS IS FOR. On 2026-10-22 one revoked Anthropic key took down every
reasoning call in the product for a day -- answer interpretation, distress
detection, archetype assignment, stage inference, Founder DNA reads, action
plans -- while ordinary chat carried on, because chat's default tier is a
failover chain and the reasoning tier names ONE provider per task with nothing
behind it.

These tests pin the three things that make a safety net worth having, and each
of them is a way the net could be worse than nothing:

  1. it catches the fall (a dead primary still gets an answer);
  2. it cannot CAUSE a fall (a misconfigured backup must never break a call
     that would otherwise have worked);
  3. it does not hide the fall (both attempts are logged, so a broken primary
     cannot read as a quiet success -- which is the exact failure mode the AI
     spend page's failure breakdown was built to end).
"""

from __future__ import annotations

import asyncio

import pytest

from app.services.llm.base import (
    LLMConfigurationError,
    LLMMessage,
    LLMProvider,
    LLMProviderError,
    LLMRequest,
    LLMResponse,
    LLMRole,
)
from app.services.llm.failover import FailoverLLMProvider

REQUEST = LLMRequest(messages=(LLMMessage(role=LLMRole.USER, content="hello"),))


class _Stub(LLMProvider):
    """A provider that answers, or raises whatever it was handed."""

    def __init__(self, name: str, *, raises: Exception | None = None) -> None:
        self.name = name
        self._raises = raises
        self.calls = 0
        self.founder: tuple | None = None

    async def generate(self, request: LLMRequest) -> LLMResponse:
        self.calls += 1
        if self._raises is not None:
            raise self._raises
        return LLMResponse(text=f"from {self.name}", model="m", provider=self.name)

    def with_founder(self, founder_id, founder_uuid):
        self.founder = (founder_id, founder_uuid)
        return self


def run(provider, request=REQUEST):
    return asyncio.run(provider.generate(request))


# --- 1. it catches the fall --------------------------------------------------

def test_a_dead_primary_still_gets_the_founder_an_answer():
    """THE OCTOBER OUTAGE. The primary is gone; the founder gets an answer
    anyway. A slightly weaker answer beats the nothing they got for a day."""
    primary = _Stub("anthropic", raises=LLMProviderError("anthropic: HTTP 401"))
    backup = _Stub("openai")

    assert run(FailoverLLMProvider(primary, backup)).text == "from openai"
    assert backup.calls == 1


def test_a_working_primary_is_the_only_one_called():
    """No shadow traffic. The backup exists for failures, and a backup that
    were called on every turn would double the bill for nothing."""
    primary, backup = _Stub("anthropic"), _Stub("openai")

    assert run(FailoverLLMProvider(primary, backup)).text == "from anthropic"
    assert backup.calls == 0


def test_a_primary_that_cannot_even_be_built_falls_over_too():
    """A missing key raises at construction, not at the HTTP call. That is the
    revoked-key shape, so it has to be caught here as well."""
    primary = _Stub("anthropic", raises=LLMConfigurationError("no key"))

    assert run(FailoverLLMProvider(primary, _Stub("openai"))).text == "from openai"


def test_it_tries_the_backup_once_and_not_in_a_loop():
    """Each leg already retries a busy vendor four times on its own
    (providers/_base.py). By the time an exception arrives here the vendor has
    had every chance it is getting."""
    backup = _Stub("openai", raises=LLMProviderError("openai: HTTP 500"))

    with pytest.raises(LLMProviderError):
        run(FailoverLLMProvider(_Stub("anthropic", raises=LLMProviderError("down")), backup))

    assert backup.calls == 1


# --- 2. it cannot cause a fall ----------------------------------------------

def test_a_bug_in_our_own_code_is_not_retried_on_a_second_vendor():
    """THE OVEREAGER CASE. A TypeError is a bug, not an outage. Retrying it
    elsewhere bills twice for the same crash and buries the stack trace."""
    primary = _Stub("anthropic", raises=TypeError("our bug"))
    backup = _Stub("openai")

    with pytest.raises(TypeError):
        run(FailoverLLMProvider(primary, backup))

    assert backup.calls == 0


def test_when_both_fail_the_error_names_the_primary_too():
    """A caller told only about the backup would go and look at the wrong
    vendor, and the primary's failure -- the one to act on -- is the part that
    went missing."""
    primary = _Stub("anthropic", raises=LLMProviderError("HTTP 401 invalid key"))
    backup = _Stub("openai", raises=LLMProviderError("HTTP 429 slow down"))

    with pytest.raises(LLMProviderError) as caught:
        run(FailoverLLMProvider(primary, backup))

    message = str(caught.value)
    assert "anthropic" in message and "401" in message
    assert "openai" in message and "429" in message


# --- 3. it does not hide the fall -------------------------------------------

def test_the_founder_is_named_on_both_legs():
    """Not cosmetic. The telemetry row for a failover call is written on a
    fresh session, and llm_call_log's RLS policy REFUSES an insert that cannot
    name a founder -- so without this the failover calls would be the only
    ones missing from the spend page. Exactly the calls worth seeing."""
    primary, backup = _Stub("anthropic"), _Stub("openai")

    FailoverLLMProvider(primary, backup).with_founder(7, "uuid-7")

    assert primary.founder == (7, "uuid-7")
    assert backup.founder == (7, "uuid-7")


def test_with_founder_returns_a_failover_provider_not_a_bare_one():
    """The quote sweep calls with_founder() and then generate(). If this
    returned the primary alone, naming a founder would silently switch the
    failover off for every per-founder job in the product."""
    named = FailoverLLMProvider(_Stub("anthropic"), _Stub("openai")).with_founder(1, "u")
    assert isinstance(named, FailoverLLMProvider)


def test_with_founder_tolerates_a_provider_that_has_no_such_method():
    """Only LoggingLLMProvider carries founder identity; a bare adapter has no
    with_founder and needs none."""
    class _Bare(LLMProvider):
        name = "bare"

        async def generate(self, request):  # pragma: no cover - never called
            return LLMResponse(text="x", model="m", provider="bare")

    named = FailoverLLMProvider(_Bare(), _Stub("openai")).with_founder(1, "u")
    assert isinstance(named, FailoverLLMProvider)


def test_the_name_is_the_primary_not_a_composite():
    """Callers log and route on this. "anthropic+openai" is not a provider
    anyone has an account with, and which vendor served a call is recorded per
    row by the telemetry inside instead."""
    assert FailoverLLMProvider(_Stub("anthropic"), _Stub("openai")).name == "anthropic"


# --- when a backup is built at all ------------------------------------------
#
# Every None below is a case where failing over would be pointless or
# surprising. Getting these wrong is how a safety net becomes a liability:
# the shipped default must be byte-for-byte the old behaviour, and a
# misconfigured backup must never break a call that would have worked.

from app.services.llm.router import TaskModel  # noqa: E402
from app.services.llm.tasks import _build_backup  # noqa: E402

TM = TaskModel(task="diagnosis_reasoning", provider="anthropic",
               model_id="claude-sonnet-5")


@pytest.fixture
def fallback(monkeypatch):
    """Set LLM_FALLBACK_PROVIDER/MODEL for one test."""
    from app.core.config import settings

    def _set(provider: str, model: str):
        monkeypatch.setattr(settings, "LLM_FALLBACK_PROVIDER", provider, raising=False)
        monkeypatch.setattr(settings, "LLM_FALLBACK_MODEL", model, raising=False)
    return _set


def test_nothing_configured_means_no_backup(fallback):
    """THE SHIPPED DEFAULT. Turning this on changes which vendor serves real
    founder traffic and what it costs, so it is a decision to make on purpose
    rather than inherit."""
    fallback("", "")
    assert _build_backup(TM) is None


def test_half_a_configuration_is_not_a_configuration(fallback):
    """A provider with no model would fall back to that adapter's own default
    model -- not a model anyone chose for this task, and silently a different
    one per vendor."""
    fallback("openai", "")
    assert _build_backup(TM) is None

    fallback("", "gpt-4o-mini")
    assert _build_backup(TM) is None


def test_the_same_provider_is_not_a_backup(fallback):
    """Retrying a revoked key against the same key is not failover. It is two
    failures, two telemetry rows and twice the latency.

    The provider is REGISTERED here, and the task routed to that same name, so
    None can only mean the same-provider guard. Written first against
    "anthropic" with no key in the environment, where it passed whether the
    guard existed or not -- the build simply failed for an unrelated reason --
    and deleting the guard broke no test at all.
    """
    from app.services.llm.registry import _FACTORIES, register_provider

    register_provider("stub-vendor", lambda: _Stub("stub-vendor"))
    try:
        same = TaskModel(task="diagnosis_reasoning", provider="stub-vendor",
                         model_id="stub-model-1")
        # Buildable, and a different model -- so the only thing left that can
        # refuse it is the provider name matching the one the task already uses.
        fallback("stub-vendor", "stub-model-2")
        assert _build_backup(same) is None

        # The control: same registry, same settings, a DIFFERENT primary
        # provider. This one must build, or the assertion above proves nothing.
        other = TaskModel(task="diagnosis_reasoning", provider="some-other-vendor",
                          model_id="m")
        assert _build_backup(other) is not None
    finally:
        _FACTORIES.pop("stub-vendor", None)


def test_a_backup_that_cannot_be_built_is_skipped_not_raised(fallback):
    """THE IMPORTANT ONE. A typo in the provider name, or a vendor with no key,
    must not take down the primary call as well -- that would make configuring
    a safety net strictly worse than having none."""
    fallback("provider-that-does-not-exist", "some-model")
    assert _build_backup(TM) is None


def test_a_vendor_with_no_key_configured_is_skipped_not_raised(fallback):
    """The same guard, by the route it will actually be hit. Naming a real
    adapter whose key is absent from this environment is indistinguishable, to
    `_build_backup`, from naming one that does not exist -- and must behave the
    same way: no backup, no exception, primary call unaffected."""
    fallback("openai", "gpt-4o-mini")
    assert _build_backup(TM) is None


def test_a_real_second_vendor_is_built(fallback):
    """And when it IS configured and buildable, it exists -- with the model it
    was told to use, not the adapter's default.

    Registered here rather than leaning on a vendor key: whether this
    environment holds an OPENAI_API_KEY has nothing to do with the behaviour
    under test, and a test that passes only where a key happens to be set is a
    test that reports on the environment instead of the code.
    """
    from app.services.llm.registry import _FACTORIES, register_provider

    register_provider("stub-vendor", lambda: _Stub("stub-vendor"))
    try:
        fallback("stub-vendor", "stub-model-1")
        built = _build_backup(TM)

        assert built is not None
        provider, name, model = built
        assert (name, model) == ("stub-vendor", "stub-model-1")
        assert provider is not None
    finally:
        # The registry is module-level state shared by the whole session.
        _FACTORIES.pop("stub-vendor", None)
