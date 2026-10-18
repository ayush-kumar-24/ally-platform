"""Shortening a founder's own words without breaking a sentence.

Every page of the report quotes answers back to the founder, and every one of
those quotes has a length budget -- a card, a pull-quote, a trail step. The
cheap way to meet a budget is `text[:n]`, and the cheap way reads as a bug:

    A pattern worth naming: About six weeks ago, Arjun.

That line is six words off the front of a long answer, printed with a full stop
as though it were the finding. Nothing told the reader it was cut.

Two rules, because two different jobs:

* `trim_at_sentence` is for text that is too long. It ends on a full stop where
  one is available and marks the cut with an ellipsis otherwise, so a trim
  always looks like a trim.
* `first_thought` is for text that must be compressed to a line or two. It
  takes whole sentences, and keeps taking them until it has enough to stand on
  its own -- because a founder who answers "Farhan." and then explains why has
  put the substance in the second sentence, not the first.
"""

from __future__ import annotations

#: A kept quote shorter than this is a lead-in, not a thought. Live cards read
#: "Core Motivation: The bridge.", "Focus Attention: Last week." and
#: "Emotional Intelligence: Farhan." -- each the founder's opening reply to a
#: question that is not printed next to it, with the explanation that followed
#: thrown away. The LLM summariser is already told not to do this
#: (narrator.summarise_dimensions); this is the same rule for the trim that
#: runs when the summariser is unavailable.
MIN_THOUGHT_CHARS = 50

#: Words whose full stop ends an abbreviation, not a sentence. A founder writing
#: "Arjun R. told me" or "approx. 40 clinics" hands us a mid-clause full stop,
#: and taking it for a sentence end is how a quote loses its verb.
_ABBREVIATIONS = frozenset({
    "mr", "mrs", "ms", "dr", "prof", "sr", "jr", "st", "vs", "etc", "eg", "ie",
    "approx", "inc", "ltd", "pvt", "co", "no", "fig", "dept", "est", "min",
    "max", "rs", "govt", "ph", "a.m", "p.m",
})

_OPENERS = "(\"'“‘[{"


def _ends_an_abbreviation(text: str, dot: int) -> bool:
    """Is the full stop at `dot` part of a word rather than the end of one?"""
    word = text[:dot].rsplit(" ", 1)[-1].lstrip(_OPENERS)
    if len(word) == 1 and word.isalpha():
        return True                      # "Arjun R." -- an initial
    return word.lower() in _ABBREVIATIONS


def sentence_ends(text: str) -> list[int]:
    """Index just past each real sentence terminator, left to right.

    Scanned in one pass rather than searched per terminator: looking for "."
    before "!" returns the SECOND sentence of "Ship it! Then rest.".
    """
    ends: list[int] = []
    for i, ch in enumerate(text):
        if ch not in ".!?":
            continue
        if i + 1 < len(text) and text[i + 1] != " ":
            continue                     # "3.5", "goxl.in", "Really?!"
        if ch == "." and _ends_an_abbreviation(text, i):
            continue
        ends.append(i + 1)
    return ends


def normalise(text: str | None) -> str:
    """One line, single-spaced. Founders paste from WhatsApp and email."""
    return " ".join((text or "").split())


def trim_at_sentence(text: str | None, limit: int) -> str:
    """`text` cut to fit `limit`, on a sentence boundary where there is one.

    A quote that ends on a full stop reads as finished. One that ends on a word
    boundary gets an ellipsis, because the founder's thought did not end there
    and the page should not pretend it did.

    A sentence boundary is only used when it is past the halfway mark: ending a
    300-character budget after 40 characters throws away most of the answer to
    gain a full stop, which is the trade the "About six weeks ago, Arjun." line
    made.
    """
    text = normalise(text)
    if len(text) <= limit:
        return text
    fits = [e for e in sentence_ends(text) if e <= limit]
    if fits and fits[-1] * 2 >= limit:
        return text[: fits[-1]]
    cut = text[:limit].rsplit(" ", 1)[0].rstrip(" ,;:-")
    return f"{cut}…"


def first_thought(text: str | None, limit: int) -> str:
    """The opening of `text`, in whole sentences, long enough to stand alone.

    Whole sentences only: this is printed under a label with no question beside
    it, so a fragment has nothing to lean on. Sentences are taken until the
    result clears `MIN_THOUGHT_CHARS` or the next one would not fit, which is
    what turns "About six weeks ago, Arjun." into the sentence that says what
    Arjun did.

    When the first sentence alone is longer than `limit` there is nothing to
    keep whole, so it falls to `trim_at_sentence`'s marked word-boundary cut.
    """
    text = normalise(text)
    if not text:
        return ""
    kept = 0
    for end in sentence_ends(text):
        if end > limit:
            break
        kept = end
        if kept >= MIN_THOUGHT_CHARS:
            break
    if kept:
        return text[:kept]
    return trim_at_sentence(text, limit)
