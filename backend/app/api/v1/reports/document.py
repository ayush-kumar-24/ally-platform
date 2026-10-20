"""The founder report as ONE HTML document -- the single source of truth.

Screen and PDF render from this module and nothing else. Before it existed the
report was written twice (a React page and a hand-written print_html), which is
exactly how the PDF drifted from the screen: two implementations of one design,
kept in step by discipline rather than by construction. A founder who downloads
their report must get the document they were just reading, not a lookalike.

So: `build_report_document(...)` emits a complete, self-contained page. The API
serves it to the React shell as-is, and Gotenberg renders the same bytes to PDF.
The only difference between the two is `for_print`, and it is deliberately tiny
-- see document_style.PRINT_ONLY for everything a page of paper changes.

Fonts are base64-embedded rather than linked, so neither surface depends on a
font CDN and the PDF cannot silently render in a fallback face.
"""

from __future__ import annotations

import html
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Mapping, Sequence

from app.api.v1.reports.document_style import PRINT_ONLY, STYLE, font_face_css
from app.api.v1.reports.non_answers import is_non_answer, rejects_the_premise
from app.api.v1.reports.plain_words import (
    band_words, confidence_words, fact_label, status_words,
)
from app.api.v1.reports.trimming import trim_at_sentence

# --- band thresholds ---------------------------------------------------------
# Shared by every bar and chip so a 42 is the same colour wherever it appears.
_CRITICAL_MAX = 35
_WATCH_MAX = 60

#: Strength score a dimension needs to reach the "Lean on this" column.
#:
#: Was _WATCH_MAX (60), the same boundary the colour bands use. Those are not
#: the same question: 60 is where a dimension stops LOOKING amber, and this is
#: where there is enough there to lean on. Measured on a growth-stage run,
#: Strategy & Planning came in at four amber and one red -- a dimension the
#: founder is genuinely handling -- and scored 57, so the column came back
#: empty while the page told him nothing was working.
#:
#: 55 is the bottom of the catalogue's own "Needs Attention" band, so a
#: dimension has to clear that band's floor rather than merely exist.
_STRENGTH_MIN = 55

#: Scored answers a dimension needs before the report will call it a STRENGTH.
#:
#: Started at 3, matching Settings.MIN_ANSWERS_PER_PILLAR_SCORE, on the
#: reasoning that a dimension is a narrower thing than a pillar so the pillar
#: floor was a safe borrowing. Measured, it was too high: the engine spreads
#: roughly thirty questions across fourteen dimensions, so most dimensions end
#: a session with one or two answers and only the ones the adaptive advisor
#: dug into reach three. Since it digs where it suspects PROBLEMS, a floor of 3
#: systematically admitted the weak dimensions and excluded the healthy ones --
#: the opposite of what the column is for.
#:
#: 2 still rules out the case this exists to stop: a dimension asked about once
#: and answered well is not evidence of a strength, and that was how
#: Competitive Awareness came to be called "the machinery you will use to fix
#: the column on the right" for a founder who was never asked about it.
_MIN_STRENGTH_ANSWERS = 2


def _tone(score: int) -> str:
    if score < _CRITICAL_MAX:
        return "t-critical"
    if score < _WATCH_MAX:
        return "t-watch"
    return "t-ok"


#: Band wording for a score whose real band the narrative did not carry.
#:
#: The report's stated contract is bands, not numbers (see generator.py's
#: header and ReportNarrative.exposes_numeric_scores, which is False): raw
#: pillar scores and confidence percentages are the grade-anxiety surface the
#: diagnosis was designed to avoid. This document printed them anyway -- the
#: bar value, the chip value, and "Confidence 42%" three times over -- so the
#: page and the PDF contradicted the flag the API set on the very same report.
#: Real bands come from readiness_pillars.score_bands via the narrative; these
#: are the fallback for a pillar the narrative did not describe.
_BAND_WORDS = {"t-critical": "Not working yet", "t-watch": "Coming along",
               "t-ok": "Working well"}

#: Same spelling-out the narrator uses, so the page and the prose count the
#: same pillars the same way. Falls back to the digit outside the range,
#: which six pillars cannot reach.
_WORDS = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six"}


def _band_word(score: int) -> str:
    return _BAND_WORDS[_tone(score)]


def _num(value: Any, default: int = 0) -> int:
    """Scores arrive as Decimal, str or int depending on the path that wrote
    them. One coercion point beats a dozen int(float(...)) calls."""
    if value is None:
        return default
    try:
        return int(Decimal(str(value)))
    except (InvalidOperation, ValueError, TypeError):
        return default


def _pct(value: Any, default: int = 0) -> int:
    """A 0..1 ratio as a whole percentage."""
    if value is None:
        return default
    try:
        return int(round(float(Decimal(str(value))) * 100))
    except (InvalidOperation, ValueError, TypeError):
        return default


def e(text: Any) -> str:
    """Escape. Every founder-authored string passes through here -- answers are
    user input and land in both the page and the PDF."""
    return html.escape(str(text if text is not None else ""))


def _first_name(full: str | None) -> str:
    return (full or "").strip().split(" ")[0] or "there"


def _section(narrative, key: str):
    for s in getattr(narrative, "sections", ()):
        if s.key == key:
            return s
    return None


def _facts(narrative, key: str) -> Mapping[str, Any]:
    sec = _section(narrative, key)
    return (sec.facts or {}) if sec is not None else {}


# --- fragment builders -------------------------------------------------------

def _bar(name: str, score: int, sub: str = "", band: str | None = None) -> str:
    """One pillar. The BAR is proportional to the score; the label beside it is
    the band, never the number -- a filled track shows relative standing without
    handing the founder a mark out of 100."""
    sub_html = f'<span class="bar-weight">{e(sub)}</span>' if sub else ""
    return (
        f'<div class="bar-row {_tone(score)}">'
        f'<div class="bar-name">{e(name)}{sub_html}</div>'
        f'<div class="bar-track"><div class="bar-fill" style="width:{max(score, 0)}%"></div></div>'
        f'<div class="bar-val">{e(band_words(band) or _band_word(score))}</div></div>'
    )


def _chip(name: str, score: int) -> str:
    # A 0 would render as an invisible track, which reads as "no data" rather
    # than "nothing here yet" -- floor the *bar* at 4%.
    width = max(score, 4)
    return (
        f'<div class="chip-row {_tone(score)}"><span>{e(name)}</span>'
        f'<div class="mini-track"><div class="mini-fill" style="width:{width}%"></div></div>'
        f'<span class="chip-num">{e(_band_word(score))}</span></div>'
    )


def _block(num: str, heading: str, body: str) -> str:
    return (
        f'<section class="block"><div class="block-head">'
        f'<span class="block-num">{e(num)}</span><h2>{e(heading)}</h2></div>'
        f'<div class="block-body">{body}</div></section>'
    )


def _paras(prose: str | None) -> str:
    """Narrator prose arrives as plain text with blank-line paragraph breaks."""
    if not prose:
        return ""
    chunks = [c.strip() for c in str(prose).split("\n\n") if c.strip()]
    return "".join(f"<p>{e(c)}</p>" for c in chunks)


def _ring(band: str, score: int) -> str:
    radius, circumference = 80, 502.65
    dash = max(min(score, 100), 0) / 100 * circumference
    stroke = {"t-critical": "#BC5540", "t-watch": "#C2892B"}.get(_tone(score), "#2FBF71")
    return (
        '<div class="ring-wrap"><div class="ring">'
        f'<svg width="186" height="186" viewBox="0 0 186 186" aria-hidden="true">'
        f'<circle cx="93" cy="93" r="{radius}" fill="none" stroke="rgba(255,255,255,.13)" '
        f'stroke-width="11"></circle>'
        f'<circle cx="93" cy="93" r="{radius}" fill="none" stroke="{stroke}" stroke-width="11" '
        f'stroke-linecap="round" stroke-dasharray="{dash:.1f} {circumference}"></circle></svg>'
        f'<div class="ring-face"><div class="ring-band">{e(band_words(band))}</div>'
        f'<div class="ring-sub">Business Health</div></div></div>'
        '<div class="ring-note">Where you are today &mdash; not a verdict on whether '
        'this works.</div></div>'
    )


# --- sections ----------------------------------------------------------------

