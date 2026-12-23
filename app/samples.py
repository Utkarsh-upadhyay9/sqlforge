"""Sample databases, their suggested questions, and the saved answers used when the API is unavailable.

python -m app.samples    # answer every sample question once and save it; needs credentials
"""

import json
from pathlib import Path

from pipeline.core import CHEAP, FULL, Config

DATA = Path(__file__).parent.parent / "data"
SAVED = Path(__file__).parent / "saved_answers.json"

SAMPLES = {
    "harbor": {
        "label": "Harbor Tool Supply (messy, 16 tables)",
        "questions": [
            "How many employees work at the company?",
            "What are the net sales to customers in New York state, excluding cancelled orders?",
            "Which supplier has the shortest average lead time?",
            "Who are our best customers?",
        ],
    },
    "library": {
        "label": "Town library (clean, 4 tables)",
        "questions": [
            "How many books are in each genre?",
            "Which author's books are borrowed most often?",
            "Which members have never borrowed a book?",
        ],
    },
}


def systems(router, question: str, db: Path) -> dict[str, Config]:
    """What each mode of the app runs. Without a trained router, auto always uses the full pipeline."""
    auto = FULL if router is None or router.needs_full(question, db) else CHEAP
    return {"baseline": CHEAP, "full": FULL, "auto": auto}


def saved() -> dict[str, dict]:
    return json.loads(SAVED.read_text()) if SAVED.exists() else {}


def key(db: str, mode: str, question: str) -> str:
    return f"{db}|{mode}|{question.strip().lower()}"


if __name__ == "__main__":
    from app.main import daily_llm, payload
    from pipeline.core import solve
    from router.model import Router

    llm, router, answers = daily_llm(), Router.load(), {}
    for name, sample in SAMPLES.items():
        path = DATA / f"{name}.sqlite"
        for question in sample["questions"]:
            for mode, config in systems(router, question, path).items():
                answers[key(name, mode, question)] = payload(solve(question, path, config, llm))
                print(f"{name} {mode}: {question}")
    SAVED.write_text(json.dumps(answers, indent=1))
