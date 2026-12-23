"""Let Claude draft judgements on failures, for you to correct in the CSV's `human` column.

python -m eval.analyze labels spider-dev --system full --cap 5    # error type of up to 100 failures
python -m eval.analyze judge spider-dev --system full --cap 5     # is a mismatch only a harmless difference?
"""

import argparse
import csv
import json

from eval.data import load
from eval.run import RESULTS
from pipeline import sandbox, schema
from pipeline.llm import LLM, STRONG, Call

LABELS = ["wrong join", "aggregation", "value linking", "ambiguous column", "nested query", "other"]
CASE = """Question: {question}

Reference SQL:
{gold}
First rows: {gold_rows}

Predicted SQL:
{pred}
First rows: {pred_rows}
"""
PROMPTS = {
    "labels": "A text-to-SQL prediction is wrong. Name the main cause.\n\n{schema}\n\n" + CASE
    + "\nReply with exactly one of: " + ", ".join(LABELS) + ".",
    "judge": "The two queries returned different results. Does the prediction still answer the question fully and correctly, "
    "with only a harmless difference such as column order, an extra identifying column, or rounding?\n\n{schema}\n\n" + CASE
    + "\nReply with exactly yes or no.",
}
ANSWERS = {"labels": LABELS, "judge": ["yes", "no"]}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("task", choices=PROMPTS)
    parser.add_argument("dataset")
    parser.add_argument("--system", default="full")
    parser.add_argument("--cap", type=float, required=True)
    parser.add_argument("--batch", action="store_true")
    args = parser.parse_args()

    out = RESULTS / f"{args.dataset}-{args.system}-{args.task}.csv"
    if out.exists():
        parser.error(f"{out} exists and may hold your corrections; move it away first")
    dbs = {i.id: i.db for i in load(args.dataset)}
    log = RESULTS / "runs" / args.dataset / f"{args.system}.jsonl"
    # Logs are already in random order, so the first 100 failures are a random sample.
    failures = [r for r in map(json.loads, log.read_text().splitlines()) if not r["correct"] and r["run"] == 0]
    if args.task == "labels":
        failures = failures[:100]

    def rows(db, sql):
        r = sandbox.run(db, sql)
        return r.error or str(r.rows[:5])[:1000]

    calls = [
        Call(STRONG, PROMPTS[args.task].format(
            schema=schema.render(dbs[r["id"]]), question=r["question"], gold=r["gold"], pred=r["pred"],
            gold_rows=rows(dbs[r["id"]], r["gold"]), pred_rows=rows(dbs[r["id"]], r["pred"])))
        for r in failures
    ]
    replies = LLM("eval", args.cap, batch=args.batch).complete(calls)
    with out.open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["id", "claude", "human", "question", "gold", "pred", "error"])
        for r, reply in zip(failures, replies):
            text = reply.text.strip().strip(".").lower()
            writer.writerow([r["id"], text if text in ANSWERS[args.task] else "unclear", "", r["question"], r["gold"], r["pred"], r["error"]])
    print(f"{len(failures)} rows in {out}. Fill in `human` for at least 30 of them.")


if __name__ == "__main__":
    main()