def _hero(name: str, health: Mapping[str, Any], categories: Sequence[Mapping[str, Any]],
          pillars: Sequence[Mapping[str, Any]], when: str, with_actions: bool,
          *, has_root_cause: bool, wellbeing_first: bool) -> str:
    """The title header.

    `wellbeing_first` is the DISTRESS variant's whole point: that founder is not
    opened with a business-health ring and a claim about what is wrong with
    their company. They get their name, the date, and then the acknowledgement
    the variant put first -- the ring and the diagnosis lede are dropped, not
    reordered around.

    `has_root_cause` follows the narrative rather than the raw insights: on
    NO_CLEAR_DIAGNOSIS the generator deliberately omits problem_path, and the
    lede must not promise a root cause the report then does not state.
    """
    band = str(health.get("band") or "In progress")
    overall = _num(health.get("overall_score"))
    # The band, not the number. Showing "31/100" to a founder is a grade; the
    # band plus the arc says the same thing without handing them a verdict.
    actions = (
        '<div class="hero-actions">'
        '<button class="btn btn-primary" data-report-action="download">Download PDF</button>'
        '<button class="btn btn-ghost" data-report-action="share">Share</button></div>'
    ) if with_actions else ""

    if wellbeing_first:
        return (
            f'<header class="hero hero-quiet"><div>'
            f'<span class="eyebrow">Founder Clarity Report &middot; {e(when)}</span>'
            f'<h1>{e(name)}, before anything about the business</h1>'
            f'<p>This one starts with how you are doing, because that comes '
            f'first.</p>{actions}</div></header>'
        )

    headline = (f"{e(name)}, here&rsquo;s what&rsquo;s actually in your way"
                if has_root_cause else f"{e(name)}, here&rsquo;s where you stand")
    # ASSESSED pillars, not every pillar in the model. `pillars` carries a row
    # for each of the six with score None where the stage put it out of scope,
    # and the Business DNA section below filters those out -- so the hero said
    # "6 pillars" over a page showing two. Same filter, one number.
    assessed = [p for p in pillars if p.get("score") is not None]
    n_pillars = len(assessed) or len(pillars)
    lede = (f"Ally looked at {len(categories)} parts of your business and "
            f"{n_pillars} main area{'s' if n_pillars != 1 else ''}")
    lede += (", and found one thing that explains most of what is in your way."
             if has_root_cause
             else ". Nothing stood out as the single thing in your way &mdash; "
                  "what follows is what we did find.")
    return (
        f'<header class="hero"><div>'
        f'<span class="eyebrow">Founder Clarity Report &middot; {e(when)}</span>'
        f'<h1>{headline}</h1>'
        f'<p>{lede}</p>{actions}</div>{_ring(band, overall)}</header>'
    )


def _pillar_bands(narrative) -> dict[str, str]:
    """pillar name -> its written band, from the narrative's Business DNA facts.

    The bands are the report's own vocabulary for a score (readiness_pillars.
    score_bands), so preferring them over a threshold guess keeps the page
    saying what the narrative says about the same pillar.
    """
    out: dict[str, str] = {}
    for p in (_facts(narrative, "business_dna").get("pillars") or []):
        if isinstance(p, Mapping):
            name, band = p.get("pillar_name"), p.get("band")
            if name and band:
                out[str(name)] = str(band)
    return out


#: A band description shorter than this is one thought, and one thought does
#: not want a bullet in front of it.
_MIN_BULLETS = 2


def _band_bullets(desc: str) -> str:
    """The band description as bullets, one per sentence.

    A founder said these cards were "so big and uninteresting to read, just a
    full paragraph" -- and they were: four or five sentences in one block, per
    card, six cards. The text is now three short statements
    (migration e7c2a94f1b58) and each gets its own line, so the card can be
    skimmed rather than read.

    Split on the sentence, not stored as a list, because
    `score_bands[].description` is a string everywhere that reads it -- the
    payload, the frontend, the PDF -- and changing that shape to win a bullet
    would be a schema change for a layout.

    One sentence stays a paragraph: a bullet in front of a single thought is
    just an indent. Text with no sentence end at all also stays a paragraph, so
    a description the team writes without full stops still renders.
    """
    text = " ".join((desc or "").split())
    if not text:
        return ""
    lede = ('<span class="verdict-desc-lede">What this usually means:</span>')
    # Only on ". " -- not on "?" or "!", which do not appear in these, and not
    # on a full stop with no space after it, which is how "2.5%" and "Rs 1.5
    # crore" survive if a description ever carries one.
    parts = [p.strip() for p in re.split(r"(?<=\.)\s+", text) if p.strip()]
    if len(parts) < _MIN_BULLETS:
        return f'<p class="verdict-desc">{lede} {e(text)}</p>'
    items = "".join(f"<li>{e(p)}</li>" for p in parts)
    return (f'<div class="verdict-desc">{lede}'
            f'<ul class="verdict-points">{items}</ul></div>')


def _coverage_note(pillar: Mapping[str, Any]) -> str:
    """"Execution Velocity only", when the stage covers part of this pillar.

    The same claim `narrator._pillar_label` makes in prose, in the bar's
    secondary line rather than its name -- the name is the key `_pillar_bands`
    looks a band up by, so qualifying it there would silently break the band
    beside every partial pillar.
    """
    covered = [str(d) for d in (pillar.get("dimensions_in_scope") or ())]
    total = int(pillar.get("dimensions_total") or 0)
    if not total or not covered or len(covered) >= total:
        return ""
    if len(covered) == 1:
        return f"{covered[0]} only"
    return f"{', '.join(covered[:-1])} and {covered[-1]} only"


def _standing(pillars: Sequence[Mapping[str, Any]], bands: Mapping[str, str]) -> str:
    """The pillar bars, lowest first.

    ASSESSED PILLARS ONLY. A pillar with no score is one the stage never put in
    scope, or one the session gave too few answers to (see
    Settings.MIN_ANSWERS_PER_PILLAR_SCORE). Its score arrives as None, `_num`
    floors that to 0, and 0 is a Critical gap that sorts to the TOP -- so this
    page opened an ideation founder with "Revenue Maturity: Critical gap" and
    "Team & Leadership: Critical gap" for two pillars they were never asked a
    single question about. The generator's narrative path already drops them
    ("a bandless row ... reads as a pillar that failed rather than one that was
    never in scope"); this path reads the raw insights instead and did not.
    """
    scored = [p for p in pillars if p.get("score") is not None]
    if not scored:
        return ""
    # Why the shown percentages will not add up to 100.
    #
    # Each bar prints the pillar's share of the WHOLE readiness model -- all six
    # pillars, summing to 100. Dropping the unscored ones (correct, per the
    # docstring) therefore leaves a page whose percentages sum to less, and a
    # founder who adds them up finds a gap with nothing accounting for it. One
    # real report showed 25 + 20 + 15 + 10 = 70% and said nothing about the
    # missing 30, which was Revenue Maturity and Team & Leadership, neither of
    # which the stage had put in scope.
    #
    # Naming them is the same judgement already applied to the empty rows in the
    # architecture tables and to the omitted impact section: a number the reader
    # can see is short needs a reason beside it, not silence.
    unscored = [p for p in pillars if p.get("score") is None]
    ranked = sorted(scored, key=lambda p: _num(p.get("score")))
    bars = "".join(
        _bar(str(p.get("pillar_name") or "Pillar"), _num(p.get("score")),
             " · ".join(part for part in (
                 f"{_num(p.get('weight'))}% of overall" if p.get("weight") else "",
                 _coverage_note(p),
             ) if part),
             band=bands.get(str(p.get("pillar_name") or "")))
        for p in ranked
    )
    # NOT hardcoded "Six". Business DNA Part 3 puts four pillars at ideation, and
    # a pillar the session could not gather enough answers for drops out at any
    # stage -- so this counts what is actually on the page. Saying "six" over
    # four bars is the same overstatement the per-pillar coverage note exists to
    # prevent, one level up.
    count = _WORDS.get(len(ranked), str(len(ranked))).capitalize()
    noun = "area" if len(ranked) == 1 else "areas"
    return (f"<p>{count} {noun} of your business, ordered by how much each one "
            "matters where you are now. Weakest first &mdash; that is also the "
            "order to work in.</p>"
            f'<div class="bars">{bars}</div>'
            f"{_unscored_note(ranked, unscored)}")


_NOT_ASSESSED_WORDS = {
    "stage": "not part of the picture at your stage",
    "solo": "needs a team to assess, and you are solo",
    "thin": "too few answers this time to score fairly",
}


