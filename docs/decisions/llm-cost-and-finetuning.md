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

Agreed between us. **(A)** marks points Ayush raised. **(B)** marks points that
came from a second AI model's review and that we accepted.

### Doing it NOW -- the good side

| | Advantage | How big |
|---|---|---|
| ✅ | **More reliable output shape (B).** Our engines read JSON back from the model. A model trained on our own examples is more consistently correct about format than a general one. It would not be *smarter* -- it would be *tidier* | **Big, and real** |
| ✅ | **It learns our house style (B).** Our diagnosis conventions, our wording, our categories. Repetitive patterns are exactly what training is good at | Medium |
| ✅ | **Founders' data need not leave our servers** -- but only as far as the rest of our setup allows **(B)**. If anything else in the chain still calls outside, the benefit shrinks | Medium |
| ✅ | **We choose the version and when it changes (B).** Today an outside company can retire a model, change its behaviour, or raise its price with little notice | Medium |
| ✅ | **No outside speed limits** | Small |
| ✅ | **The bill is the same every month** | Small |
| ❌ | Cheaper per question -- only true above roughly 2,000 diagnoses a month. A GPU costs about $700 a month used or not, and our whole bill is well under that | **Not real at our size** |
| ❌ | Less dependence on OpenAI and Anthropic **(A)** -- real goal, **but it only counts if we truly host it ourselves (B)**. Paying a company to train and host a model for us swaps one dependency for another. And chat already switches between three companies automatically | **Partly already solved** |

### Doing it NOW -- the bad side

| | Disadvantage | How big |
|---|---|---|
| ❌ | **It would not fix the actual problem (B).** Our waste is duplicated prompts and calls we did not need. Training a model does nothing about that -- we would carry the same wasteful habits onto hardware we rent by the hour. **Fix the waste first, or we pay more to be wasteful** | **Severe -- strongest argument here** |
| ❌ | **Ally would get worse at its hardest job (A).** A model we can afford to run will not match Claude at picking the next question. It may be tidier, but it will not be wiser -- and wisdom is what that job needs | **Severe** |
| ❌ | **We have nothing to teach it with.** Not one person has marked an answer right or wrong. We would only teach a smaller model to copy Claude, mistakes included | **Severe** |
| ❌ | **Far too small today.** Break-even is around 2,000 finished diagnoses a month | **Severe** |
| ❌ | **One GPU is not enough (B).** If it fails, Ally stops. Proper redundancy means paying for a spare, which roughly doubles the cost and pushes break-even further away | Big |
| ❌ | **It goes out of date at once.** About 7,200 questions that change often; a trained model is frozen on training day | Big |
| ❌ | **The work never finishes.** Someone owns the GPU, the uptime, the patching, the testing and the retraining -- forever | Big |
| ❌ | **One to two months of an engineer** not spent on the product | Big |
| ❌ | **We could not prove it had not got worse.** No test set | Big |
| ❌ | **Costs go UP first.** GPU and outside models both, during the switch | Medium |
| ❌ | **A privacy and consent question,** not just a technical one | Medium |

### Doing it LATER -- the good side

| | Advantage | How big |
|---|---|---|
| ✅ | **Waiting costs nothing and the option keeps improving.** Free models get better and cheaper every few months | **Big** |
| ✅ | **We would be big enough for the sums to work** | **Big** |
| ✅ | **We would have real feedback collected** -- the thing that makes training worth doing at all | **Big** |
| ✅ | **We would have a test set** and could prove quality held | **Big** |
| ✅ | **We could start by self-hosting an ordinary model with no training at all (B)** -- a much smaller first step that still cuts dependency | **Big** |
| ✅ | **GPUs keep getting cheaper** | Medium |
| ✅ | **One job at a time,** cheapest and safest first | Medium |
| ✅ | **The groundwork is already built.** Changing the model for one job is a one-line database change | Medium |
| ✅ | **We would know which job to train** -- the most expensive and most repetitive one | Medium |

### Doing it LATER -- the bad side

| | Disadvantage | How big |
|---|---|---|
| ❌ | Outside companies can still raise prices on us meanwhile | Medium |
| ❌ | Founders' data keeps going to outside companies | Medium |
| ❌ | The job grows as we add more model calls | Medium |
| ❌ | If a company drops a model we rely on, we scramble | Medium |

