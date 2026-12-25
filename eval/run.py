"""Run systems over a dataset and log one JSON line per question to results/runs/<dataset>/<system>.jsonl.

python -m eval.run spider-dev --systems single-small full --limit 300 --batch --cap 20 --estimate
python -m eval.run spider-dev --systems local-single local+retrieval local-full --limit 300 --cap 1   # free, needs Ollama
"""

import argparse
import hashlib
import json
import re
from dataclasses import replace
from pathlib import Path

from eval.data import DATASETS, Item, load
from pipeline import sandbox
from pipeline.core import CHEAP, FULL, PROMPT, REPAIR, Answer, Config, answer, normalize, result_key, solve_all
from pipeline.llm import LLM, LOCAL, STRONG
from router.model import Router

RESULTS = Path(__file__).parent.parent / "results"
PROMPT_VERSION = hashlib.sha256((PROMPT + REPAIR).encode()).hexdigest()[:8]
GOLD_TIMEOUT_S = 60

SYSTEMS = {
    "single-small": CHEAP,
    "single-strong": Config(STRONG),
    "strong+retrieval": Config(STRONG, retrieval=True),
    "full": FULL,
    "routed": None,  # CHEAP or FULL for each question
}
# The same pipeline with an open model on this machine. These say nothing about Claude's accuracy.
LOCALS = {
    "local-single": Config(LOCAL),
    "local+retrieval": Config(LOCAL, retrieval=True),
    "local-full": Config(LOCAL, candidates=5, retrieval=True, repair=True),
}
OLLAMA_URL = "http://localhost:11434"
ABLATIONS = {
    "full-1-candidate": Config(STRONG, 1, retrieval=True, repair=True),
    "full-3-candidates": Config(STRONG, 3, retrieval=True, repair=True),
    "full-8-candidates": Config(STRONG, 8, retrieval=True, repair=True),
    "full-no-repair": Config(STRONG, 5, retrieval=True, repair=False),
    "full-no-retrieval": Config(STRONG, 5, retrieval=False, repair=True),
}


def is_ordered(sql: str) -> bool:
    """Whether the outermost query has an ORDER BY."""
    sql = re.sub(r"'(?:[^']|'')*'", "''", sql)
    while (inner := re.sub(r"\([^()]*\)", " ", sql)) != sql:
        sql = inner
    return re.search(r"\border\s+by\b", sql, re.I) is not None


def matches(pred: sandbox.Result, gold: sandbox.Result, ordered: bool) -> bool:
    if pred.error or pred.truncated or len(pred.columns) != len(gold.columns) or len(pred.rows) != len(gold.rows):
        return False
    if ordered:
        return [tuple(map(normalize, r)) for r in pred.rows] == [tuple(map(normalize, r)) for r in gold.rows]
    return result_key(pred.rows) == result_key(gold.rows)


def score(item: Item, gold: sandbox.Result, a: Answer) -> bool:
    result = a.result
    if result.truncated:  # the pipeline keeps 1,000 rows; scoring needs them all
        result = sandbox.run(item.db, a.sql, max_rows=len(gold.rows) + 1)
    return matches(result, gold, is_ordered(item.gold))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("dataset", choices=DATASETS)
    parser.add_argument("--systems", nargs="+", choices=[*SYSTEMS, *LOCALS, *ABLATIONS], default=list(SYSTEMS))
    parser.add_argument("--limit", type=int, help="fixed random subset of this size")
    parser.add_argument("--runs", type=int, default=1, help="independent repeats")
    parser.add_argument("--batch", action="store_true", help="half price, no latency numbers, can take hours")
    parser.add_argument("--cap", type=float, required=True, help="refuse to spend more than this many USD this month")
    parser.add_argument("--estimate", action="store_true", help="print the expected cost and stop")
    args = parser.parse_args()

    local = set(args.systems) <= LOCALS.keys()
    if not local and LOCALS.keys() & set(args.systems) or local and args.batch:
        parser.error("local systems run on their own and without --batch")

    router = Router.load()
    if "routed" in args.systems and router is None:
        parser.error("the routed system needs a trained router; run `python -m router.train` first")

    items, golds, skipped = [], [], []
    # Grouped by database, so a local model can reuse the schema it has just read.
    for item in sorted(load(args.dataset, args.limit), key=lambda i: i.db_id):
        gold = sandbox.run(item.db, item.gold, timeout_s=GOLD_TIMEOUT_S, max_rows=100_000)
        if gold.error or gold.truncated:
            skipped.append(item.id)
        else:
            items.append(item)
            golds.append(gold)
    if skipped:
        print(f"skipped {len(skipped)} questions whose reference SQL does not run: {', '.join(skipped)}")

    client = None
    if local:
        import anthropic

        client = anthropic.Anthropic(base_url=OLLAMA_URL, api_key="ollama", timeout=900)  # Ollama speaks the same API
    llm = LLM("eval", args.cap, batch=args.batch, client=client, workers=4 if local else 16)

    def config_for(system: str, item: Item) -> Config:
        return (SYSTEMS | LOCALS | ABLATIONS)[system] or (FULL if router.needs_full(item.question, item.db) else CHEAP)

    if args.estimate:
        calls = []
        for system in args.systems:
            for item in items:
                config = config_for(system, item)
                first = next(answer(item.question, item.db, config))[0]
                calls += [replace(first, sample=f"{run}.{i}") for run in range(args.runs) for i in range(config.candidates)]
        print(f"at most {len(calls)} calls before repairs and cache hits, about ${llm.estimate(calls):.2f}")
        return

    out = RESULTS / "runs" / args.dataset
    out.mkdir(parents=True, exist_ok=True)
    for system in args.systems:
        records = []
        for run in range(args.runs):
            answers = solve_all([answer(i.question, i.db, config_for(system, i), run) for i in items], llm)
            for item, gold, a in zip(items, golds, answers):
                records.append({
                    "id": item.id, "run": run, "db_id": item.db_id, "question": item.question, "gold": item.gold,
                    "pred": a.sql, "correct": score(item, gold, a), "valid": a.result.error is None, "error": a.result.error,
                    "agreement": a.agreement, "repaired": any(c.repaired_from for c in a.candidates),
                    "cost": a.cost, "seconds": None if local else a.seconds, "prompt_version": PROMPT_VERSION,
                })
        (out / f"{system}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records))
        print(f"{system}: {sum(r['correct'] for r in records) / len(records):.1%} of {len(records)}")
    print(f"spent this month: ${llm.spent():.2f}")


if __name__ == "__main__":
    main()
