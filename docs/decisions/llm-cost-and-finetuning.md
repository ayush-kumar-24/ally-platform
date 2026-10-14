# Where we use AI models, and whether to train our own

Written after a full sweep of the repository, not from the call log alone.
The call log only shows jobs that have actually *run*; the code shows every
job that *exists*.

## 1. Every place we call an outside model

### Three providers, not two

| Provider | Used for |
|---|---|
| Anthropic (Claude Sonnet) | almost all diagnosis and reasoning work |
| OpenAI | chat (leads the chain), daily quotes, embeddings, voice |
| Google Gemini | chat fallback, embeddings fallback |

The chat path tries them in order: **OpenAI -> Claude -> Gemini -> Mock**
(`app/integrations/llm/routing.py`).

### The diagnosis and reasoning jobs (13 declared)

All go through one entry point, `provider_for_task`, and all are logged.

| # | Job | What it does | Section of the site |
|---|---|---|---|
| 1 | `answer_interpretation` | reads what a founder actually meant | Diagnosis |
| 2 | `next_question_selection` | picks the next question to ask | Diagnosis |
| 3 | `distress_detection` | spots distress in how something is worded | Diagnosis |
| 4 | `diagnosis_reasoning` | the core reasoning; used by four engines | Diagnosis |
| 5 | `answer_consistency` | catches answers that contradict each other | Diagnosis |
| 6 | `archetype_assignment` | assigns the founder archetype | Report |
| 7 | `report_narrative` | writes the report prose | Report |
| 8 | `first_impression` | the first-impression read | Onboarding |
| 9 | `founder_dna_dimension_resolution` | resolves a Founder DNA dimension | Founder DNA |
| 10 | `support_routing` | help bot picks which approved answers fit | Help bot |
| 11 | `support_answer` | help bot writes the reply | Help bot |
| 12 | `daily_quote_selection` | picks today's two dashboard lines | Dashboard |
| 13 | `action_plan_method` | invents a method when the library has none | **Recommendations** |

### The Recommendations page (four separate engines)

The user was right that this section uses models. It has its own engines:

- `engines/recommendation_llm.py`
- `engines/action_plan_llm.py`
- `engines/action_method_llm.py`
- `api/v1/reports/action_plan.py`

### Other engines that call a model

`calibration.py`, `diagnostic.py`, `consistency.py`, `distress_language.py`,
`stage_detection_llm.py`, `archetype_llm.py`, `founder_dna_summary.py`,
`founder_dna_reads.py`, plus two advisors (`founder_dna/advisor.py`,
`diagnosis/advisor.py`) and `impression/service.py`.

### Talk to Ally -- a completely separate stack

Chat does **not** use `provider_for_task`. It runs on its own provider chain
with cross-provider failover, under the task name `ally_chat`.

Its own source file records that chat calls were **never written to the call
log at all** until the logging module was added -- confirmed live, zero rows
after a real successful chat turn. That is exactly why a first look at the
log shows only a handful of jobs.

### Embeddings -- paid, and easy to forget

Every search over our own content turns the query into a vector first, which
is a paid API call:

- `services/retrieval/engine.py`
- `api/v1/ally/rag/sql_repository.py`

### Voice -- paid per minute of audio

`/api/v1/voice/transcribe` sends the recording to OpenAI `whisper-1`.

### Not logged anywhere

Embeddings and voice transcription do **not** write to `llm_call_log`. So any
cost figure taken from that table is an undercount.

## 2. One thing to check

`LLMTask.ALL` declares **13** jobs. `model_task_routing` has **12** rows --
`action_plan_method` has no row. The router raises an error rather than
silently guessing, so on any database missing that row the Recommendations
gap-filler fails. Confirmed missing locally; production needs checking.

## 3. Should we train our own model?

### Doing it NOW -- the case for

| | Advantage |
|---|---|
| ❌ | Lower cost per call -- true per call, but a GPU costs ~$700/month whether used or not, and our bill is far below that |
| ❌ | Less dependency on OpenAI and Anthropic -- real, but the chat path already fails over across three providers, so we are not single-sourced today |
| ✅ | Our data never leaves our own servers |
| ✅ | No surprise price rises or model retirements from outside |
| ✅ | No rate limits imposed by someone else |
| ✅ | Predictable monthly bill instead of a usage-based one |

### Doing it NOW -- the case against