## 4. The 22 things to do instead

Twenty from our own review, plus two added from the second model's list.

### Tier 1 -- free, and cannot hurt quality

| # | What to do | Why |
|---|---|---|
| 1 | **Turn on prompt caching** | Nearly everything we send is the same text every time. Repeated text can bill at about one tenth. **Biggest single saving available** |
| 2 | **Stop sending the whole question bank** | About 2,938 words-worth of text just to pick one question. Send only that stage's candidates. Cheaper AND faster for the founder |
| 3 | **Remember answers we already paid for** | Same answers in means the same archetype out. No reason to pay twice |
| 4 | **Remember searches we already paid for** | Never pay to process the same text twice |
| 5 | **Fix calls that fail and retry** | We pay for those and get nothing back |
| 6 | **Stop reserving more output room than we use** | We ask for far more space than the answer needs |

### Tier 2 -- cheap, very low risk

| # | What to do | Why |
|---|---|---|
| 7 | **Put the small jobs on a cheaper model** | A one-line database change. Spotting distress does not need our best model. Daily quotes already run this way, so we know it works |
| 8 | **Batch anything nobody is waiting for** | About half price |
| 9 | **Use plain rules where rules are enough** | Choosing two of forty pre-written lines needs no model at all |
| 10 | **Ask several things in one call** | Consistency, distress and meaning could be one question instead of three |
| 11 | **Turn the thinking effort down where quality holds** | Job by job, not all at once |
| 12 | **Skip the call when we are already sure** | If our own rule-based engines agree, do not pay a model to confirm it |
| 13 | **Use a smaller model for search** | Search quality barely changes |
| 14 | **Enforce a budget per plan, and per diagnosis (B)** | We already have the tables. We are simply not using them |

### Tier 3 -- the real answer to the dependency worry (A)

| # | What to do | Why |
|---|---|---|
| 15 | **Run our own search model** | Free models match paid ones here. Simple, mechanical job |
| 16 | **Run our own voice transcription** | Free Whisper is the same model family OpenAI sells us. Same quality |
| 17 | **Run an ordinary open model ourselves, with NO training (B)** | The step everyone skips. Take an open model as it comes, point **one low-risk job** at it, and that job stops depending on an outside company. No training, no labelled data, no months of work. **This is the honest first move on dependency, and it tells us what self-hosting really costs before we bet anything on it** |
| 18 | **Keep the three-company switchover tested** | Already built. Means no single company can take us down |

**Start here if the real goal is depending less on OpenAI and Anthropic.**
These are simple, swappable jobs, so we cut dependency **without touching the
diagnosis engine**, which is where the quality risk actually lives. The
reasoning is the last thing to move, not the first.

### Tier 4 -- do these whatever else we decide

| # | What to do | Why |
|---|---|---|
| 19 | **Build a small test set** | 20 to 30 cases where we know the right answer. Without this we cannot prove ANY change -- cheap or expensive -- did not quietly make Ally worse |
| 20 | **Start collecting thumbs up / thumbs down NOW** | On a picked question or a report section. **This cannot be added later for the past.** Every month we wait is training material gone forever -- and it is the only thing that would make training our own model worth doing one day |
| 21 | **Record every call properly (B)** | Provider, model, which feature, tokens in and out, **tokens served from cache**, latency, **retries**, outcome and cost. Search and voice are recorded nowhere today, so every cost figure we have is too low |
| 22 | **Never judge by cost alone (B)** | Money and token counts cannot tell us whether a diagnosis was any *good*. Every cost number needs a quality number beside it, or we will happily optimise our way to a cheaper, worse product |

## 5. The short version

- **Do Tier 1 and Tier 2 now.** The bill drops a lot and quality cannot suffer.
  **Do this before anything else** -- training a model would not fix this waste,
  it would just make us pay GPU prices for it.
- **Do Tier 3 if cutting dependency is the goal.** Search and voice first, then
  one low-risk job on a self-hosted model with no training. Reasoning last.
- **Do Tier 4 no matter what.** Without it, every other decision here is a
  guess, and we cannot tell cheaper from worse.
- **Revisit training our own reasoning model** when all three are true:
  2,000+ diagnoses a month, thousands of human-marked examples, and a test set
  that can prove quality held.
