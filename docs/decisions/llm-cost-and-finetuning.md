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

Everything below is agreed between us. Points marked **(your call)** are ones
Ayush raised and we both signed off on.

### Doing it NOW -- the good side

| | Advantage | How big |
|---|---|---|
| ✅ | **Our founders' data never leaves our own servers.** Nothing goes to an outside company | Big |
| ✅ | **Nobody can raise our prices.** No outside company can change what we pay | Medium |
| ✅ | **Nobody can retire our model.** Today an outside company can switch off a model we depend on | Medium |
| ✅ | **No outside limits on how fast we run.** No rate limits set by someone else | Small |
| ✅ | **The bill is the same every month.** Easier to plan than a usage bill | Small |
| ❌ | Cheaper per question asked -- true per question, but a GPU costs about $700 a month whether anyone uses it or not, and our whole bill is well under that | Not real at our size |
| ❌ | Less dependence on OpenAI and Anthropic **(your call)** -- a real goal, but chat already switches between three companies automatically, so we are not stuck with one today | Partly already solved |

### Doing it NOW -- the bad side

| | Disadvantage | How big |
|---|---|---|
| ❌ | **Ally would get worse at its main job (your call).** A model we can afford to run ourselves will not match Claude at picking the next question -- and that judgement is the whole product | Severe |
| ❌ | **We have nothing to teach it with.** Not one person has marked an answer right or wrong. We would only be teaching a smaller model to copy Claude, mistakes included. The best we could reach is "a bit worse than Claude" | Severe |
| ❌ | **We are far too small for the sums to work.** We would need roughly 2,000 finished diagnoses a month before a GPU is cheaper | Severe |
| ❌ | **It would go out of date immediately.** Our question bank is about 7,200 questions and changes often. A trained model is frozen on the day we train it | Big |
| ❌ | **The work never finishes.** Someone has to own the GPU, the testing, and retraining, forever | Big |
| ❌ | **One to two months of an engineer** not spent on the product | Big |
| ❌ | **We could not prove it had not got worse.** We have no test set to check against | Big |
| ❌ | **Costs go UP first.** We would pay for the GPU and the outside models at the same time during the switch | Medium |
| ❌ | **It raises a privacy question.** Training on founders' business information is a consent matter, not just a technical one | Medium |

### Doing it LATER -- the good side

| | Advantage | How big |
|---|---|---|
| ✅ | **Waiting costs us nothing, and the option keeps improving.** Free models keep getting better and cheaper every few months | Big |
| ✅ | **We would be big enough for the sums to work** | Big |
| ✅ | **We could have collected real feedback by then** -- the thing that makes training worth doing at all | Big |
| ✅ | **We would have a test set,** so we could prove quality held | Big |
| ✅ | **GPUs keep getting cheaper** | Medium |
| ✅ | **We could do one job at a time,** starting with the cheapest and safest, instead of betting everything at once | Medium |
| ✅ | **The groundwork is already built.** Changing the model for any single job is a one-line database change, not a code rewrite | Medium |
| ✅ | **We would know which job to train.** By then we will know exactly which job costs the most and is most repetitive | Medium |

### Doing it LATER -- the bad side

| | Disadvantage | How big |
|---|---|---|
| ❌ | Outside companies can still raise prices on us in the meantime | Medium |
| ❌ | Founders' data keeps going to outside companies | Medium |
| ❌ | The job gets bigger the more places we add model calls | Medium |
| ❌ | If a company drops a model we rely on, we have to scramble | Medium |

## 4. The 20 things to do instead

### Tier 1 -- free, and cannot hurt quality at all

| # | What to do | Why |
|---|---|---|
| 1 | **Turn on prompt caching** | Almost everything we send is the same text every time. Repeating text can be billed at about one tenth. **Biggest single saving available** |
| 2 | **Stop sending the whole question bank** | We send about 2,938 words-worth of text just to pick one question. Send only that stage's candidates. Cheaper AND faster for the founder |
| 3 | **Remember answers we already paid for** | Same answers in means the same archetype out. No reason to pay twice |
| 4 | **Remember embeddings we already paid for** | Never pay to process the same text twice |
| 5 | **Fix calls that fail and retry** | We pay for those and get nothing back |
| 6 | **Stop reserving more output room than we use** | We ask for far more space than the answer needs |

### Tier 2 -- cheap, very low risk

| # | What to do | Why |
|---|---|---|
| 7 | **Put the small jobs on a cheaper model** | A one-line database change. Spotting distress or resolving a dimension does not need our best model. Daily quotes already run on a small model, so we know it works |
| 8 | **Batch anything nobody is waiting for** | About half price. Background reports and overnight jobs qualify |
| 9 | **Use plain rules where rules are enough** | Choosing two of forty pre-written dashboard lines does not need a model at all |
| 10 | **Ask several things in one call** | Checking consistency, distress and meaning could be one question instead of three |
| 11 | **Turn the thinking effort down where quality holds** | Measure job by job, not all at once |
| 12 | **Skip the call when we are already sure** | If our own rule-based engines agree, do not pay a model to confirm it |
| 13 | **Use a smaller model for search** | Search quality barely changes |
| 14 | **Enforce a budget per plan** | We already have the tables to do this. We just are not using them |

### Tier 3 -- the real answer to the dependency worry **(your call)**

| # | What to do | Why |
|---|---|---|
| 15 | **Run our own search (embedding) model** | Free models match paid ones here. It is a simple, mechanical job |
| 16 | **Run our own voice transcription** | The free Whisper is the same model family OpenAI sells us. Same quality |
| 17 | **Keep the three-company switchover tested** | Already built. Means no single company can take us down |

**This is where to start if the real goal is depending less on OpenAI and
Anthropic.** These two jobs are simple and interchangeable, so we cut the
dependency **without touching the diagnosis engine**, which is where the
quality risk actually lives. The reasoning is the last thing to move, not the
first.

### Tier 4 -- do these whatever else we decide

| # | What to do | Why |
|---|---|---|
| 18 | **Build a small test set** | 20 to 30 cases where we know the right answer. Without this we cannot prove ANY change -- cheap or expensive -- did not quietly make Ally worse |
| 19 | **Start collecting thumbs up / thumbs down NOW** | On a picked question or a report section. **This cannot be added later for the past.** Every month we wait is a month of training material gone forever. It is also the only thing that would make training our own model worth doing one day |
| 20 | **Record what search and voice cost us** | Neither is written down anywhere today, so every cost figure we have is too low |

## 5. The short version

- **Do Tier 1 and Tier 2 now.** The bill drops a lot and quality cannot suffer.
- **Do Tier 3 if cutting dependency is the real goal.** Search and voice first,
  reasoning last.
- **Do Tier 4 no matter what.** Without it, every other decision here is a guess.
- **Revisit training our own reasoning model** when all three are true:
  2,000+ diagnoses a month, thousands of human-marked examples, and a test set
  that can prove quality held.
