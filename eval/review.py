"""Check the drafted custom questions by hand. Progress is saved after every answer.

python -m eval.review
"""

import json

from eval.data import CUSTOM, CUSTOM_DRAFT, DATA
from pipeline.sandbox import run

TARGET = 200


def main() -> None:
    draft = [json.loads(line) for line in CUSTOM_DRAFT.read_text().splitlines()]
    done = [json.loads(line) for line in CUSTOM.read_text().splitlines()] if CUSTOM.exists() else []
    seen = {q["id"] for q in done}
    kept = sum(q["keep"] for q in done)
    for q in draft:
        if q["id"] in seen:
            continue
        if kept >= TARGET:
            break
        while True:
            result = run(DATA / f"{q['db']}.sqlite", q["sql"])
            print(f"\n[{kept}/{TARGET} kept] {q['id']} ({q['type']})\n{q['question']}\n\n  {q['sql']}\n")
            print(f"  ERROR {result.error}" if result.error else f"  {result.columns}")
            for row in result.rows[:10]:
                print(f"  {row}")
            print(f"  {len(result.rows)} rows")
            choice = input("keep [y], drop [n], new SQL [s], new question [q], stop [x]: ").strip().lower()
            if choice == "s":
                q["sql"] = input("SQL: ").strip() or q["sql"]
            elif choice == "q":
                q["question"] = input("Question: ").strip() or q["question"]
            elif choice in ("y", "n", "x"):
                break
        if choice == "x":
            break
        kept += choice == "y"
        with CUSTOM.open("a") as f:
            f.write(json.dumps(q | {"keep": choice == "y"}) + "\n")
    print(f"\n{kept} questions kept in {CUSTOM.name}")


if __name__ == "__main__":
    main()