def _unscored_note(ranked: Sequence[Mapping[str, Any]],
                   unscored: Sequence[Mapping[str, Any]]) -> str:
    """Account for the percentage the bars above do not cover.

    Silent only when the bars genuinely cover the whole model, so a complete
    report gains nothing it does not need.
    """
    shown = sum(_num(p.get("weight")) or 0 for p in ranked)
    if not unscored or shown >= 100:
        return ""
    by_reason: dict[str, list[str]] = {}
    for p in unscored:
        name = str(p.get("pillar_name") or "").strip()
        if not name:
            continue
        reason = _NOT_ASSESSED_WORDS.get(str(p.get("not_assessed_reason") or ""),
                                         "not scored this time")
        by_reason.setdefault(reason, []).append(name)
    if not by_reason:
        return ""
    parts = []
    for reason, names in by_reason.items():
        joined = (names[0] if len(names) == 1
                  else f"{', '.join(names[:-1])} and {names[-1]}")
        parts.append(f"{joined} &mdash; {reason}")
    missing = _num(100) - shown
    return (f"<p class=\"muted\">These add up to {_num(shown)}% rather than 100%. "
            f"The remaining {_num(missing)}% is {'; '.join(parts)}. "
            "Nothing is missing from the reading &mdash; those areas simply were "
            "not scored, so they are not counted for or against you.</p>")


def _high_low(categories: Sequence[Mapping[str, Any]],
              watched: Sequence[str] = ()) -> str:
    """Strengths and gaps, from the same category risks.

    Risk is stored 0..1 where 1 is worst, so strength is its inverse. Showing
    both halves matters: a report that lists only what is broken is a report a
    founder stops opening.

    `watched` is whatever the Areas to Monitor section is naming on this same
    page, and none of it may appear here. The two sections pick from opposite
    ends of one list -- this one takes the four LOWEST risks that clear the
    bar, that one the three HIGHEST still under the flag threshold -- which
    cannot collide on a long list and always does on a short one. A live
    all-green report with six dimensions printed Operations & Systems as a chip
    under "Lean on this ... these are working" and, four lines down, told the
    same founder to keep an eye on it.

    Monitoring wins. It is the more cautious of the two claims, and it is the
    one the narrator has already written into prose above these chips -- so
    dropping the chip leaves the page consistent, while dropping the prose
    would leave a heading over a contradiction.
    """
    if not categories:
        return ""
    scored = [(str(c.get("category") or "Dimension"), 100 - _pct(c.get("risk")))
              for c in categories]
    scored.sort(key=lambda pair: pair[1], reverse=True)

    # Which dimensions carry enough evidence to be CALLED something.
    #
    # Strength here is 100 - risk, and risk is near zero for two completely
    # different reasons: a dimension probed repeatedly that came back healthy,
    # and a dimension barely asked about. Both scored ~100 and both landed in
    # "Lean on this" -- so a live report told a founder that Competitive
    # Awareness was Strong and was "the machinery you will use" to fix the
    # rest, off a dimension the session never asked a single question about.
    # Two runs in a row produced this, on different founders.
    #
    # A gap needs no such floor: risk only rises when answers actually scored
    # badly, so a flagged dimension has its evidence by construction. It is
    # the ABSENCE of evidence that must never be read as health.
    def _can_be_a_strength(c: Mapping[str, Any]) -> bool:
        answers = int(c.get("answers_count") or 0)
        if answers < _MIN_STRENGTH_ANSWERS:
            return False
        # A red answer must not be half the evidence. With few answers the
        # smoothing prior pulls risk toward zero, so a dimension answered once
        # amber and once red scored 63 -- and the page then read "Team &
        # Leadership: Strong" in this column while the pillar bar above it said
        # Critical Gap, about the same founder, from the same answers.
        #
        # A minority of reds is fine and is what a real strength looks like:
        # four amber and one red is a dimension being handled, not a hole. Half
        # or more is not something to lean on.
        reds = int(c.get("red_count") or 0)
        return reds * 2 < answers

    evidenced = {
        str(c.get("category") or "Dimension")
        for c in categories
        if _can_be_a_strength(c)
    }

    # Split on the SAME boundary the band words use, not on a separate cut.
    # This used to filter at 50, which is not a band edge (_tone breaks at 35
    # and 60), so the two disagreed: a dimension scoring 62 reads "Strong" and
    # was still eligible for the gap column, and when nothing scored under 50
    # the `or scored[-3:]` fallback filled "Fix this first" with the bottom
    # three whatever their band. Live report, 25 Aug: "Fix this first --
    # Team & Leadership: Strong".
    watched_names = {str(w) for w in watched}
    strengths = [p for p in scored
                 if p[1] >= _STRENGTH_MIN and p[0] in evidenced
                 and p[0] not in watched_names][:4]
    gaps = [p for p in reversed(scored) if p[1] < _WATCH_MAX][:6]

    # Nothing genuinely weak is a real result, and saying so is better than
    # promoting three healthy dimensions into a column headed "Fix this first".
    if not gaps:
        right_body = (
            '<p class="panel-note">Nothing scored below the line this time. The '
            'weakest of the above is where any attention should go, but none of '
            'them is currently a gap.</p>')
    else:
        right_body = (f'<div class="chip-list">{"".join(_chip(n, s) for n, s in gaps)}</div>'
                      '<p class="panel-note">This is where the next two weeks should go.</p>')

    if not strengths:
        # Two different reasons for an empty column, and they are not the same
        # news. Saying "nothing has cleared the line" to someone whose session
        # simply did not probe deeply enough would be its own false verdict.
        thin = any(p[1] >= _STRENGTH_MIN for p in scored)
        left_body = (
            '<p class="panel-note">Not enough was asked about your stronger '
            'areas this session to call any of them a strength. That is a gap '
            'in the evidence, not a verdict on you &mdash; the column on the '
            'right is what this session can actually speak to.</p>'
            if thin else
            '<p class="panel-note">Nothing has cleared the line yet. That is normal '
            'this early, and it means the column on the right is the whole plan.</p>')
    else:
        left_body = (f'<div class="chip-list">{"".join(_chip(n, s) for n, s in strengths)}</div>'
                     '<p class="panel-note">These are working. They are the machinery you '
                     'will use to fix the column on the right.</p>')

    return (
        # NO "left" AND "right". The two panels are a 1fr 1fr grid above 860px
        # and stack into one column below it -- and the PDF stacks them too, so
        # this sentence was wrong in the one place a founder is most likely to
        # read it slowly. Each panel already carries its own heading; the copy
        # names them instead of pointing at where they sit.
        "<p>Every part of your business we looked at, in order. First what is "
        "working that you can build on, then what needs your attention "
        "next.</p>"
        '<div class="split">'
        '<div class="panel panel-strength"><div class="panel-title"><span class="dot"></span>'
        f'Lean on this</div>{left_body}</div>'
        '<div class="panel panel-gap"><div class="panel-title"><span class="dot"></span>'
        f'Fix this first</div>{right_body}</div></div>')


def _working(strengths: Sequence[Mapping[str, Any]]) -> str:
    """The founder's own answers that came back GREEN.

    The strengths column above this is scored per DIMENSION, and a dimension
    needs several answers before it can clear the bar -- deliberately, because
    calling a barely-asked dimension a strength is how the column used to
    invent them. The cost was that a founder with two genuinely good answers
    in two different dimensions saw an empty column and nothing else.

    So this is the same evidence treatment the report already gives the weak
    answers: quote what they said, name the dimension it counted toward, and
    assert nothing beyond it. A green grade is a judgement the session already
    made; printing it is not a new claim.
    """
    if not strengths:
        return ""
    quotes = []
    for item in strengths[:3]:
        question = str(item.get("question") or "").strip()
        answer = str(item.get("answer") or "").strip()
        category = str(item.get("category") or "").strip()
        # A green grade on a declined answer is a grading question, not a
        # reason to print "I'm not sure" under "what is already working".
        if not question or is_non_answer(answer):
            continue
        # An answer that rejected the question's options is not evidence FOR
        # them. Quoting the pair shows the report asserting a premise its own
        # evidence declined -- see rejects_the_premise for the live example.
        # The answer itself is usually fine; it is the pairing that misleads,
        # so the quote is skipped and the next green answer takes the slot.
        if rejects_the_premise(answer):
            continue
        # Long answers are trimmed, not summarised -- a paraphrase here would
        # be the report putting words in the founder's mouth on the one page
        # that is meant to be purely their own.
        answer = trim_at_sentence(answer, 400)
        cat_html = (f'<span class="quote-cat">{e(category)}</span>' if category else "")
        quotes.append(
            f'<div class="quote quote-good">{cat_html}'
            f'<div class="quote-q">{e(question)}</div>'
            f'<div class="quote-a">&ldquo;{e(answer)}&rdquo;</div></div>')
    if not quotes:
        return ""
    return ('<p class="working-lede">And here is what you said that is already '
            'working. These are your answers, graded on the same scale as '
            'everything else.</p>' + "".join(quotes))


