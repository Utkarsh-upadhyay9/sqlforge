# SQLforge

Ask a SQL database a question in plain English. SQLforge retrieves the relevant tables, has Claude write three
queries, or five when those disagree, runs each one in a read-only sandbox, repairs the ones that fail and returns the
answer most of them agree on.
A small router trained on CPU sends easy questions to one cheap call instead.

## Results

### Answer accuracy with a free local model

The share of questions whose returned rows match the reference answer. The model is **Qwen2.5 7B Instruct**, a small open
model run through Ollama, not Claude. The prompts, retrieval, sandbox, repair and voting are the same code
the app runs.

| Setup | Spider dev, 300 questions (95% CI) | BIRD dev, 150 questions (95% CI) | SQL that runs, Spider / BIRD |
| --- | --- | --- | --- |
| One prompt | 68.3% (63.0% to 73.7%) | 24.7% (18.0% to 32.0%) | 93.0% / 63.3% |
| One prompt, only the relevant tables | 69.3% (64.0% to 74.3%) | 22.7% (16.0% to 29.3%) | 95.3% / 67.3% |
| Full pipeline: repair and vote | **71.3%** (66.0% to 76.3%) | **30.0%** (22.7% to 37.3%) | **99.0% / 95.3%** |

- The full pipeline scored above one prompt on both sets, by 3.0 points on Spider (95% CI -0.3 to +6.7) and 5.3 on BIRD
  (0.0 to +11.3). Neither sample is big enough to be sure the gain is real.
- Showing only the relevant tables made no clear difference by itself: +1.0 points on Spider (-2.3 to +4.0) and -2.0 on
  BIRD (-6.7 to +2.7).
- Agreement is a useful warning sign. When every draft returned the same rows, the answer was right 80% of the time on
  Spider (240 questions) and 46% on BIRD (68). When they did not, it was right 38% (60) and 17% (82) of the time.

The questions are fixed random samples, run once at the model's default temperature of 0.8. BIRD leaves out its "simple"
questions, so its score is not comparable with published BIRD results. The last 37 BIRD questions of the full pipeline ran on
a free Google Colab GPU with the same model file and Ollama version.

**Claude's accuracy is not measured yet.** The app uses Claude, and these figures do not predict how it will score. Answer
time and cost per question are not measured either.

The sections below need no model at all.

### Finding the right tables

How often schema retrieval keeps everything the reference SQL reads. A question whose tables are dropped here is
unlikely to be answered correctly, but keeping them does not mean the answer is right. This is not answer accuracy.

| Dataset | Questions | All tables kept | All columns kept | Schema size |
| --- | --- | --- | --- | --- |
| Spider dev | 1,034 | 99.8% | 98.7% | 87% of full |
| Spider train | 6,997 | 99.4% | 98.9% | 77% of full |
| BIRD dev | 609 | 96.6% | 86.7% | 62% of full |

BIRD leaves out its "simple" questions, and three Spider train references that do not run are skipped. Reproduce with
`uv run python -m eval.recall spider-dev spider-train bird-dev`.

### Limits and speed

Whether the app's limits (read-only, 5 seconds, 1,000 rows) get in the way of legitimate queries, tested on every reference
query, and how long the parts around Claude take.

| Dataset | Reference queries | Run within limits | Over 1,000 rows | Over 5 s | Query time, median / 95th | Retrieval time, median / 95th |
| --- | --- | --- | --- | --- | --- | --- |
| Spider dev | 1,034 | 98.8% | 12 | 0 | 0.1 / 0.3 ms | 0.1 / 0.6 ms |
| Spider train | 7,000 | 99.4% | 38 | 0 | 0.1 / 0.3 ms | 0.1 / 0.8 ms |
| BIRD dev | 609 | 97.0% | 16 | 2 | 0.8 / 65.6 ms | 1.2 / 8.1 ms |

The same three Spider train references fail because of errors in the dataset. Measured on an Apple M5 laptop with schemas
already loaded; the free host is slower. Reproduce with `uv run python -m eval.local spider-dev spider-train bird-dev`.

