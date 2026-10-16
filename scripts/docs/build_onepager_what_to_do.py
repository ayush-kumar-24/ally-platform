"""Document 2 -- the 22 cheaper things to do instead, by tier."""
from functools import partial
from reportlab.platypus import (BaseDocTemplate, Frame, PageBreak, PageTemplate,
                                Paragraph, Spacer)
from ally_theme import (CONTENT_W, MARGIN, PAGE_H, PAGE_W, badge_row, grid,
                        header_footer, styles)

pt = 1.0
s = styles()

TIERS = [
    ("TIER 1 — FREE, AND CANNOT HURT QUALITY", [
        ("1", "Turn on prompt caching",
         "Nearly everything we send is the same text every time. Repeated text can be billed "
         "at about one tenth. <b>The biggest single saving available to us.</b>"),
        ("2", "Stop sending the whole question bank",
         "We send about 2,938 words-worth of text just to pick one question. Send only that "
         "stage's candidates. Cheaper and faster for the founder."),
        ("3", "Remember answers we already paid for",
         "The same answers in means the same archetype out. No reason to pay twice."),
        ("4", "Remember searches we already paid for",
         "Never pay to process the same piece of text twice."),
        ("5", "Fix calls that fail and retry",
         "We pay for those and get nothing back."),
        ("6", "Stop reserving more output room than we use",
         "We ask for far more space than the answer actually needs."),
    ]),
    ("TIER 2 — CHEAP, VERY LOW RISK", [
        ("7", "Put the small jobs on a cheaper model",
         "A one-line database change. Spotting distress does not need our best model. Daily "
         "quotes already run this way, so we know the mechanism works."),
        ("8", "Batch anything nobody is waiting for",
         "About half price. Background reports and overnight jobs qualify."),
        ("9", "Use plain rules where rules are enough",
         "Choosing two of forty pre-written dashboard lines needs no model at all."),
        ("10", "Ask several things in one call",
         "Consistency, distress and meaning could be one question instead of three."),
        ("11", "Turn the thinking effort down where quality holds",
         "Measure job by job, not all at once."),
        ("12", "Skip the call when we are already sure",
         "If our own rule-based engines agree, do not pay a model to confirm it."),
        ("13", "Use a smaller model for search",
         "Search quality barely changes."),
        ("14", "Enforce a budget per plan, and per diagnosis",
         "We already have the tables for this. We are simply not using them."),
    ]),
    ("TIER 3 — THE REAL ANSWER TO THE DEPENDENCY WORRY", [
        ("15", "Run our own search model",
         "Free models match paid ones here. It is a simple, mechanical job."),
        ("16", "Run our own voice transcription",
         "The free Whisper is the same model family OpenAI sells us. Same quality."),
        ("17", "Run an ordinary open model ourselves, with no training",
         "<b>The step everyone skips.</b> Take an open model as it comes, point one low-risk "
         "job at it, and that job stops depending on an outside company. No training, no "
         "marked data, no months of work. It also tells us what self-hosting really costs "
         "before we bet anything on it."),
        ("18", "Keep the three-company switchover tested",
         "Already built. It means no single company can take us down."),
    ]),
    ("TIER 4 — DO THESE WHATEVER ELSE WE DECIDE", [
        ("19", "Build a small test set",
         "20 to 30 cases where we know the right answer. Without this we cannot prove any "
         "change -- cheap or expensive -- did not quietly make Ally worse."),
        ("20", "Start collecting thumbs up / thumbs down now",
         "On a picked question or a report section. <b>This cannot be added later for the "
         "past.</b> Every month we wait is training material gone forever."),
        ("21", "Record every call properly",
         "Provider, model, which feature, tokens in and out, tokens served from cache, "
         "latency, retries, outcome and cost. Search and voice are recorded nowhere today, "
         "so every cost figure we have is too low."),
        ("22", "Never judge by cost alone",
         "Money cannot tell us whether a diagnosis was any good. Every cost number needs a "
         "quality number beside it, or we will optimise our way to a cheaper, worse product."),
    ]),
]

HEAD = [Paragraph("#", s["cell_h"]), Paragraph("WHAT TO DO", s["cell_h"]),
        Paragraph("WHY", s["cell_h"])]
NUM_W, DO_W = 20 * pt, 150 * pt
COLS = [NUM_W, DO_W, CONTENT_W - NUM_W - DO_W]

story = [
    Paragraph("ALLY BY GOXL / ENGINEERING DECISION", s["eyebrow"]),
    Paragraph("What To Do Instead", s["title"]),
    Paragraph("Twenty-two ways to cut what Ally spends on AI without training a model of our "
              "own. They are ordered by how safe they are, not by how clever: everything in "
              "Tier 1 is free and cannot affect quality. Work down the tiers. The companion "
              "document sets out the advantages and disadvantages of training our own model.",
              s["lead"]),
    badge_row(s, [
        ("START HERE", "Tier 1 and Tier 2. The bill drops sharply and quality cannot suffer."),
        ("DO REGARDLESS", "Tier 4. Without it we cannot tell cheaper from worse."),
    ]),
    Spacer(1, 11),
]

for i, (name, items) in enumerate(TIERS, start=1):
    if i == 3:                      # tiers 3 and 4 start a fresh page
        story.append(PageBreak())
    story.append(Paragraph("%d / %s" % (i, name), s["tier"]))
    rows = [[Paragraph("<b>%s</b>" % n, s["mark"]),
             Paragraph("<b>%s</b>" % w, s["cell_b"]),
             Paragraph(y, s["cell"])] for n, w, y in items]
    story.append(grid(rows, COLS, head=HEAD, mark_col=0, size_col=None))

story.append(Paragraph(
    "<b>Tier 3 is where to start if depending less on OpenAI and Anthropic is the real "
    "goal.</b> Search and voice are simple, swappable jobs, so we cut the dependency without "
    "touching the diagnosis engine -- which is where the quality risk actually lives. The "
    "reasoning is the last thing to move, not the first.", s["note"]))

doc = BaseDocTemplate(
    "Ally_Own_Model_What_To_Do_Instead.pdf", pagesize=(PAGE_W, PAGE_H),
    leftMargin=MARGIN, rightMargin=MARGIN, topMargin=49, bottomMargin=54,
    title="Ally - What To Do Instead: 22 steps in four tiers", author="GOXL / Ally",
)
frame = Frame(MARGIN, 54, CONTENT_W, PAGE_H - 49 - 54, id="body",
              leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
doc.addPageTemplates([PageTemplate(
    id="main", frames=[frame],
    onPage=partial(header_footer,
                   kicker="GOXL    ALLY — FOUNDER INTELLIGENCE COMPANION",
                   meta="ENGINEERING DECISION  /  OCT 2026",
                   footer="What To Do Instead · 22 steps in four tiers"))])
doc.build(story)
print("built doc2")
