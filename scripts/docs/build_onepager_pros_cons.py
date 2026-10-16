"""Document 1 -- advantages and disadvantages of training our own model."""
from functools import partial
pt = 1.0  # points are reportlab's base unit
from reportlab.platypus import (BaseDocTemplate, Frame, PageBreak, PageTemplate,
                                Paragraph, Spacer)
from ally_theme import (CONTENT_W, MARGIN, PAGE_H, PAGE_W, badge_row, grid,
                        header_footer, styles)

s = styles()
YES, NO = "✓", "✗"

ADV = [
    (YES, "<b>More reliable output shape.</b> Our engines read JSON back from the model. "
          "A model trained on our own examples is more consistently correct about format "
          "than a general one. It would not be smarter -- it would be tidier.", "Big, and real"),
    (YES, "<b>It learns our house style.</b> Our diagnosis conventions, our wording, our "
          "categories. Repetitive patterns are exactly what training is good at.", "Medium"),
    (YES, "<b>Founders' data need not leave our servers</b> -- but only as far as the rest "
          "of our setup allows. If anything else in the chain still calls outside, the "
          "benefit shrinks.", "Medium"),
    (YES, "<b>We choose the version, and when it changes.</b> Today an outside company can "
          "retire a model, change how it behaves, or raise its price with little notice.", "Medium"),
    (YES, "<b>No outside speed limits.</b> Nobody else decides how fast we may run.", "Small"),
    (YES, "<b>The bill is the same every month.</b> Easier to plan than a usage bill.", "Small"),
    (NO,  "<b>Cheaper per question.</b> Only true above roughly 2,000 diagnoses a month. A "
          "GPU costs about $700 a month whether anyone uses it or not, and our whole bill "
          "is well under that.", "Not real<br/>at our size"),
    (NO,  "<b>Less dependence on OpenAI and Anthropic.</b> A real goal, but it only counts "
          "if we genuinely host it ourselves. Paying a company to train and host a model "
          "for us swaps one dependency for another -- and our chat already switches between "
          "three companies automatically.", "Partly already<br/>solved"),
]

DIS = [
    (NO, "<b>It would not fix the actual problem.</b> Our waste is duplicated prompts and "
         "calls we never needed. Training a model does nothing about either -- we would "
         "carry the same wasteful habits onto hardware rented by the hour. Fix the waste "
         "first, or we pay more to be wasteful.", "Severe"),
    (NO, "<b>Ally would get worse at its hardest job.</b> A model we can afford to run will "
         "not match Claude at picking the next question. It may be tidier, but it will not "
         "be wiser -- and wisdom is what that job needs.", "Severe"),
    (NO, "<b>We have nothing to teach it with.</b> Not one person has marked an answer right "
         "or wrong. We would only be teaching a smaller model to copy Claude, mistakes "
         "included.", "Severe"),
    (NO, "<b>We are far too small today.</b> Break-even is around 2,000 finished diagnoses "
         "a month.", "Severe"),
    (NO, "<b>One GPU is not enough.</b> If it fails, Ally stops. Proper backup means paying "
         "for a spare, which roughly doubles the cost and pushes break-even further away.", "Big"),
    (NO, "<b>It would go out of date at once.</b> Our question bank is about 7,200 questions "
         "and changes often. A trained model is frozen on the day we train it.", "Big"),
    (NO, "<b>The work never finishes.</b> Someone owns the GPU, the uptime, the patching, "
         "the testing and the retraining -- forever.", "Big"),
    (NO, "<b>One to two months of an engineer</b> not spent on the product.", "Big"),
    (NO, "<b>We could not prove it had not got worse.</b> We have no test set to check "
         "against.", "Big"),
    (NO, "<b>Costs go up first.</b> We would pay for the GPU and the outside models at the "
         "same time during the switch.", "Medium"),
    (NO, "<b>It raises a privacy question.</b> Training on founders' business information "
         "is a consent matter, not just a technical one.", "Medium"),
]

HEAD = [Paragraph("", s["cell_h"]), Paragraph("WHAT IT MEANS", s["cell_h"]),
        Paragraph("HOW BIG", s["cell_h"])]
COLS = [20 * pt, CONTENT_W - 20 * pt - 74 * pt, 74 * pt]


def rows(src):
    return [[Paragraph(m, s["mark"]), Paragraph(t, s["cell"]),
             Paragraph(h, s["size"])] for m, t, h in src]


story = [
    Paragraph("ALLY BY GOXL / ENGINEERING DECISION", s["eyebrow"]),
    Paragraph("Training Our Own Model: Should We?", s["title"]),
    Paragraph("We looked at whether Ally should stop paying OpenAI and Anthropic per question "
              "and instead train and run a model of our own. This page sets out what we would "
              "gain and what we would lose, in plain English, with how much each point "
              "actually matters. The companion document lists what to do instead.", s["lead"]),
    badge_row(s, [
        ("THE VERDICT", "Not yet. The sums do not work at our size, and it would not fix "
                        "what is actually costing us money."),
        ("WHAT TO DO NOW", "The cheap fixes first. See <b>What To Do Instead</b> -- "
                           "22 steps, in four tiers."),
    ]),
    Spacer(1, 12),
    Paragraph("1 / The good side", s["section"]),
    grid(rows(ADV), COLS, head=HEAD, mark_col=0, size_col=2),
    PageBreak(),
    Paragraph("2 / The bad side", s["section"]),
    grid(rows(DIS), COLS, head=HEAD, mark_col=0, size_col=2),
    Paragraph("<b>In short:</b> the honest advantages are real but small -- tidier output, our "
              "own data, our own release timing. The disadvantages are severe and immediate: "
              "it would not fix our actual waste, it would weaken the one judgement Ally sells, "
              "and we have no marked examples to train on. Revisit when we reach 2,000+ "
              "diagnoses a month, hold thousands of human-marked examples, and have a test set "
              "that can prove quality held.", s["note"]),
]

doc = BaseDocTemplate(
    "Ally_Own_Model_Advantages_Disadvantages.pdf", pagesize=(PAGE_W, PAGE_H),
    leftMargin=MARGIN, rightMargin=MARGIN, topMargin=49, bottomMargin=54,
    title="Ally - Training Our Own Model: Advantages and Disadvantages",
    author="GOXL / Ally",
)
frame = Frame(MARGIN, 54, CONTENT_W, PAGE_H - 49 - 54, id="body",
              leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
doc.addPageTemplates([PageTemplate(
    id="main", frames=[frame],
    onPage=partial(header_footer,
                   kicker="GOXL    ALLY — FOUNDER INTELLIGENCE COMPANION",
                   meta="ENGINEERING DECISION  /  OCT 2026",
                   footer="Advantages & Disadvantages · Training our own model"))])
doc.build(story)
print("built doc1")