### Safety and size

| Check | Result |
| --- | --- |
| Invalid or forbidden statements refused, database unchanged | 24 of 24 |
| Queries built to exhaust time or memory, stopped | 9 of 9 |
| Reply combinations where stopping after three matching drafts changes the winner | 0 of 1,024 |
| Claude calls saved when the first three drafts agree | 2 of 5 (40%) |
| Server memory after six memory-hungry queries at once, in the container | 193 MB of 512 MB |
| First page load, compressed | 53 KB |
| Automated tests passing | 67 of 67 |

The first three and the last are in `tests/`; the memory check runs on every push in `.github/workflows/check.yml`.

## How it works

```mermaid
flowchart LR
  Q[Question] --> R{Router}
  R -- easy --> C[One call, small model] --> A[Answer]
  R -- hard --> S[Schema retrieval] --> G[3 candidates, strong model] --> X[Sandbox] --> F[Repair failures once] --> V{All 3 agree?}
  V -- yes --> A
  V -- no --> M[2 more, run and repaired the same way] --> W[Vote of 5] --> A
```

Retrieval cuts the schema to the tables and columns a question needs, because irrelevant ones cost tokens and invite wrong
joins. Running every candidate turns SQL errors into feedback for one repair attempt, and catches mistakes no prompt can.
Voting on results rather than text lets differently written queries support each other.

Three matching results are already a majority of five, so the last two could not change the winner and are not requested.
That saves up to 40% of the drafting cost on those questions. Questions where the first three disagree wait for a second
round of calls.

| Folder | Contents |
| --- | --- |
| `pipeline/` | `schema` (retrieval), `llm` (Claude calls, cache, spend cap), `sandbox`, `core` (candidates, repair, vote) |
| `router/` | features and inference in `model`, training and threshold choice in `train` |
| `eval/` | dataset loaders, harness, report, error analysis, custom-set review |
| `app/` | FastAPI service and frontend |
| `data/` | two sample databases and the custom question draft |
| `results/` | run logs, tables and error labels |

Models: `claude-haiku-5-5` for the cheap call and `claude-opus-5-6` for the pipeline, set in `pipeline/llm.py`.

## Run it

