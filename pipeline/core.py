"""Question in, SQL and result out.

`answer` is a generator that yields a list of Calls and is sent back their Replies. The app drives one at a
time (`solve`); the harness drives thousands in lockstep so each round is one batch (`solve_all`).
"""

import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from pipeline import sandbox, schema
from pipeline.llm import SMALL, STRONG, Call, LLM

PROMPT = """Write one SQLite SELECT statement that answers the question.

{schema}

Question: {question}

Rules:
- Return exactly the columns the question asks for, in the order it mentions them, and nothing else.
- Text comparisons are case-sensitive. Match the stored values shown above, including inconsistent spellings.
- Do not round or format values unless asked to.
- Reply with only the SQL in a ```sql block."""

REPAIR = PROMPT + """

A previous attempt failed.
```sql
{sql}
```
SQLite said: {error}
Fix it."""


@dataclass(frozen=True)
class Config:
    model: str
    candidates: int = 1  # at most; see `answer`
    retrieval: bool = False
    repair: bool = False


CHEAP = Config(SMALL)
FULL = Config(STRONG, candidates=5, retrieval=True, repair=True)


@dataclass
class Candidate:
    sql: str
    result: sandbox.Result
    repaired_from: str | None = None
    votes: int = 0


@dataclass
class Answer:
    sql: str
    result: sandbox.Result
    candidates: list[Candidate]
    agreement: float  # share of candidates that voted for the winner
    cost: float
    seconds: float | None


def extract_sql(text: str) -> str:
    blocks = re.findall(r"```(?:sql|sqlite)?\s*\n?(.*?)```", text, re.S | re.I)
    return (blocks[-1] if blocks else text).strip().rstrip(";").strip()


def result_key(rows: list[tuple]) -> frozenset:
    """Same rows in any order, with 1 == 1.0 and float noise removed."""
    return frozenset(Counter(tuple(normalize(v) for v in row) for row in rows).items())


def normalize(value):
    if isinstance(value, float):
        return float(f"{value:.9g}")
    return value


def vote(candidates: list[Candidate]) -> Candidate:
    """The first candidate of the largest group that returned the same rows. Errors cannot win unless all failed."""
    groups: dict = {}
    for c in candidates:
        if c.result.error is None:
            groups.setdefault(result_key(c.result.rows), []).append(c)
    for group in groups.values():
        for c in group:
            c.votes = len(group)
    return max(groups.values(), key=len)[0] if groups else candidates[0]


def answer(question: str, db: str | Path, config: Config, run: int = 0):
    selected = schema.retrieve(question, db) if config.retrieval else None
    shown = schema.render(db, selected, question if config.retrieval else "")
    prompt = PROMPT.format(schema=shown, question=question)
    executed: dict[str, sandbox.Result] = {}

    def execute(sql: str) -> sandbox.Result:
        if sql not in executed:
            executed[sql] = sandbox.run(db, sql)
        return executed[sql]

    majority = config.candidates // 2 + 1
    rounds, candidates, fixes = [], [], {}
    # A majority that already agrees cannot be outvoted, so the other drafts are written only when it does not.
    for drafts in range(majority), range(majority, config.candidates):
        if not drafts or candidates and vote(candidates).votes == majority:
            break
        # Sample labels are shared by every config, so a 3-candidate ablation reuses the 5-candidate run's calls.
        replies = yield [Call(config.model, prompt, f"{run}.{i}") for i in drafts]
        rounds.append(replies)
        new = [Candidate(sql, execute(sql)) for sql in (extract_sql(r.text) for r in replies)]

        broken = list(dict.fromkeys(c.sql for c in new if c.result.error and c.sql not in fixes)) if config.repair else []
        if broken:
            replies = yield [
                Call(config.model, REPAIR.format(schema=shown, question=question, sql=sql, error=executed[sql].error), str(run))
                for sql in broken
            ]
            rounds.append(replies)
            fixes |= {sql: extract_sql(r.text) for sql, r in zip(broken, replies)}
        candidates += [
            Candidate(fixes[c.sql], execute(fixes[c.sql]), repaired_from=c.sql) if c.sql in fixes else c
            for c in new
        ]

    best = vote(candidates)
    batched = any(r.seconds is None for replies in rounds for r in replies)
    return Answer(
        sql=best.sql, result=best.result, candidates=candidates, agreement=best.votes / len(candidates),
        cost=sum(r.cost for replies in rounds for r in replies),
        # Calls within a round run in parallel, so a round takes as long as its slowest call.
        seconds=None if batched else sum(max(r.seconds for r in replies) for replies in rounds)
        + sum(r.seconds for r in executed.values()),
    )


def solve(question: str, db: str | Path, config: Config, llm: LLM, run: int = 0) -> Answer:
    return solve_all([answer(question, db, config, run)], llm)[0]


def solve_all(generators: list, llm: LLM) -> list[Answer]:
    answers: list = [None] * len(generators)
    waiting = {}

    def step(i, replies):
        try:
            waiting[i] = generators[i].send(replies)
        except StopIteration as stop:
            waiting.pop(i, None)
            answers[i] = stop.value

    for i in range(len(generators)):
        step(i, None)
    while waiting:
        current = list(waiting.items())
        replies = iter(llm.complete([c for _, calls in current for c in calls]))
        for i, calls in current:
            step(i, [next(replies) for _ in calls])
    return answers
