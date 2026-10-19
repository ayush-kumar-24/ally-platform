# Findings from the Ideation test run — 16 Oct 2026

One full run on production: onboarding, Founder DNA (14 of 15 dimensions),
current problem, 20 diagnosis answers, clarity report generated.

The founder was a deliberately strong Ideation case: 47 customer interviews,
9 letters of intent, 3 paid deposits, co-founder agreement signed, no product
built. Answers were specific and consistent throughout, by design, so that
anything the engine got wrong would be the engine rather than the input.

## Status, 18 Oct 2026

Fixed and shipped: **B1, H2, H3, H4, H5, M6, M7, M8, M9, M10** (backend, each
with its own tests -- the three recommendations named below as the ones worth
keeping are pinned by a test) and **T11-T16** (the thinking page; this repo has
no frontend test runner, so those are verified by lint, a production build and
replaying the real endpoint payload, not by tests).

Two of the thinking-page items were real bugs rather than presentation:

- **T11** -- the Dimension Scan had been empty for every founder since it
  shipped. The endpoint returns a bare JSON array; the page looked for
  `{pillars: ...}` and silently got nothing, every time.
- **T14** -- "View Report", pressed before the report existed, landed on a
  screen offering "Start Founder Diagnosis" and one click back to the beginning
  of the diagnosis the founder had just finished.

Still open: a re-run of the Ideation diagnosis to see what the new headline root
cause is now that B1's lone half-answer no longer clears the floor. That re-run
has not happened, so nobody should assume what it will say.

Also waiting on infra, not code: `FOUNDER_DNA_READS_LLM` is off in production.
M7's read-led Founder DNA cards only render when a read exists, so until that
flag is on the section keeps its question-and-answer cards. The engine that
writes those reads is already deployed.

---

## What worked, and should not be broken while fixing the rest

- **The uncertainty framing is excellent and rare.** "You did not answer enough
  questions this time for us to be sure", "not tested yet", "a first read to
  check against, not a final answer". Most products in this space state a
  verdict. This one states its confidence.
- **Leaving a section out rather than padding it.** "Not included in this
  report: expected impact. Ally leaves a section out when it does not have
  enough to say something true there." That is a real quality decision.
- **"What we ruled out"** shows its reasoning instead of asserting a conclusion.
- **Three of the six recommendations are excellent** and clearly derived from
  what she actually said: stop writing spec versions until five owners have
  used the current one; assign compliance to a named person by Friday; zero
  hours on the financial model until ten shop visits.
- **The confused-founder path fired correctly.** She said she did not
  understand a question; the engine rewrote it in plain English rather than
  marking the answer poor. The rewrite was genuinely clearer.
- **Plain English throughout.** A non-technical reader would follow it.

---

## BLOCKER

### B1. The root cause contradicts the founder's own answers

The engine concluded the main thing in her way is **"Every Day Structured
Differently"**, with "Routine Equated With Rigidity" and "Deep Work Never
Scheduled" behind it.

She answered the opposite, three times, unprompted:

- *"Set aside, and it's the one system I actually keep. Monday morning is the
  week's shop visits booked. Friday afternoon is writing up what I learned.
  It's on paper on my wall."*
- *"Two days in September with one shop's six months of sales printed out,
  working out by hand whether you can derive a reorder point."* — that is a
  deep work block, described in detail.
- She answered **Yes** to "I execute consistently — systems vs mood-driven
  action" in the calibration step.

Meanwhile the thing she actually said was in her way, four separate times, was
avoidance of **one specific conversation**: going back to the pharmacy owner
who paid a deposit, empty-handed. Plus scope creep — four spec drafts, each
bigger than the last, none shown to a customer.

The engine had that material. It quoted the hour-tracking answer on page 10 as
a key moment. It still concluded "no daily routine".

**This is the finding that matters most.** A root cause that contradicts the
transcript will cost trust faster than anything cosmetic in this list.

Worth checking whether the root-cause candidates are being matched on
Founder Psychology *category* weakness rather than on the content of the
answers — the report says "Founder Psychology came back weakest", and the
three candidates are all Founder Psychology items. That would explain picking
a routine problem for a founder with a routine.

---

## HIGH

### H2. An unsupported claim about the founder's mental state

Page 5, under "Before the business — how you're doing":

> "Right now you are carrying more than you can hold. That might be exhaustion,
> real fear about this failing, feeling alone in it, or not being sure who you
> are outside this business."

Nothing in her answers supports this. She answered "I feel mentally clear and
in control: Yes", described a fortnightly mentor call, and a weekly routine she
keeps. The paragraph then hedges across four different guesses, which reads as
the engine not knowing either.