| | Disadvantage |
|---|---|
| ❌ | **Quality would drop.** An open model we can afford to host will not match Sonnet at picking the next question. That judgement is the product's whole selling point |
| ❌ | **We have no right answers to learn from.** Zero rows of human quality feedback. We would be teaching a smaller model to copy Sonnet's output, mistakes included -- the ceiling is "slightly worse Sonnet" |
| ❌ | **The numbers do not work at our size.** Break-even needs roughly 2,000+ diagnoses a month. We are nowhere near |
| ❌ | **It goes stale.** Our question bank is ~7,200 questions and changes often. A trained model is frozen on training day |
| ❌ | **It never ends.** Someone owns a GPU box, evals, and retraining, forever |
| ❌ | **1-2 months of engineer time** that is not spent on the product |
| ❌ | **We cannot prove it did not get worse**, because we have no eval set |
| ❌ | We would still pay for OpenAI/Anthropic during the switchover, so costs rise first |
| ❌ | We would be training on founders' business data -- a consent and privacy question, not just a technical one |

### Doing it LATER -- the case for

| | Advantage |
|---|---|
| ✅ | Open models keep getting better and cheaper; waiting costs nothing and the option improves |
| ✅ | By then we would have real volume, so the sums could work |
| ✅ | By then we could have collected human feedback -- the thing that makes training worth doing |
| ✅ | We would have an eval set, so we could prove quality held |
| ✅ | GPU rental keeps getting cheaper |
| ✅ | We can do it one job at a time, starting with the cheapest and least risky, instead of all at once |
| ✅ | Our routing table already makes swapping a model per job a database update, not a code change -- the groundwork is done |

### Doing it LATER -- the case against

| | Disadvantage |
|---|---|
| ❌ | We stay exposed to outside price rises in the meantime |
| ❌ | Founders' data keeps going to outside companies |
| ❌ | The work gets bigger the more jobs we add first |
| ❌ | If a provider drops a model we depend on, we scramble |

## 4. What to do instead, best first

### Tier 1 -- free, no quality risk at all

1. **Turn on prompt caching.** 90-97% of what we send is input, and most of
   it is identical every call. Repeated text can bill at roughly a tenth.
   Biggest single win available.
2. **Stop re-sending the whole question bank.** We send ~2,938 tokens to pick
   one question. Retrieve only the candidate questions for that stage and
   send those. Cuts the bill and speeds up the answer.
3. **Cache identical results.** Same answers in, same archetype out -- no
   reason to pay twice.
4. **Cache embeddings.** Never pay to embed the same text twice.
5. **Fix failed and retried calls.** We pay for those and get nothing.
6. **Set output limits properly.** We ask for far more room than we use.

### Tier 2 -- cheap, very low risk

7. **Use a cheaper model per job.** Our routing table already allows this
   with one database update. The small jobs (dimension resolution, distress
   detection, consistency) do not need a frontier model. `daily_quote_selection`
   already runs on a small OpenAI model -- proof the mechanism works.
8. **Batch anything nobody is waiting for.** Roughly half price. Internal
   reports and background sweeps qualify.
9. **Use rules where rules are enough.** Picking two of forty pre-written
   dashboard lines does not need a model.
10. **Combine several judgements into one call.** Consistency, distress and
    interpretation could often be one request instead of three.
11. **Lower the reasoning effort** on jobs where quality holds at a lower
    setting. Measure per job rather than globally.
12. **Skip the call when we are already confident.** If the rules-based
    engines agree, do not pay a model to confirm it.
13. **Use a smaller embedding model.** Retrieval quality is usually fine.
14. **Give each plan a budget.** We already have the tables for this
    (`plan_call_usage`, `daily_token_usage`) -- enforce them.

### Tier 3 -- the honest middle path on dependency

15. **Self-host the embedding model.** Open embedding models match paid ones
    closely, it is a commodity job, and it removes an outside dependency with
    almost no quality risk. A small GPU or even CPU will do.
16. **Self-host Whisper for voice.** Same argument -- open Whisper is the same
    model family OpenAI sells. Quality parity, no reasoning risk.

These two give a real cut in outside dependency **without touching the
diagnosis engine**, which is where the quality risk actually lives. If the
goal is "depend less on OpenAI", this is where to start -- not on the
reasoning.

17. **Keep the failover chain healthy and tested.** Three providers already
    means no single company can take us down. That is most of the dependency
    benefit, already built.

### Tier 4 -- do this before any of the above

18. **Build an eval set.** 20-30 cases where we know the right answer.
    Without it we cannot prove any change -- cheap or expensive -- did not
    quietly make Ally worse.
19. **Start recording human feedback.** A thumbs up/down on a picked question
    or a report section. This is the raw material for training later, and we
    have none of it. Costs almost nothing to add now and cannot be
    backfilled.
20. **Log embeddings and voice** to the call log, so the cost figure is real.

## 5. The short version

Do Tier 1 and Tier 2 now -- the bill drops sharply with no quality risk.
Do Tier 3 (embeddings and voice) if reducing dependency is the real goal.
Do Tier 4 regardless, because without it every other decision is a guess.

Revisit training our own reasoning model when all three are true: 2,000+
diagnoses a month, thousands of human-labelled examples, and an eval set
that can prove quality held.