def _root_cause(narrative, causes: Sequence[Mapping[str, Any]],
                categories: Sequence[Mapping[str, Any]],
                pillars: Sequence[Mapping[str, Any]]) -> str:
    """The finding, its confidence, and the trail that produced it.

    Intervention IDs never appear here -- a founder has no use for INT-9, and
    showing one is the report admitting it was written for the engine. Labels
    only, everywhere.
    """
    if not causes:
        return ""
    primary = causes[0]
    conf = _pct(primary.get("confidence"))
    label = str(primary.get("label") or primary.get("name") or "the pattern below")
    sec = _section(narrative, "problem_path")
    stated = str(_facts(narrative, "problem_path").get("stated_symptom") or "").strip()
    # Hard rule 5 (generator.py): Not-Tested must never read as certain as
    # Confirmed. The engine carries that categorically on every finding, which
    # is the honest way to say it -- unlike a percentage, which invites the
    # founder to read 62% as a mark rather than as how much evidence there was.
    status = str(primary.get("confirmation_status") or "").replace("_", " ").strip()

    # "Ruled out" has to mean ruled out. This took the top three pillars by
    # score with no floor and no regard for their red flags, so on a founder
    # whose pillars were all weak it named pillars that the SAME PAGE lists
    # under Red Flag Pillars -- "Founder Readiness, Market Clarity all scored
    # higher. This is not a discipline or capability gap", directly above a red
    # flag on both.
    #
    # A pillar can only be ruled out if it is not flagged and actually cleared
    # a band. When nothing qualifies, the step is dropped: the trail is honest
    # with four steps and dishonest with five.
    strongest = [
        p for p in sorted(pillars, key=lambda p: _num(p.get("score")), reverse=True)
        if not p.get("red_flag_triggered") and _num(p.get("score")) >= _STRENGTH_MIN
    ][:3]
    worst_cat = max(categories, key=lambda c: _pct(c.get("risk")), default=None)

    steps: list[tuple[str, str]] = []
    if stated:
        # The founder's own framing, trimmed -- their words open the trail.
        steps.append(("What you described", trim_at_sentence(stated, 240)))
    if strongest:
        names = ", ".join(str(p.get("pillar_name")) for p in strongest)
        steps.append(("What we ruled out",
                      f"{names} all came back stronger, so this is not about how "
                      f"hard you are working or what you can do."))
    if worst_cat is not None:
        steps.append(("What stood out",
                      f"Of everything we looked at, {worst_cat.get('category')} came "
                      f"back weakest."))
    if len(causes) > 1:
        steps.append(("The link to you",
                      "The same pattern showed up across answers that were not about "
                      "the same topic."))
    # NAMED ONCE. The heading two inches above this trail already says
    # "What looks like it is in your way: <label>", and repeating the label
    # here was one of five appearances of the same phrase across the document
    # -- honesty read back as padding. The status sentence stays: that is the
    # caveat, not the repetition.
    steps.append(("What we think it is",
                  "The pattern named above explains most of the rest."
                  + (f" This one is {status_words(status)}." if status else "")))

    trail = "".join(
        f'<div class="trail-step"><span class="step-num">{i}</span>'
        f'<p><b>{e(title)}</b> &mdash; {e(text)}</p></div>'
        for i, (title, text) in enumerate(steps, start=1)
    )
    # THE OTHERS, NOT THE LEAD. This grid is headed "What else pointed the same
    # way" and its first card was the primary finding again, labelled "the main
    # one" -- the heading of the section it sits inside. A founder read the same
    # phrase as the headline, in the trail, and then in a grid of alternatives.
    # When there is no second cause the grid is dropped entirely rather than
    # printed with one card restating the lead.
    cards = "".join(
        f'<div class="cause"><span class="cause-cat">'
        f'{e(c.get("category") or "Pattern")}</span>'
        f'<span class="cause-name">{e(c.get("label") or c.get("name"))}</span>'
        f'<span class="cause-conf">'
        f'{e(status_words(c.get("confirmation_status")) or "not tested yet")}'
        f' &middot; also showed up</span></div>'
        for c in causes[1:4]
    )
    strength = "High" if conf >= 75 else ("Moderate" if conf >= 50 else "Early")
    lead = _paras(sec.prose) if sec is not None and sec.prose else ""

    return (
        f'<div class="finding"><div class="finding-tag"><span class="dot"></span>'
        f'What Ally found &middot; {e(confidence_words(strength))}</div>'
        f'<h3>What looks like it is in your way: <em>{e(label)}</em>.</h3>'
        # The bar stays (it shows how settled the read is at a glance); the
        # number beside it does not.
        f'<div class="conf-row"><div class="conf-track">'
        f'<div class="conf-fill" style="width:{conf}%"></div></div>'
        f'<span class="conf-num">{e(confidence_words(strength))}</span></div></div>'
        f'{lead}'
        f'<div class="trail"><div class="trail-head">How Ally got here</div>'
        f'{trail}</div>'
        + (f'<p>What else pointed the same way:</p><div class="cause-grid">{cards}</div>'
           if cards else ""))


def _heard(symptoms: Sequence[Mapping[str, Any]]) -> str:
    """What the founder said, paired with what it meant.

    The quote is evidence, never the finding. Every one is followed by the
    interpretation it produced -- a report that only replays your own answers
    back at you has told you nothing.
    """
    quotes: list[str] = []
    for entry in symptoms:
        evidence = entry.get("evidence") or []
        category = str(entry.get("category") or "").strip()
        if not evidence:
            continue
        # "These moments carried the most weight" has to be true of the moment
        # it prints. A live report quoted two answers of "I'm not sure" under
        # that heading -- the founder declining to answer, presented back as
        # the evidence the diagnosis rests on. The answer still SCORED; it is
        # just not a quote, so this takes the first piece of evidence that
        # actually said something rather than the first one in the list.
        question = answer = None
        for candidate in evidence:
            if not isinstance(candidate, (list, tuple)) or len(candidate) < 2:
                continue
            if is_non_answer(candidate[1]):
                continue
            question, answer = candidate[0], candidate[1]
            break
        if answer is None:
            continue

        # The generic catalogue PATTERN line is gone.
        #
        # `symptoms` is catalogue text describing a pattern for this CATEGORY
        # -- schemas.SymptomHighlight says so itself: "written before this
        # founder existed". An earlier attempt kept it and relabelled it ("the
        # pattern this counted toward") on the theory that naming it as
        # general text made it safe to print. It did not. The live PDF still
        # produced, under a cloud-kitchen founder's own words: "Users signing
        # up but not completing onboarding or activating the core feature",
        # and, beside an answer about who packs an order, "Founding team has
        # no one with relevant domain expertise or prior startup experience"
        # -- about a chef of fourteen years.
        #
        # A label cannot rescue a sentence that is false about the reader's
        # business. The quote and the dimension it counted toward are both
        # true and both traceable; the catalogue line was neither, so it is
        # not printed. What replaces it is nothing, deliberately: this section
        # exists to show the founder the evidence, and the interpretation is
        # the whole rest of the report.
        cat_html = (f'<span class="quote-cat">{e(category)}</span>' if category else "")
        quotes.append(
            f'<div class="quote">{cat_html}<div class="quote-q">{e(question)}</div>'
            f'<div class="quote-a">&ldquo;{e(answer)}&rdquo;</div></div>')
        if len(quotes) == 3:
            break
    if not quotes:
        return ""
    return ("<p>The reading above comes from what you actually said. These moments "
            "carried the most weight.</p>" + "".join(quotes))


def _plan_lines(narrative) -> tuple[list[str], list[str]]:
    """The narrative's 3+3 plan as (confirm lines, solve lines).

    The free tier's plan is "3 lines to confirm/isolate, 3 lines to solve", and
    generator.py applies that cap carefully -- to the flattened LINES, because
    one intervention can carry five steps. Reading the plan back off the
    narrative keeps ONE source of truth for it. The document used to render
    insights["priority_actions"][:5] instead: a second, independent rendering
    of the same product rule, off the raw pipeline output, which could and did
    disagree with the plan the prose beside it described.
    """
    facts = _facts(narrative, "priority_actions")

    def lines(key: str) -> list[str]:
        out: list[str] = []
        for entry in (facts.get(key) or []):
            if not isinstance(entry, Mapping):
                continue
            for step in (entry.get("next_actions") or []):
                text = str(step).strip()
                if text:
                    out.append(text)
        return out

    return lines("confirm_actions"), lines("solve_actions")


