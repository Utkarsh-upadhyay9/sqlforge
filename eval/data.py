"""Load an evaluation set as a list of Items."""

import json
import random
from dataclasses import dataclass
from pathlib import Path

DATA = Path(__file__).parent.parent / "data"
SPIDER = DATA / "spider" / "spider_data"
BIRD = DATA / "bird" / "dev_20240627"
CUSTOM_DRAFT = DATA / "custom_draft.jsonl"
CUSTOM = DATA / "custom.jsonl"


@dataclass(frozen=True)
class Item:
    id: str
    db_id: str
    db: Path
    question: str
    gold: str


def _spider(split: str) -> list[Item]:
    return [
        Item(f"{split}-{i}", q["db_id"], SPIDER / "database" / q["db_id"] / f"{q['db_id']}.sqlite", q["question"], q["query"])
        for i, q in enumerate(json.loads((SPIDER / f"{split}.json").read_text()))
    ]


def _bird() -> list[Item]:
    """BIRD dev without its 'simple' questions; the evidence hint is part of the official input."""
    return [
        Item(f"bird-{q['question_id']}", q["db_id"], BIRD / "dev_databases" / q["db_id"] / f"{q['db_id']}.sqlite",
             f"{q['question']}\nHint: {q['evidence']}" if q["evidence"] else q["question"], q["SQL"])
        for q in json.loads((BIRD / "dev.json").read_text()) if q["difficulty"] != "simple"
    ]


def _custom() -> list[Item]:
    if not CUSTOM.exists():
        raise SystemExit("No checked custom set yet. Run `python -m eval.review` and check the draft by hand first.")
    return [
        Item(q["id"], q["db"], DATA / f"{q['db']}.sqlite", q["question"], q["sql"])
        for q in map(json.loads, CUSTOM.read_text().splitlines()) if q["keep"]
    ]


DATASETS = {
    "spider-dev": lambda: _spider("dev"),
    "spider-train": lambda: _spider("train_spider"),
    "bird-dev": _bird,
    "custom": _custom,
}


def load(name: str, limit: int | None = None) -> list[Item]:
    """`limit` takes a fixed random subset; a smaller limit is always contained in a larger one."""
    items = DATASETS[name]()
    random.Random(0).shuffle(items)
    return items[:limit]
