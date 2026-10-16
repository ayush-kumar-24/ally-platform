# Prompt to give other AI models

Copy everything between the lines below into ChatGPT, Gemini, Grok, or
any other model. It gives them the real numbers, so you get a real
answer instead of generic advice.

Replace the figures marked [FILL IN] with the output of
`backend/scripts/diagnostics/llm_spend.sql` run against production.

---8<--- COPY FROM HERE ---8<---

I want a hard-nosed recommendation on whether we should fine-tune our own
model. Please argue the case honestly, including telling me not to do it
if that is the right answer. Do not be agreeable. Show your arithmetic.

## What the product is

"Ally" is a web app for startup founders. Its core feature is a
diagnosis engine: it interviews a founder with an adaptive questionnaire
and produces a readiness report. The engine is our main differentiator,
so answer quality matters more than speed or cost.

There are eight founder stages (Ideation through Exit). Each stage has a
question budget (14 questions at Ideation, up to 32 at Maturity). We hold
a bank of about 7,200 questions, mapped across six readiness pillars and
six filtering dimensions (stage, context, industry, team size, revenue,
business model).

Stack: Python / FastAPI backend, PostgreSQL 16 with pgvector,
React frontend, running on AWS. We call Claude Sonnet
(input $2 per million tokens, output $10 per million).

## Where the LLM is actually used

Four jobs, measured from our own call log:

| job | share of spend | avg input tokens | avg output tokens | input share |
|---|---|---|---|---|
| pick the next question to ask | ~75% | 2,938 | 121 | 96% |
| write the report narrative | ~17% | 1,532 | 173 | 90% |
| assign a founder archetype | ~4% | 6,193 | 167 | 97% |
| resolve a founder-DNA dimension | ~3% | 366 | 80 | 82% |

The striking thing: these calls are almost entirely INPUT. Output is
tiny. A large, mostly-unchanging prompt goes in; a short answer comes
back.

## Our scale and spend

- Monthly LLM spend: [FILL IN] USD
- Diagnoses completed per month: [FILL IN]
- Cost per completed diagnosis: [FILL IN] USD
- Registered founders: [FILL IN]
- We are early. Volume is low and growing.

## What data we have

- About [FILL IN] logged LLM calls with their inputs and outputs
- About [FILL IN] founder answers
- About [FILL IN] finished reports
- Human quality labels (someone marking an answer good or bad):
  [FILL IN] rows. This is close to zero.

So we have plenty of records of what our current model DID, and almost
no record of what the RIGHT answer was.

## What we have not yet done

- No prompt caching (even though our prompts are 90-97% input and the
  bulk of each prompt is the same every call)
- No cheaper model for the simple jobs; everything runs on Sonnet
- No batch processing for anything that is not real-time
- No measurement of whether a cheaper setup would hurt quality,
  because we have no eval set

## What I am asking

1. Should we fine-tune our own model, or not? Give a clear verdict.
2. Do the break-even arithmetic. Compare the monthly cost of hosting a
   GPU 24/7 against our actual API bill. At what monthly volume would
   training our own model start to pay off?
3. Rank the cheaper things we should do FIRST, with the rough saving for
   each, and say which ones cost us nothing in quality.
4. If we did fine-tune: which of the four jobs above is the best
   candidate, how many examples would we need, where would the quality
   labels come from given we have almost none, and what would it cost in
   money and engineer-weeks?
5. What would break or go stale? Our question bank changes often.
6. What should we measure before and after any change, so we can prove
   quality did not drop?
7. What am I not thinking about?

Be concrete. Give numbers, not adjectives.

---8<--- COPY TO HERE ---8<---