Needs [uv](https://docs.astral.sh/uv/).

```bash
make setup
make test        # no credentials needed
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
make demo        # http://localhost:8000
```

## Reproduce the numbers

### Free, with a local model

Needs [Ollama](https://ollama.com) and about 6 GB of free memory. Ollama's default context can cut long prompts short, hence
the setting.

```bash
OLLAMA_CONTEXT_LENGTH=8192 OLLAMA_NUM_PARALLEL=1 LLAMA_ARG_CACHE_RAM=0 ollama serve   # leave running, use another terminal

make data
ollama pull qwen2.5:7b-instruct
uv run python -m eval.run spider-dev --systems local-single local+retrieval local-full --limit 300 --cap 1
uv run python -m eval.run bird-dev --systems local-single local+retrieval local-full --limit 150 --cap 1
uv run python -m eval.report spider-dev
uv run python -m eval.report bird-dev
```

### With Claude

Set a spend limit in the Claude Console first. `--cap` is a second limit, in USD per calendar month, that the harness
enforces itself. Every reply is cached in `cache/`, so repeating a command costs nothing. Add `--estimate` to any
`eval.run` command to see its price without running it. `--batch` halves the price but reports no latency, and
`full` can need up to four batches in a row.

```bash
make data

# 1. Try everything on 300 questions.
uv run python -m eval.run spider-dev --systems single-small single-strong strong+retrieval full --limit 300 --batch --cap 25

# 2. Train the router on Spider train only.
uv run python -m eval.run spider-train --systems single-small full --limit 1000 --batch --cap 100
uv run python -m router.train

# 3. Freeze the prompts, then do the final runs.
uv run python -m eval.run spider-dev --runs 3 --batch --cap 300
uv run python -m eval.run bird-dev --limit 300 --batch --cap 330
uv run python -m eval.run custom --cap 380    # live, so this one reports latency
uv run python -m eval.run spider-dev --limit 300 --batch --cap 420 --systems \
  full-1-candidate full-3-candidates full-8-candidates full-no-repair full-no-retrieval

# 4. Draft error labels, correct at least 30 by hand in the CSV, then report.
uv run python -m eval.analyze labels spider-dev --cap 430
uv run python -m eval.analyze judge spider-dev --cap 430
uv run python -m eval.report spider-dev
```

Estimates before any run, assuming 700 output tokens per call and all five candidates for every question, so an upper
figure before repairs: step 1 $15, router logs $46, final Spider
runs $157 (including step 1), BIRD $18, custom set $24, ablations up to $30. About $275 in all, plus repairs. Using
`--limit 300` for the final Spider runs and `--limit 400` for the router logs brings that to roughly $135, with wider
confidence intervals.

### The custom set

`data/custom_draft.jsonl` holds 300 questions with reference SQL, drafted by Claude, on a tool shop database with
inconsistent spellings, prices stored as text, mixed date formats, same-named columns and bridge tables. The harness
refuses to use them until a person has checked them:

```bash
uv run python -m eval.review
```

Check them **before** looking at any system's output on this set.

## Evaluation method

- **Execution accuracy.** A prediction is right if it returns the same rows as the reference: same columns in the same order,
  same row order only when the reference sorts. Rounded values count as wrong.
- **Uncertainty.** 95% bootstrap intervals over questions. Repeats of a question are averaged first.
- **The router** sees only Spider train logs. Its threshold is the cheapest one that stays within 1 point of the full pipeline
  under cross-validation split by database.
- **Prompts are frozen** before the final runs. Each log line records the prompt version and the report refuses to mix them.
- **Cost** is the live list price of the tokens used, even when a run was batched or cached.
- **The judge** (Claude deciding whether a mismatch is harmless) is reported separately and never changes the accuracy.
- Questions whose reference SQL does not run are skipped, and listed when that happens.

## Limitations

- Spider and BIRD are public, so the models may have seen them. The custom set is the better guide.
- Claude drafted the custom set and Claude answers it, so it may favour phrasings Claude finds natural.
- Spider databases are small enough that retrieval removes little; it removes more on BIRD, but did not
  raise the local model's score there.
- Voting cannot fix a mistake that most candidates share.
- A refused or cut-off reply counts as a failed candidate. There is no fallback to another model.
- What failed: *fill in from the error analysis.*

## Hosting

`render.yaml` sets up the `Dockerfile` on Render's free plan: in Render, choose New, then Blueprint, and pick this
repository. It asks for `ANTHROPIC_API_KEY` and keeps it as a secret. Use a key from a workspace with its own spend limit.
A free service sleeps after 15 idle minutes and takes up to a minute to wake. Any other Docker host works too.

| Setting | Default | Meaning |
| --- | --- | --- |
| `SQLFORGE_DAILY_CAP_USD` | 2 | spend after which the app replays saved answers |
| `SQLFORGE_CACHED_ONLY` | off | `1` never calls the API |
| `SQLFORGE_MAX_HEAP_MB` | 256 (96 on Render) | memory all running queries may use together |
| `SQLFORGE_PROXY_HOPS` | 0 (1 in Docker, 3 on Render) | trusted proxies in front of the app; wrong values break the per-IP rate limit |

The daily count lives on disk, so a host that wipes its disk on restart also resets it. The workspace limit is the real one.
Run `make samples` once and commit `app/saved_answers.json`, or cached mode has nothing to replay.

Limits: one read-only `SELECT` per request, 5 seconds, 256 MB, 1,000 rows, 10 MB uploads, 20 requests per minute and 300
per day from one address.

## Data licences

Spider and BIRD are CC BY-SA 4.0 and are downloaded, not included. The run logs in `results/` quote some of their
questions and reference SQL under the same licence. `harbor` and `library` are synthetic (`data/build.py`).