def _answer_derived(narrative) -> frozenset[str]:
    """The plan lines written from this founder's own answers.

    A line with no reviewed library row behind it was authored for this session
    -- by the recommendation gap-filler or the action-plan balancer -- and the
    generator marks its group `from_your_answers`.

    Those are the lines a founder recognises. The engine ranks every line by
    the rank of the root cause it serves, which is right for CAUSES and wrong
    for this page: the curated library covers the top-ranked causes, so the
    authored lines serve the lower-ranked ones and sort underneath. Live that
    put "Fix three daily anchors" and "Protect the first hour from messages" in
    round one, and "stop writing new spec versions until five owners have used
    the current one", "assign compliance to a named person by Friday" and "zero
    hours on the financial model until ten shop visits" in round two, under
    "Once those come back".

    An older report whose snapshot predates the flag marks nothing, and keeps
    the order it already had rather than being reshuffled on a guess.
    """
    facts = _facts(narrative, "priority_actions")
    out: set[str] = set()
    for key in ("confirm_actions", "solve_actions"):
        for entry in (facts.get(key) or []):
            if not isinstance(entry, Mapping) or not entry.get("from_your_answers"):
                continue
            for step in (entry.get("next_actions") or []):
                if (text := str(step).strip()):
                    out.add(text)
    return frozenset(out)


def _action_rows(items: Sequence[str], start: int, impact: str, tag_class: str) -> str:
    return "".join(
        f'<div class="action"><span class="action-num">{i}</span>'
        f'<div class="action-body"><div class="action-text">{e(text)}</div>'
        f'<div class="action-meta">'
        f'<span class="tag {tag_class}">{impact}</span></div></div></div>'
        for i, text in enumerate(items, start=start)
    )


#: How many lines get the numbered, full-weight treatment.
STEPS_SHOWN = 3

#: Of those, how many are drawn from the confirm half. The remainder comes from
#: the solve half, so a founder always leaves with at least one line that
#: CHANGES something rather than three that only measure. When one half is
#: empty this degrades to taking all three from whichever half has lines --
#: which is today's reality while ACTION_PLAN_BALANCE_LLM is off and the
#: library produces confirm lines only.
_CONFIRM_IN_STEPS = 2


def _specific_first(lines: Sequence[str], specific: frozenset[str]) -> list[str]:
    """Answer-derived lines ahead of library ones, order preserved within each.

    Stable on purpose: this only lifts the lines that came from the founder's
    own answers above the curated ones. It does not re-rank either group, so
    the engine's priority ordering still decides everything else.
    """
    if not specific:
        return list(lines)
    return ([l for l in lines if l in specific]
            + [l for l in lines if l not in specific])


def _three_steps(
    confirm: Sequence[str], solve: Sequence[str],
    specific: frozenset[str] = frozenset(),
) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """Split the plan into the three numbered steps and the follow-on lines.

    Viraj's 26 Aug review of the report structure asked for "3 clear steps,
    1 2 3". The framework doc's s6 still defines the free tier as 3 confirm +
    3 solve, so both hold: three steps carry the page, and the rest become the
    "once those come back" list underneath rather than being dropped.

    Returns (headline, rest) as (line, kind) pairs where kind is Confirm/Solve.
    """
    confirm = _specific_first(confirm, specific)
    solve = _specific_first(solve, specific)
    tagged = [(line, "Confirm") for line in confirm] + [(line, "Solve") for line in solve]
    if not tagged:
        return [], []

    picked: list[tuple[str, str]] = []
    picked += [(line, "Confirm") for line in confirm[:_CONFIRM_IN_STEPS]]
    picked += [(line, "Solve") for line in solve[:STEPS_SHOWN - len(picked)]]
    # One half empty -- top up from whatever is left rather than showing two.
    if len(picked) < STEPS_SHOWN:
        picked += [p for p in tagged if p not in picked][:STEPS_SHOWN - len(picked)]

    rest = [p for p in tagged if p not in picked]
    return picked[:STEPS_SHOWN], rest


def _step_rows(steps: Sequence[tuple[str, str]]) -> str:
    """The numbered steps, badged Confirm/Solve -- but only when both exist.

    The badge earns its place by DISTINGUISHING two kinds of step. When the
    engine produced only confirm-type actions, which is the normal case while
    every root cause is still unconfirmed, every row carried an identical
    CONFIRM tag directly under a heading that already says to confirm first.
    It told the founder nothing, and it read as a claim about steps that
    plainly were not tests -- "run weekly 1:1s", "send a team survey" -- which
    is how it was reported.

    So: badge them when there is a distinction to draw, and drop the column
    when there is not.
    """
    kinds = {kind for _t, kind in steps}
    show_badge = len(kinds) > 1
    return "".join(
        f'<div class="action"><span class="action-num">{i}</span>'
        f'<div class="action-body"><div class="action-text">{e(text)}</div>'
        + (f'<div class="action-meta"><span class="tag '
           f'{"tag-high" if kind == "Confirm" else "tag-med"}">{e(kind)}</span>'
           f'</div>' if show_badge else "")
        + '</div></div>'
        for i, (text, kind) in enumerate(steps, start=1)
    )


def _actions(narrative, actions: Sequence[Mapping[str, Any]]) -> str:
    """Priority actions, preferring the narrative's capped 3+3 plan.

    Falls back to the raw pipeline actions only when the narrative carries no
    plan at all (an older report whose snapshot predates the section), so a
    report that has one never shows a different list beside the prose
    describing it.
    """
    confirm, solve = _plan_lines(narrative)
    if confirm or solve:
        headline, rest = _three_steps(confirm, solve, _answer_derived(narrative))
        parts = [_step_rows(headline)]
        if rest:
            rows = "".join(f"<li>{e(line)}</li>" for line, _kind in rest)
            parts.append(
                '<div class="then"><p class="action-group">Once those come back:</p>'
                f'<ol class="then-list">{rows}</ol></div>')
        return "".join(parts)

    if not actions:
        return ""
    rows: list[str] = []
    for i, a in enumerate(actions[:5], start=1):
        text = str(a.get("action") or "").strip()
        if not text:
            continue
        priority = _num(a.get("priority"), default=i)
        impact = "High impact" if priority <= 2 else "Medium impact"
        tag_class = "tag-high" if priority <= 2 else "tag-med"
        # The label, never the intervention_id.
        label = str(a.get("intervention_label") or "").strip()
        link = (f'<span class="tag tag-link">Addresses &middot; {e(label)}</span>'
                if label else "")
        rows.append(
            f'<div class="action"><span class="action-num">{i}</span>'
            f'<div class="action-body"><div class="action-text">{e(text)}</div>'
            f'<div class="action-meta">'
            f'<span class="tag {tag_class}">{impact}</span>{link}</div></div></div>')
    return "".join(rows)


# Two weeks, in the two moves a fortnight actually has: do the thing, then read
# what came back. Deliberately not a month and emphatically not a quarter -- a
# 90-day plan handed to a founder at the ideation stage is built on assumptions
# the first week is supposed to test, and by week three it is describing a
# business that may not exist. Two weeks is close enough that the founder can
# still picture it, and short enough that the report stays honest about how
# little it can know past the next test.
_ROAD_STAGES = (
    ("Week 1", "First moves"),
    ("Week 2", "See what comes back"),
)


