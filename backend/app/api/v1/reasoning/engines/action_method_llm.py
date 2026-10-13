"""How to carry out a next step, for steps the intervention library cannot say.

WHY THIS EXISTS. Every next step a founder is given comes from an intervention,
and a curated intervention row carries `recommended_frameworks` -- named
methods with a one-line brief -- which the Recommendations page shows as "Ally
recommends". That is the good case. Three ways a step arrives without one:

  * The intervention exists but its `recommended_frameworks` is empty.
  * The step was written by the action-plan balancer to fill the other half of
    the 3+3 plan, so there is no intervention behind it at all
    (intervention_id None).
  * The step came from the LLM recommendation fallback, because no curated
    intervention covered the root cause (intervention_id 0).

417 interventions do not cover every business, and the library is the smaller
half of this product. Without this, those steps render as "Ally has no curated
method attached to this one" -- honest, and useless to the founder reading it.

WHAT IT MAY AND MAY NOT DO.

  * It fills gaps only. A step whose intervention carries curated frameworks
    never reaches this module; a reviewed method always beats a generated one,
    and the caller decides that before asking.
  * It does not invent the founder's business. It is given the step, whether it
    is a confirm or a solve, and the capability area -- nothing else, no answers,
    no root causes. The step is already specific; the method does not need to be.
  * Everything it produces is marked `source="ally"` and the page labels it, so
    a founder can tell a reviewed method from a generated suggestion. That
    marker is the point, exactly as `intervention_id=0` is in
    recommendation_llm.py.

ONE CALL FOR THE WHOLE PLAN, not one per step: six steps is six round trips and
six times the fixed prompt overhead for work the model does in one pass.
reports/action_plan.py then stores the result on the report, so the cost is once
per report and never once per page view.

FAILS TO NOTHING. Any provider error, timeout, malformed reply or unrecognised
key returns an empty dict and the page shows the honest empty line it showed
before. A missing method costs the founder a suggestion; a wrong one costs them
a week.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Mapping

from app.core.logger import logger
from app.services.llm.base import LLMError, LLMMessage, LLMRequest, LLMRole
from app.services.llm.text import run_sync

_SYSTEM = (
    "You advise startup founders. You are given numbered next steps from one "
    "founder's diagnosis. For EACH step, give exactly ONE way to carry out "
    "THAT step -- not the group, not the next one. "
    "Some steps list reviewed methods under `options:`. Use the option that "
    "best fits THAT step and copy its name exactly; only invent a name when no "
    "option fits. Two steps may not share a name unless nothing else fits. "
    "`name` is at most 5 words and is the name of the method, never a sentence "
    "and never a restatement of the step. "
    "`brief` is ONE sentence under 20 words saying what to actually DO for "
    "this particular step, in plain words a founder uses, with no jargon you "
    "do not explain. Make it specific to the step, not a general description "
    "of the method. "
    "Never invent any fact about this founder's business, customers, numbers or "
    "team -- you have not been told any. Never repeat the step back. Never "
    "write a step for a number that is not in the input. "
    'Reply with JSON only: {"<number>": {"name": "...", "brief": "..."}, ...}'
)

#: Per step. Matches the cap the curated frameworks are shown under, so a
#: generated card and a reviewed one are the same size on the page.
_MAX_METHODS = 3

#: The whole plan is six lines at most (the 3+3 cap), and this is the ceiling on
#: what one call will be asked to cover even if that ever grows.
_MAX_STEPS = 8

_MAX_NAME_CHARS = 60
_MAX_BRIEF_CHARS = 160

#: The step text is already a sentence or two; anything past this is a step that
#: went wrong upstream, not context worth paying for.
_MAX_STEP_CHARS = 400

#: Reviewed methods offered per step. The seeded rows hold four; all four are
#: worth offering, since the point is that the model picks the one that fits.
_MAX_OPTIONS = 4

_LEADING_BULLET = re.compile(r"^\s*[-*•·]+\s*")


def _prompt(steps: list[dict]) -> str:
    parts = []
    for i, step in enumerate(steps[:_MAX_STEPS], start=1):
        text = str(step.get("step") or "").strip()[:_MAX_STEP_CHARS]
        if not text:
            continue
        # "confirm" and "solve" change what a good method is: one is a way to
        # find out, the other is a way to change something. Spelled out rather
        # than passed as the engine's own vocabulary, which means nothing to a
        # model that has not read the pipeline.
        kind = ("a check to run before acting"
                if step.get("type") == "confirm" else "a change to make")
        line = f"{i}. [{kind}] {text}"
        focus = str(step.get("focus") or "").strip()
        if focus:
            line += f" (area: {focus})"
        parts.append(line)

        # The reviewed methods this step's intervention carries. Offered rather
        # than imposed: the library attaches them to the whole intervention,
        # which may cover three steps, so which one fits THIS step is a
        # judgement the curation never made. A reviewed name chosen for the
        # right step beats an invented one, and beats the same name under all
        # three.
        options = [o for o in (step.get("options") or []) if o.get("name")]
        for opt in options[:_MAX_OPTIONS]:
            brief = str(opt.get("brief") or "").strip()
            parts.append(f"   options: {opt['name']}" + (f" -- {brief}" if brief else ""))
    return "\n".join(parts)


def _clean(value, limit: int) -> str:
    return _LEADING_BULLET.sub("", str(value)).strip()[:limit]


def _parse(reply: str, allowed: set[str],
           curated: Mapping[str, set[str]] | None = None) -> dict[str, dict]:
    """`{"<number>": {"name", "brief", "source"}}`, dropping everything else.

    Permissive about the envelope -- models wrap JSON in prose or a code fence
    often enough that refusing those would throw away good answers -- and strict
    about the content: a number not in the input is never accepted, which is the
    shape a method for a step nobody asked about arrives in. An entry with no
    `name` is dropped; a brief with nothing to attach it to is not a method.

    `source` is decided HERE, not by the model: "library" when the name matches
    one of the reviewed options that step was offered, "ally" otherwise. The
    model cannot promote its own invention to reviewed content by claiming a
    source, and a founder reading the page can always tell which they have.
    """
    start, end = reply.find("{"), reply.rfind("}")
    if start < 0 or end <= start:
        return {}
    try:
        data = json.loads(reply[start : end + 1])
    except (ValueError, TypeError):
        return {}
    if not isinstance(data, dict):
        return {}
    curated = curated or {}

    out: dict[str, dict] = {}
    for key, method in data.items():
        key = str(key).strip()
        if key not in allowed:
            continue
        # A list is accepted too: the model sometimes answers with one anyway,
        # and the first entry is the answer rather than a reason to drop it.
        if isinstance(method, list):
            method = method[0] if method else None
        if isinstance(method, dict):
            name = _clean(method.get("name") or "", _MAX_NAME_CHARS)
            brief = _clean(method.get("brief") or "", _MAX_BRIEF_CHARS)
        elif isinstance(method, str):
            name, brief = _clean(method, _MAX_NAME_CHARS), ""
        else:
            continue
        if not name:
            continue
        reviewed = {n.casefold() for n in curated.get(key, set())}
        out[key] = {
            "name": name,
            "brief": brief or None,
            "source": "library" if name.casefold() in reviewed else "ally",
        }
    return out


def methods_for_steps(provider, steps: list[dict],
                      *, timeout_seconds: float = 25.0) -> dict[int, dict]:
    """`{step_index: {name, brief, source}}` -- ONE method per step.

    One per step, not a list, because the page shows each step with the single
    thing to do about it. A list under every step was what made three steps
    from one intervention render the same two cards three times.

    `steps` is `[{"step", "type", "focus", "options"}]` in the order the founder
    sees them, where `options` are the reviewed methods that step's intervention
    carries; the returned keys are indexes into that list. Best-effort by
    contract: returns `{}` rather than raising for any failure, because the
    caller falls back to the reviewed list when a step is missing here.
    """
    body = _prompt(steps)
    if not body:
        return {}
    allowed = {str(i) for i in range(1, min(len(steps), _MAX_STEPS) + 1)}
    curated = {
        str(i): {str(o.get("name")) for o in (step.get("options") or []) if o.get("name")}
        for i, step in enumerate(steps[:_MAX_STEPS], start=1)
    }

    request = LLMRequest(
        messages=(
            LLMMessage(role=LLMRole.SYSTEM, content=_SYSTEM),
            LLMMessage(role=LLMRole.USER, content=body),
        ),
        # Just off zero: this is prose a human reads, and identical wording for
        # every founder who hits the same gap reads as canned -- the same reason
        # recommendation_llm.py does not run at 0.0 either.
        temperature=0.2,
        max_tokens=900,
    )
    try:
        reply = run_sync(_generate(provider, request, timeout_seconds))
    except (LLMError, TimeoutError, OSError) as exc:
        logger.warning("action-plan methods failed: %s", exc)
        return {}
    except Exception as exc:  # noqa: BLE001 -- never worth failing a page over
        logger.warning("action-plan methods failed unexpectedly: %s", exc)
        return {}

    parsed = _parse(reply or "", allowed, curated)
    # Back to zero-based indexes into `steps`, which is what the caller holds.
    return {int(key) - 1: method for key, method in parsed.items()}


async def _generate(provider, request: LLMRequest, timeout_seconds: float) -> str:
    result = await asyncio.wait_for(provider.generate(request), timeout=timeout_seconds)
    return result.text


# --- plain language for the curated briefs -----------------------------------
#
# The method NAMES stay exactly as curated. "The Mom Test" and "Jobs To Be
# Done" are the things a founder googles, and renaming them would cut them off
# from everything written about them.
#
# The one-line BRIEFS are the problem. They were written for a reader who
# already knows the vocabulary, and the founder reading them on a phone does
# not. Live on 2026-10-13:
#
#     Define what you do relative to the alternative a specific person would
#     otherwise choose, in their words rather than your category's.
#
# That is a real instruction wearing a disguise. It means: describe your
# product by what it replaces, using your customer's words.
#
# Rewriting rather than re-curating because there are ~1,600 of these across
# 417 interventions, and a hand pass over all of them is a content project
# measured in weeks while founders read the current wording today.

_PLAIN_SYSTEM = (
    "You rewrite one-line explanations so a busy founder understands them "
    "immediately, on a phone, without re-reading. "
    "Keep the SAME meaning and the same instruction -- you are translating, "
    "not advising. Never add a step, an opinion, or any claim that was not "
    "already there, and never drop part of what it says. "
    "Use everyday words. Replace business jargon with what it actually means. "
    "Prefer the active voice and a direct instruction. "
    "One sentence, under 20 words where the meaning allows it. "
    "Never write a method name that is not in the input. "
    'Reply with JSON only: {"<method name>": "<plain sentence>", ...}'
)

#: Briefs sent in one call. The page shows at most three methods per step and
#: six steps, so this covers a whole plan with room to spare.
_MAX_BRIEFS = 20


def plain_briefs(provider, briefs: Mapping[str, str],
                 *, timeout_seconds: float = 25.0) -> dict[str, str]:
    """`{method name: plain-English brief}` for whatever came back usable.

    Best-effort by contract, like everything else in this module: returns `{}`
    rather than raising, and a name missing from the result keeps its curated
    wording. A founder reading the original dense sentence is a worse page; a
    founder reading a rewrite that changed the meaning is a worse week.
    """
    wanted = {str(k).strip(): str(v).strip()
              for k, v in (briefs or {}).items()
              if str(k).strip() and str(v).strip()}
    if not wanted:
        return {}
    wanted = dict(list(wanted.items())[:_MAX_BRIEFS])

    body = "\n".join(f"{name}: {brief}" for name, brief in wanted.items())
    request = LLMRequest(
        messages=(
            LLMMessage(role=LLMRole.SYSTEM, content=_PLAIN_SYSTEM),
            LLMMessage(role=LLMRole.USER, content=body),
        ),
        # Zero, unlike the method generator. That one is writing prose and
        # identical wording across founders reads as canned; this one is
        # translating a fixed sentence, where the same input SHOULD give the
        # same output -- two founders looking at "The Mom Test" should not see
        # it explained two different ways.
        temperature=0.0,
        max_tokens=900,
    )
    try:
        reply = run_sync(_generate(provider, request, timeout_seconds))
    except (LLMError, TimeoutError, OSError) as exc:
        logger.warning("plain-language briefs failed: %s", exc)
        return {}
    except Exception as exc:  # noqa: BLE001 -- never worth failing a page over
        logger.warning("plain-language briefs failed unexpectedly: %s", exc)
        return {}

    return _parse_briefs(reply or "", set(wanted))


def _parse_briefs(reply: str, allowed: set[str]) -> dict[str, str]:
    """Same envelope tolerance and content strictness as `_parse`.

    A name not in the input is dropped: that is the shape a rewrite of a method
    the founder was never offered arrives in, and it would render as a method
    card with no step behind it.
    """
    start, end = reply.find("{"), reply.rfind("}")
    if start < 0 or end <= start:
        return {}
    try:
        data = json.loads(reply[start : end + 1])
    except (ValueError, TypeError):
        return {}
    if not isinstance(data, dict):
        return {}

    out: dict[str, str] = {}
    for name, brief in data.items():
        name = str(name).strip()
        if name not in allowed or not isinstance(brief, (str, int, float)):
            continue
        text = _clean(brief, _MAX_BRIEF_CHARS)
        if text:
            out[name] = text
    return out
