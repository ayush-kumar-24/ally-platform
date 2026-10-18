"""Whether a founder's answer actually said anything.

A live ideation report printed "i dont remember" as the founder's CORE VALUES
card, repeated it in the Founder DNA prose ("A pattern worth naming: i dont
remember"), and quoted two "I'm not sure" answers under "These moments carried
the most weight". Every one of those is the report presenting a non-answer as
a finding about the person.

This is deliberately NOT a scoring change. A founder who says "I don't know
what one dabba costs me" is telling us something real and it must keep counting
against them. What is filtered here is narrower: text that carries no content
about the business at all, and only where the report would QUOTE it back as
though it did -- a DNA card, or an evidence quote.

Kept as a whitelist of whole phrases rather than a keyword search, because
"I'm not sure how I'd find out" and "I don't know if anyone would pay" are real
answers containing the same words. Matching the whole string (after stripping
punctuation and case) is the only rule that cannot swallow one of those.
"""
from __future__ import annotations

import re

#: Normalised forms of an answer that declines to answer. Apostrophes, case and
#: trailing punctuation are stripped before the comparison, so one entry covers
#: "I don't remember.", "i dont remember" and "I DONT REMEMBER".
_NON_ANSWERS = frozenset({
    "i dont remember",
    "i dont remember right now",
    "i dont know",
    "i dont know right now",
    "im not sure",
    "i am not sure",
    "not sure",
    "unsure",
    "i dont know yet",
    "dont know yet",
    "no idea",
    "cant remember",
    "i cant remember",
    "i dont want to answer this",
    "i dont want to answer",
    "prefer not to say",
    "skip",
    "skipped",
    "na",
    "n a",
    "no comment",
    "dont know",
    "dont remember",
})

# DELIBERATELY ABSENT: "nothing", "none", "pass", "zero". Each is a complete and
# informative answer to questions this diagnosis actually asks -- "what have you
# tried?" / "nothing", "how many people outside your network?" / "zero" -- and
# filtering them would delete the founder's strongest admissions from their own
# evidence section. A declined answer and a bleak answer are not the same thing.

_STRIP = re.compile(r"[^a-z0-9 ]+")
_SPACES = re.compile(r"\s+")


def _normalise(text: str) -> str:
    return _SPACES.sub(" ", _STRIP.sub("", text.lower())).strip()


def is_non_answer(text: object) -> bool:
    """True when `text` declines to answer rather than answering.

    Anything that is not a string, or is blank, counts as a non-answer -- the
    callers all use this to decide whether there is something worth printing.
    """
    if not isinstance(text, str):
        return True
    normalised = _normalise(text)
    return not normalised or normalised in _NON_ANSWERS


def said_something(text: object) -> bool:
    """The positive form, for filter() and comprehensions that read better."""
    return not is_non_answer(text)


#: Openers that reject the question's OPTIONS rather than answering within them.
#:
#: A live healthcare report quoted this under "what you said that is already
#: working":
#:
#:   Q: "Who actually hands over the money, the patient, an employer, an
#:       insurer or the government?"
#:   A: "None of those -- the pharmacy owner, out of his own pocket."
#:
#: The answer is excellent. The pairing is not: printed together they show the
#: report presenting a rejected premise as proof the premise held, which reads
#: as a report not following its own evidence. The founder was selling software
#: to a shopkeeper and the question offered only care-chain payers.
#:
#: PREFIX MATCH ONLY, and that is the whole safety of this rule. "I tried four
#: channels and none of those worked" is a real answer about the business that
#: happens to contain the phrase, and filtering it would delete a genuine
#: admission. Only an answer that OPENS by rejecting the options is caught.
_PREMISE_REJECTIONS = (
    "none of those",
    "none of these",
    "none of the above",
    "not any of those",
    "neither of those",
    "neither of these",
    "none of them",
)


def rejects_the_premise(text: object) -> bool:
    """True when the answer opens by rejecting the question's own options.

    Narrower than is_non_answer and for a different purpose: the founder DID
    answer, often well. What this marks is that the QUESTION did not fit, so
    quoting the pair back as evidence misrepresents both.

    Not a scoring change, and not a reason to discard the answer anywhere the
    report is reasoning from it -- only where it would be quoted beside the
    question it declined.
    """
    if not isinstance(text, str):
        return False
    normalised = _normalise(text)
    return any(normalised.startswith(opener) for opener in _PREMISE_REJECTIONS)