def _roadmap(steps: Sequence[str], stats: Sequence[tuple[str, str]]) -> str:
    """The plan, spread across the fortnight, with the count of what is in it.

    EVERY step given here is scheduled. This used to divide `min(len(steps), 6)`
    by the stage count and then slice the FULL list by the result, so a plan of
    ten put six on the page and dropped four without saying so -- and the stat
    beside the cards was counted from a different list again, which is how a
    founder got one action per week under a heading reading "6 Actions to start
    in the next two weeks". A number next to a plan has to be the number of
    things in that plan.
    """
    if not steps:
        return ""
    per = max(1, -(-len(steps) // len(_ROAD_STAGES)))
    cards: list[str] = []
    for idx, (when, title) in enumerate(_ROAD_STAGES):
        chunk = list(steps)[idx * per:(idx + 1) * per]
        if not chunk:
            continue
        items = "".join(f"<li>{e(s)}</li>" for s in chunk)
        cards.append(
            f'<div class="road-card"><span class="road-when">{e(when)}</span>'
            f'<h3>{e(title)}</h3><ul class="road-list">{items}</ul></div>')
    if not cards:
        return ""
    strip = "".join(
        f'<div class="stat"><span class="stat-num">{e(num)}</span>'
        f'<span class="stat-label">{e(label)}</span></div>'
        for num, label in stats
    ) if stats else ""
    return ("<p>Two weeks, one question to answer. Everything here serves it.</p>"
            f'<div class="road">{"".join(cards)}</div>'
            + (f'<div class="stats">{strip}</div>' if strip else ""))


# --- generic narrative rendering ---------------------------------------------

#: Keys INSIDE a fact dict that name an engine row rather than tell the founder
#: anything. `code` is the archetype's catalog id, and it was printed to the
#: founder as "Code: ARCH-005 · Name: Systems Architect" -- the same mistake
#: _root_cause already refuses to make with INT-9: a founder has no use for it,
#: and showing one is the report admitting it was written for the engine.
_INTERNAL_NESTED_FACT_KEYS = frozenset({"code"})


def _fact_value(value: Any) -> str:
    """One fact's value as readable HTML.

    Facts are engine-owned and open-ended -- a string, a list of answers, or a
    small dict like the archetype. Rendering them generically is what lets a
    dimension the founder only answered last week appear without this module
    knowing its name.
    """
    if isinstance(value, Mapping):
        parts = [f"{e(str(k).replace('_', ' ').title())}: {e(v)}"
                 for k, v in value.items()
                 if str(k).lower() not in _INTERNAL_NESTED_FACT_KEYS
                 and not isinstance(v, (list, dict)) and v not in (None, "", True, False)]
        return " &middot; ".join(parts)
    if isinstance(value, (list, tuple)):
        items = [e(v) for v in value if isinstance(v, (str, int, float)) and str(v).strip()]
        if not items:
            return ""
        return '<ul class="fact-list">' + "".join(f"<li>{v}</li>" for v in items) + "</ul>"
    return e(value)


def _asked_for(facts: Mapping[str, Any], key: str) -> list[str]:
    """The questions behind this fact's answers, index-aligned with them.

    A list, not one string. A dimension holds up to three answers and they come
    from DIFFERENT questions -- Decision Style held "Steering alone" and
    "Hiring for the Chakan plant in 2023", which answer two unrelated things.
    One question printed above both would explain the first and misattribute
    the second.
    """
    asked = (facts or {}).get("_questions")
    if not isinstance(asked, dict):
        return []
    questions = asked.get(key)
    if isinstance(questions, str):
        return [questions.strip()]
    if isinstance(questions, (list, tuple)):
        return [q.strip() if isinstance(q, str) else "" for q in questions]
    return []


def _read_for(facts: Mapping[str, Any], key: str) -> str:
    """The one-line read for this dimension, or "" when there is not one.

    Absent is the ordinary case, not an error: a dimension whose answers name a
    moment without describing it has no read, and the generator drops that card
    entirely rather than rendering a heading over a fragment.
    """
    reads = (facts or {}).get("_reads")
    if not isinstance(reads, dict):
        return ""
    line = reads.get(key)
    return line.strip() if isinstance(line, str) else ""


#: One card's evidence quote. Long enough to be a real line of the founder's
#: own, short enough that a dozen cards still read as a report.
_EVIDENCE_QUOTE_CHARS = 180


def _evidence_quote(value: Any) -> str:
    """The founder's own words under a read -- one quote, not the transcript.

    A dimension holds up to three answers to three different questions, and
    printing every one of them with its question above it turned Founder DNA
    into a transcript of the session the founder had just finished: a page of
    "we asked X, you said Y", which they already knew, instead of a page that
    told them something.

    The read above the quote is the report's reading of the dimension. This is
    the one line they can check it against -- and checking takes a quote, not
    the record.

    The longest answer is the quote. The short ones in a dimension are the bare
    replies -- "The bridge", "Monday", "Steering alone" -- that mean nothing
    without the question printed over them, and the long one is where the
    founder said why. Returns "" when there is nothing quotable, so the caller
    can fall back to the paired rendering rather than show a read with no
    evidence under it.
    """
    values = value if isinstance(value, (list, tuple)) else [value]
    answers = [" ".join(str(v).split()) for v in values
               if isinstance(v, (str, int, float)) and str(v).strip()]
    if not answers:
        return ""
    quote = trim_at_sentence(max(answers, key=len), _EVIDENCE_QUOTE_CHARS)
    return (f'<div class="fact-evidence">'
            f'<span class="fact-evidence-k">In your words</span>'
            f'<p class="fact-quote">&ldquo;{e(quote)}&rdquo;</p></div>')


def _asked_and_answered(value: Any, questions: Sequence[str]) -> str:
    """Answers paired with the question each one actually answers.

    Falls back to plain rendering when the shapes do not line up -- a stored
    report from before questions were carried, or a dimension whose lists
    somehow differ in length. A card that shows the answers alone is the old
    behaviour; one that pairs them wrongly is worse than either.
    """
    if not isinstance(value, (list, tuple)):
        return ""
    answers = [str(v).strip() for v in value
               if isinstance(v, (str, int, float)) and str(v).strip()]
    if not answers or len(questions) < len(answers):
        return ""
    # ONE child element per <li>, not two.
    #
    # `.fact-list li` is a two-column grid -- a 14px bullet column and the
    # content column -- and `::before` draws the dot into the first. An <li>
    # with the question and the answer as separate children puts a third item
    # in a two-column grid, so the answer lands back in the 14px column and
    # renders one character per line. It did exactly that.
    items = []
    for answer, question in zip(answers, questions):
        asked = (f'<div class="fact-q">{e(question)}</div>' if question else "")
        items.append(f'<li><div class="fact-qa">{asked}'
                     f'<div class="fact-a">{e(answer)}</div></div></li>')
    return '<ul class="fact-list qa">' + "".join(items) + "</ul>"


def _facts_html(facts: Mapping[str, Any], skip: Sequence[str] = ()) -> str:
    """Founder-facing facts as labelled rows. Internal keys are already stripped
    upstream by generator._founder_facts; this only shapes what is left."""
    rows: list[str] = []
    for key, value in (facts or {}).items():
        # A bool is an internal switch, never founder-facing prose. Without this
        # the CTA section's own flag rendered as a labelled row reading
        # "Cta / True" on the last page of the live PDF -- `True` is not caught
        # by the empty-value check below, and bool is a subclass of int so it
        # would otherwise fall through to the number formatting.
        if isinstance(value, bool):
            continue
        # An underscore prefix already means "for the machinery, not the
        # founder" everywhere else that reads facts -- the generator's own
        # bookkeeping keys use it and the frontend's factList() skips them. The
        # document is the third reader and used to be the one that printed
        # them: `_summaries`, the card previews, would arrive here as a row
        # labelled " Summaries" holding a dict of every dimension again.
        if str(key).startswith("_"):
            continue
        if key in skip or value in (None, "", [], {}):
            continue
        rendered = _fact_value(value)
        if not rendered:
            continue
        label = fact_label(key)
        # An empty label means the key is machinery with no founder-facing
        # caption at all (intervention ids, for one) -- skipped rather than
        # printed under a title-cased version of its own name.
        if not label:
            continue
        # THE QUESTION, WHERE THERE IS ONE. A Founder DNA card is the founder's
        # own answer, and these questions ask for a specific moment -- so the
        # answers are specific moments. A live report's FOCUS ATTENTION card
        # read "Monday."; CORE MOTIVATION read "The bridge"; EMOTIONAL
        # INTELLIGENCE read "Our Halol plant head, Ramesh, 2022." Every one is
        # a true answer, and none of them means anything under a heading alone.
        #
        # Read out of the same facts mapping rather than passed in, because the
        # generator files it beside the dimension it belongs to and this loop
        # already has the key to look it up with.
        questions = _asked_for(facts, key)
        paired = _asked_and_answered(value, questions) if questions else ""
        body = paired or rendered
        # THE READ LEADS THE CARD when there is one -- it is what the heading
        # promises. The founder's own words stay underneath as the evidence
        # they can check it against, which is the only reason a read is safe to
        # print at all: nothing is asserted that the reader cannot audit one
        # line down.
        read = _read_for(facts, key)
        if read:
            # ONE QUOTE, NOT THE Q&A. The question/answer pairing below exists
            # for cards with no read, where a bare answer needs the question to
            # mean anything. Where there IS a read, the read carries the
            # meaning and repeating the whole exchange under it is what made
            # this section a transcript.
            body = (f'<p class="fact-read">{e(read)}</p>'
                    + (_evidence_quote(value)
                       or f'<div class="fact-evidence">'
                          f'<span class="fact-evidence-k">In your words</span>'
                          f'{body}</div>'))
        rows.append(f'<div class="fact"><span class="fact-k">{e(label)}</span>'
                    f'<div class="fact-v">{body}</div></div>')
    note = _unread_note(facts)
    if not rows:
        # The note still belongs here when EVERY dimension was dropped: an
        # empty Founder DNA section with no explanation is the worst version
        # of this, not the mildest.
        return note
    return f'<div class="facts">{"".join(rows)}</div>{note}'


def _unread_note(facts: Mapping[str, Any]) -> str:
    """Say that some of the founder's answers have no card, and why.

    A dimension whose answers name a moment without describing it gets no card:
    a heading reading EMOTIONAL INTELLIGENCE over "Our Halol plant head,
    Ramesh, 2022" promises a reading its content cannot keep, and dropping it is
    the right call (see generator._slots_and_facts).

    What was wrong is that we dropped them in silence. A founder answers
    fourteen dimensions and sees nine cards; with nothing said, that reads as
    the report having lost their answers rather than as a judgement we made on
    purpose. Same rule as _unpopulated_note one section down: name the
    omission, say it was deliberate.

    Worded without blame. Their answers were true and often specific -- what
    they lacked was enough ABOUT them for a reading we would stand behind, and
    that distinction is the honest one to draw.
    """
    try:
        count = int(facts.get("_unread_dimensions") or 0)
    except (TypeError, ValueError):
        return ""
    if count < 1:
        return ""
    thing = "answer" if count == 1 else "answers"
    has = "has" if count == 1 else "have"
    return (
        f'<p class="footnote">{count} more of your {thing} {has} no card here. '
        'Those named something without saying enough about it for a reading we '
        'would stand behind, and Ally leaves a card out rather than putting a '
        'guess under a heading.</p>'
    )


def _callout(narrative, key: str) -> str:
    """A lead-in section, rendered above the numbered body and above every
    number.

    These are the sections a founder must read BEFORE the business content, and
    the variant machinery exists to put them there: DISTRESS leads with
    acknowledgement + support_recommendation, LOW_CONFIDENCE opens with the
    hedge, and the wellbeing note is deliberately placed above section 01. None
    of them were rendered by this document at all -- a founder in distress was
    led with a business-health ring and a root-cause verdict, which is the exact
    thing the distress variant exists to prevent.
    """
    sec = _section(narrative, key)
    if sec is None or not sec.prose:
        return ""
    return f'<div class="care"><h3>{e(sec.heading)}</h3>{_paras(sec.prose)}</div>'


#: Sections rendered as un-numbered callouts ABOVE the numbered body, in the
#: order the narrative put them. Everything else becomes a numbered block.
#:
#: psychological_note deliberately is NOT here. The approved report structure
#: (Viraj, 26 Aug) numbers it and places it after Founder DNA, so it reads as
#: part of the report rather than as a preamble. It keeps its early position
#: because the narrative's own section order puts it there -- this module does
#: not reorder sections, it only decides numbered vs callout.
#:
#: The DISTRESS lead-ins stay callouts: acknowledgement and
#: support_recommendation exist precisely to reach a founder BEFORE any
#: business content or numbering, and `wellbeing_first` still drops the health
#: ring for them.
_LEAD_SECTIONS = ("acknowledgement", "support_recommendation", "hedge")

#: Blocks whose CONTENT comes from `insights` rather than from narrator prose,
#: paired with the heading to use when the narrative has no section to host
#: them. narrative_snapshot is cached per report forever, so reports generated
#: before a section existed carry a narrative that has never heard of it --
#: gating these purely on the narrative would silently strip the pillar bars,
#: the quotes and the two-week plan off every report written before those
#: sections shipped. The data is right there in insights; render it.
#:
#: problem_path is deliberately NOT in this list. Its absence is a real signal
#: rather than an old snapshot: NO_CLEAR_DIAGNOSIS omits it on purpose, and
#: rendering a root cause anyway -- which is what reading top_root_causes
#: straight off insights did -- told a founder whose diagnosis was inconclusive
#: exactly what was wrong with their company.
_ORPHAN_BLOCKS = (
    ("business_dna", "Where you stand"),
    ("supporting_evidence", "What we heard"),
    ("priority_actions", "Priority actions"),
    ("recommended_roadmap", "Your next 2 weeks"),
)

#: Facts already spoken by a section's own visual treatment, so rendering them
#: again as label/value rows would just repeat the block above them.
_FACTS_SKIP = {
    "business_dna": ("pillars", "overall_band"),
    "problem_path": ("root_causes", "stated_symptom", "symptom_probes"),
    "priority_actions": ("confirm_actions", "solve_actions", "intervention_ids"),
    "supporting_evidence": ("probes", "root_causes"),
    "recommended_roadmap": ("confirm_steps", "solve_steps"),
}


def _pillar_verdicts(pillars: Sequence[Mapping[str, Any]],
                     hedged: bool = False) -> str:
    """The per-pillar verdicts as a list, one card each.

    These used to arrive as narrator prose: six verdicts, each a name, a band
    and a paragraph of description, joined with spaces into a single block that
    ran most of a page. It was the densest thing in the report and the least
    readable, which is backwards -- this is the section founders come for.

    Structured here instead, from the same facts the narrator was handed, so
    each pillar gets its own row and the band is a chip rather than a phrase
    buried mid-sentence. Concerns lead, because they are what to act on.
    """
    ranked = [p for p in pillars if p.get("band")]
    if not ranked:
        return ""
    order = {"Critical Gap": 0, "Needs Attention": 1, "Developing": 2, "Strong": 3}
    ranked.sort(key=lambda p: order.get(str(p.get("band")), 9))
    items = []
    for p in ranked:
        band = str(p.get("band") or "")
        tone = {"Critical Gap": "t-critical", "Needs Attention": "t-critical",
                "Developing": "t-watch"}.get(band, "t-ok")
        name = str(p.get("pillar_name") or "Pillar")
        note = _coverage_note(p)
        desc = str(p.get("band_description") or "").strip()
        items.append(
            f'<li class="verdict {tone}">'
            f'<div class="verdict-head"><span class="verdict-name">{e(name)}</span>'
            f'<span class="verdict-band">{e(band_words(band))}</span></div>'
            + (f'<span class="verdict-scope">{e(note)}</span>' if note else "")
            # Labelled as what it IS. `readiness_pillars.score_bands`
            # descriptions are catalogue text written before any founder
            # existed -- one paragraph per band per pillar, identical for
            # everyone who lands in that band. Printed bare, directly under
            # this founder's name and band, they read as findings ABOUT them,
            # and they are routinely false: a solo founder was told
            # "Co-founder conflict may be present", and a founder who had
            # just recited his exact per-order margins was told he "does not
            # know their unit economics ... if they have revenue, it is
            # accidental not engineered".
            #
            # The fix is not to edit 24 catalogue paragraphs into hedged
            # prose -- it is to stop presenting general text as a personal
            # verdict. The reader can weigh "businesses in this band usually
            # look like X" against their own situation; they cannot weigh a
            # sentence that claims to be about them.
            + _band_bullets(desc)
            + '</li>'
        )
    # Say it where the verdicts are, not only at the top of the report. A
    # caveat eleven pages earlier does not travel with a founder who opens the
    # PDF at the pillar they were worried about.
    lede = ('<p class="verdict-provisional">These come from a session with too '
            'few answers for us to be sure. Read them as a first look to check '
            'against, not a final score.</p>'
            if hedged else "")
    return f'{lede}<ul class="verdicts">{"".join(items)}</ul>'


def _section_body(key: str, narrative, ctx: Mapping[str, Any]) -> str:
    """The body of one numbered section: its prose, plus whatever visual
    treatment that section has.

    Driven by the narrative's OWN section list, which is what makes the variant
    rules real on the page. Previously this document consulted exactly three
    narrative keys and derived everything else straight from `insights`, so:
    every other section the generator wrote (the evidence trail, the sequencing,
    why those steps, areas to monitor, the CTA, and the founder's DNA facts) was
    silently dropped from the page, the share link and the PDF; and the root
    cause rendered even on variants that deliberately omit it, because the raw
    insights still carried one.
    """
    sec = _section(narrative, key)
    prose = _paras(sec.prose) if sec is not None and sec.prose else ""
    facts = (sec.facts or {}) if sec is not None else {}
    extra = ""

    if key == "psychological_note":
        # Numbered now (see _LEAD_SECTIONS) but it keeps the `care` treatment:
        # this is the one section that must not read like another business
        # block, and test_wellbeing_note_precedes_every_score pins that it
        # still lands ahead of any score. The heading is drawn by _block, so
        # only the prose is wrapped here.
        return f'<div class="care">{prose}</div>' if prose else ""
    if key == "business_dna":
        bdna = _facts(narrative, "business_dna")
        extra = (_standing(ctx["pillars"], ctx["bands"])
                 + _pillar_verdicts(bdna.get("pillars") or [],
                                    hedged=bool(ctx.get("hedged")))
                 + _high_low(ctx["categories"],
                             _facts(narrative, "areas_to_monitor").get("categories") or ())
                 + _working(bdna.get("strength_evidence") or []))
    elif key == "problem_path":
        # The narrative's prose is rendered INSIDE _root_cause (it leads the
        # trail), so it must not be prepended here too. When there is no cause
        # to build the finding from, _root_cause yields nothing and the prose
        # would go with it -- fall back to the prose alone rather than dropping
        # a section the narrator actually wrote.
        return _root_cause(narrative, ctx["causes"], ctx["categories"], ctx["pillars"]) or prose
    elif key == "supporting_evidence":
        extra = _heard(ctx["symptoms"])
    elif key == "priority_actions":
        extra = _actions(narrative, ctx["actions"])
    elif key == "recommended_roadmap":
        extra = _roadmap(ctx["steps"], ctx["stats"])

    body = prose + extra + _facts_html(facts, skip=_FACTS_SKIP.get(key, ()))
    return body


# --- the document ------------------------------------------------------------

def _unpopulated_note(narrative) -> str:
    """Name any section this report did not get, rather than silently omitting it.

    The generator already decides to leave a section out when it has nothing
    real to put there -- expected_impact is the usual one -- and records which.
    The React fallback view printed that list; this document, which is what a
    founder actually reads on screen and in the PDF, did not. So the honesty was
    written and then not delivered to anybody.

    Worded as a deliberate omission, because that is what it is: a founder who
    sees a section named and empty should understand we chose not to invent it,
    not wonder whether their report failed halfway.
    """
    names = tuple(getattr(narrative, "unpopulated_sections", ()) or ())
    if not names:
        return ""
    readable = ", ".join(n.replace("_", " ") for n in names)
    return (
        '<p class="footnote">Not included in this report: '
        f'{e(readable)}. Ally leaves a section out when it does not have enough '
        'to say something true there, rather than filling it in.</p>'
    )


def build_report_document(
    narrative,
    insights: Mapping[str, Any] | None,
    *,
    founder_name: str | None = None,
    generated_at: datetime | None = None,
    for_print: bool = False,
    with_actions: bool = True,
) -> str:
    """The founder's report as one complete HTML document.

    `for_print` is the ONLY branch between the founder's screen and their PDF,
    and it does nothing but drop the two buttons and add paged-media rules --
    see document_style.PRINT_ONLY. Everything else is the same bytes, which is
    what makes "the PDF looks like the screen" a property of the code rather
    than a promise somebody has to keep.

    `with_actions` is separate and orthogonal: it exists for the PUBLIC shared
    view, where Download and Share are controls the visitor cannot use (both hit
    endpoints that require the founder's own session). It does not touch layout,
    so the parity invariant above is unaffected -- printing still implies no
    actions, and the test that pins screen-vs-print compares the default.

    Renders whatever the report actually has: every section returns "" when its
    data is missing, so a thin report degrades to a shorter document instead of
    a broken one. A founder always gets a report.

    Section ORDER and section PRESENCE both come from the narrative, not from
    this module. That is what makes the report variants real for the founder
    rather than only for the API: DISTRESS leads with the acknowledgement and
    drops the hero ring, LOW_CONFIDENCE opens with the hedge, and
    NO_CLEAR_DIAGNOSIS states no root cause because the generator wrote no
    problem_path section for it to state.
    """
    data: Mapping[str, Any] = insights or {}
    health = data.get("business_health_score") or {}
    pillars = health.get("pillars") or []
    categories = (data.get("business_health") or {}).get("categories") or []
    causes = data.get("top_root_causes") or []
    actions = data.get("priority_actions") or []
    symptoms = data.get("key_symptoms") or []
    steps = [s for s in (data.get("next_steps") or []) if str(s).strip()]

    name = _first_name(founder_name)
    when = (generated_at or datetime.now()).strftime("%b %Y")
    flagged = sum(1 for c in categories if c.get("is_flagged"))

    keys = [s.key for s in getattr(narrative, "sections", ()) if getattr(s, "key", None)]
    has_root_cause = "problem_path" in keys
    wellbeing_first = "acknowledgement" in keys or "support_recommendation" in keys
    # The narrator wrote the certainty caveat, so the rest of the page has to
    # agree with it. It opens "we did not gather enough signal this session to
    # be confident ... a provisional draft, not a settled diagnosis" -- and the
    # page then handed out three Critical Gap verdicts and four Strong ratings
    # in the same typeface it would use for a full session. A reader cannot act
    # on both statements, so one of them is noise; this makes the bands carry
    # the caveat the top of the page already made.
    hedged = "hedge" in keys

    # ONE LIST BEHIND THE PLAN, THE WEEKS AND THE COUNT.
    #
    # The two-week cards were built from insights["next_steps"] while the count
    # beside them was taken from the narrative's 3+3 plan -- two independent
    # lists, printed touching each other, free to disagree. Live they did:
    # "Week 1: one action, Week 2: one action", under "6 / Actions to start in
    # the next two weeks".
    #
    # The plan is the plan. The weeks schedule it (the stage headings already
    # say so -- "First moves", then "See what comes back", which is the same
    # split priority_actions makes with "Once those come back"), and the count
    # counts it. next_steps stays as the fallback for a report whose snapshot
    # predates the plan, so an older report keeps its roadmap rather than
    # losing the section.
    confirm_lines, solve_lines = _plan_lines(narrative)
    # Same order the numbered steps use, so Week 1 holds the same three lines
    # the page just called the first moves.
    _specific = _answer_derived(narrative)
    scheduled = (_specific_first(confirm_lines, _specific)
                 + _specific_first(solve_lines, _specific)) or steps

    stats: list[tuple[str, str]] = []
    if scheduled:
        stats.append((str(len(scheduled)),
                      "Actions to start in the next two weeks"))
    if flagged:
        stats.append((str(flagged), "Dimensions needing attention"))

    ctx = {
        "pillars": pillars, "categories": categories, "causes": causes,
        "hedged": hedged,
        "actions": actions, "symptoms": symptoms, "steps": scheduled, "stats": stats,
        "bands": _pillar_bands(narrative),
    }

    lead = "".join(_callout(narrative, k) for k in keys if k in _LEAD_SECTIONS)

    blocks: list[str] = []
    number = 0
    for key in keys:
        if key in _LEAD_SECTIONS:
            continue
        section_body = _section_body(key, narrative, ctx)
        if not section_body:
            continue
        number += 1
        sec = _section(narrative, key)
        heading = (sec.heading if sec is not None and sec.heading else key.replace("_", " ").title())
        blocks.append(_block(f"{number:02d}", heading, section_body))

    # Insight-derived blocks the narrative had no section for -- see
    # _ORPHAN_BLOCKS. Appended after the narrated ones, in a fixed order.
    for key, heading in _ORPHAN_BLOCKS:
        if key in keys:
            continue
        section_body = _section_body(key, narrative, ctx)
        if not section_body:
            continue
        number += 1
        blocks.append(_block(f"{number:02d}", heading, section_body))

    body = "".join([
        _hero(name, health, categories, pillars, when,
              with_actions and not for_print,
              has_root_cause=has_root_cause, wellbeing_first=wellbeing_first),
        lead,
        "".join(blocks),
        # Was "Come back and re-run the clarity check once these actions are
        # done". There is one diagnosis per account on every plan, so the report
        # was inviting founders to do the one thing the product refuses -- and
        # then they arrive at support asking why they cannot. Re-running at a
        # stage change is intended but unbuilt; until it exists, the closing
        # line points at the surfaces that DO keep moving.
        '<div class="close"><div><h3>This report is yours to keep.</h3>'
        # "Work through the actions above in Next steps" on a report that has
        # NEITHER. A no-root-cause report carries no priority actions and no
        # roadmap -- the correct outcome for a founder with nothing broken --
        # and it still closed by pointing at a section that was not on the
        # page. Pointing at nothing is the same failure as inventing a finding,
        # just quieter.
        + ('<p>Work through the actions above in Next steps &mdash; that is where '
           'this picture actually moves. Ally knows what is in this report, so you '
           'can talk any of it through whenever you want.</p></div>'
           if actions else
           '<p>There are no actions to work through this time, and that is the '
           'finding rather than an omission. Ally knows what is in this report, '
           'so you can talk any of it through whenever you want.</p></div>')
        + ('<button class="btn btn-dark" data-report-action="download">Download PDF</button>'
           if (with_actions and not for_print) else "")
        + '</div>',
        _unpopulated_note(narrative),
        f'<p class="footnote">Generated from your diagnosis on '
        f'{e((generated_at or datetime.now()).strftime("%d %b %Y"))}. Bands reflect how '
        f'much evidence supported this read &mdash; not how well you are doing.</p>',
    ])

    style = font_face_css() + STYLE + (PRINT_ONLY if for_print else "")
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>Clarity report &middot; {e(name)}</title>'
        f'<style>{style}</style></head>'
        f'<body class="rp"><div class="shell">{body}</div></body></html>'
    )


def build_report_fragment(narrative, insights, **kwargs) -> str:
    """The same document without the html/head wrapper, for mounting inside the
    React shell. Same fragment the PDF is built from -- only the envelope
    differs, so the two cannot drift."""
    full = build_report_document(narrative, insights, **kwargs)
    start = full.index("<body")
    inner = full[full.index(">", start) + 1:full.rindex("</body>")]
    style = full[full.index("<style>"):full.index("</style>") + len("</style>")]
    return f'{style}<div class="rp">{inner}</div>'