Telling a founder they are burning out when their answers did not say so is the
kind of error that ends a session. This section should not render without
evidence, in the same way the impact section correctly withheld itself.

### H3. The four pillars sum to 70%, not 100%

Page 6: Founder Readiness 25% + Strategic Clarity 10% + Product & Execution 15%
+ Market Clarity 20% = **70%**. Page 1 says "8 parts of your business and 4 main
areas"; page 7 names 3 parts. The numbers do not reconcile anywhere in the
document. Either two pillars failed to render or the weights are wrong.

### H4. Healthcare questions are asked before the question that should route them

She was asked, in this order:

1. "Who actually hands over the money, the patient, an employer, an insurer or
   the government?"
2. "How much would your buyer pay out of pocket, whether that is a patient, a
   clinic or an employer?"
3. "How will you ask patients for permission to use their health information?"
4. **"Is your business a medical device, a clinic, a pharmacy, a consultation
   service, or software used by any of those? The rules are different for each."**

Question 4 is the gate that exists precisely to route around 1-3. It is asked
last. Her payer — a shop owner — is not an option in question 1 at all.

The question bank has **44 questions that assume a care-delivery business**
(30 mention patients, 16 mention clinics or clinicians). None of them fit B2B
software sold to a retailer. This is the "industry questions assume one type of
business" problem, with a concrete case attached.

**The fix is ordering, not new content** — which is far smaller than it looked.

### H5. The report cites questions she rejected as evidence of strength

Page 7, under "what you said that is already working", quotes:

> "Who actually hands over the money, the patient, an employer, an insurer or
> the government?" — *"None of those — the pharmacy owner, out of his own
> pocket."*

Her answer was a rejection of the question's premise. Presenting it as proof of
Idea & Validation strength makes the report look like it is not reading its own
evidence.

---

## MEDIUM

### M6. Truncation breaks sentences and invents meaning

Page 2: **"A pattern worth naming: About six weeks ago, Arjun."**

That is the first six words of her blind-spot answer, cut mid-sentence and
presented as an insight. It reads as a bug, because it is one. Several other
fields end in "…" mid-clause.

Either summarise the answer or quote a clean span. Never cut on character count
alone.

### M7. The Founder DNA section is a transcript, not a report

Pages 2-5 mostly print the question we asked followed by her raw answer,
truncated. The reader already knows what they said. Fourteen dimensions of
question-and-answer with no interpretation is the longest part of the document
and carries the least.

In several places the question text is used as the field heading — "CORE
VALUES" is followed by the full question rather than a finding.

### M8. The two-week plan shows 1 action per week beside a count of 6

Page 11 lists 6 actions. Page 12 shows Week 1 with one action and Week 2 with
one action, next to a tile reading "6 Actions to start in the next two weeks".
Four actions are unscheduled.

### M9. Generic advice is ordered ahead of the specific insight

"Fix three daily anchors", "Protect the first hour from messages" are in round
one. The three recommendations that actually came from her answers are in
round two, "once those come back". The order is inverted — and the generic
three follow from the wrong root cause (B1).

### M10. "Every Day Structured Differently" appears five times

Pages 1, 8, 9, 10 and 12. The "not tested yet" caveat repeats about as often.
The honesty is right; the repetition reads as padding.

---

## The "Ally is thinking" page

### T11. `DIMENSION SCAN` renders as an empty titled box

A heading with nothing under it reads as broken rather than loading — and the
subtitle above it promises "cross-referencing against 10 business dimensions",
so the box that should list them is the blank one.

### T12. `HYPOTHESIS STREAM` is not a stream

It contains one static sentence: "Ally is working through your answers. This
usually takes under a minute." Either stream something real or rename it.

### T13. Two progress indicators that disagree

`REASONING DEPTH` is a bar at roughly 25% with no stated maximum, beside a
timeline showing 3 of 5 steps done.

### T14. Both buttons are live before the report exists — possible bug

"View Report" and "Continue Diagnosis" are both clickable while the timeline
still shows "Generating clarity report" as not done. **Test what View Report
does at that moment.** If the report is not ready, the button should not be.

### T15. Duplicated heading

Eyebrow reads "ALLY IS THINKING", title reads "Ally is thinking".

### T16. Roughly half the page is empty

Four short panels in the top two-thirds, nothing below.

---

## Suggested order of work

1. **B1** — the root cause. Everything else is cosmetic next to a diagnosis
   that contradicts the transcript.
2. **H2** — stop the wellbeing paragraph rendering without evidence.
3. **H4** — move the healthcare gate ahead of the care-model questions.
4. **H3** — reconcile the pillar weights.
5. **M6, H5** — truncation and the mis-cited evidence; both make the report
   look careless.
6. **T14** — check the premature View Report button for an actual fault.
7. The rest.
