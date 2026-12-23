"""Decide from the question and schema alone whether the full pipeline is worth its cost.

Logistic regression on question length, schema size, and how similar logged questions went: how often the
cheap call failed on them and how much the pipeline's candidates agreed.
"""

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from pipeline import schema

WEIGHTS = Path(__file__).parent / "router.npz"
NEIGHBOURS = 15


def size_features(question: str, db: str | Path) -> list[float]:
    tables = schema.load(db)
    return [len(question.split()), len(tables), sum(len(t.columns) for t in tables)]


def neighbour_features(similarity: np.ndarray, cheap_failed: np.ndarray, agreement: np.ndarray) -> np.ndarray:
    """Mean outcome of the most similar logged questions, per row of `similarity`. -inf excludes an entry."""
    nearest = np.argsort(-similarity, axis=1)[:, :NEIGHBOURS]
    return np.column_stack([cheap_failed[nearest].mean(axis=1), agreement[nearest].mean(axis=1)])


@dataclass
class Router:
    coef: np.ndarray
    intercept: np.ndarray
    mean: np.ndarray
    scale: np.ndarray
    threshold: np.ndarray
    vectors: np.ndarray
    cheap_failed: np.ndarray
    agreement: np.ndarray

    @classmethod
    def load(cls, path: Path = WEIGHTS) -> "Router | None":
        if not path.exists():
            return None
        with np.load(path) as f:
            return cls(**f)

    def save(self, path: Path = WEIGHTS) -> None:
        np.savez_compressed(path, **vars(self))

    def probability(self, question: str, db: str | Path) -> float:
        """Chance that the cheap call fails and the full pipeline succeeds."""
        similarity = schema.embed([question]) @ self.vectors.T
        x = np.concatenate([size_features(question, db), neighbour_features(similarity, self.cheap_failed, self.agreement)[0]])
        return float(1 / (1 + np.exp(-(self.coef @ ((x - self.mean) / self.scale) + self.intercept))))

    def needs_full(self, question: str, db: str | Path) -> bool:
        return self.probability(question, db) >= self.threshold
