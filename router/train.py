"""Train the router on logged runs over Spider train. CPU only.

python -m eval.run spider-train --systems single-small full --limit 1000 --batch --cap 60
python -m router.train
"""

import json
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GroupKFold, cross_val_predict
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from eval.data import SPIDER
from pipeline import schema
from router.model import Router, neighbour_features, size_features

LOGS = Path(__file__).parent.parent / "results" / "runs" / "spider-train"
MAX_ACCURACY_LOSS = 0.01


def paired(folder: Path) -> tuple[list[dict], list[dict]]:
    """Records of the cheap and the full system for the same questions, in the same order."""
    cheap, full = (
        {(r["id"], r["run"]): r for r in map(json.loads, (folder / f"{s}.jsonl").read_text().splitlines())}
        for s in ("single-small", "full")
    )
    keys = sorted(cheap.keys() & full.keys())
    return [cheap[k] for k in keys], [full[k] for k in keys]


def curve(probability: np.ndarray, cheap: list[dict], full: list[dict]) -> list[dict]:
    """Accuracy and cost per question at every useful threshold, from never to always using the full pipeline."""
    ok, cost = (np.array([[c[k], f[k]] for c, f in zip(cheap, full)], dtype=float) for k in ("correct", "cost"))
    points = []
    for t in np.unique(np.concatenate([[0.0], np.quantile(probability, np.linspace(0, 1, 41)), [1.01]])):
        pick = (probability >= t).astype(int)
        rows = np.arange(len(pick))
        points.append({"threshold": float(t), "full_share": pick.mean(), "accuracy": ok[rows, pick].mean(), "cost": cost[rows, pick].mean()})
    return points


def choose(points: list[dict]) -> dict:
    """The cheapest threshold that stays within MAX_ACCURACY_LOSS of always using the full pipeline."""
    always_full = points[0]
    return min((p for p in points if p["accuracy"] >= always_full["accuracy"] - MAX_ACCURACY_LOSS), key=lambda p: p["cost"])


def fit(cheap: list[dict], full: list[dict], sizes: np.ndarray) -> tuple[Router, list[dict]]:
    dbs = np.array([c["db_id"] for c in cheap])
    cheap_failed = np.array([not c["correct"] for c in cheap], dtype=float)
    needs_full = np.array([f["correct"] and not c["correct"] for c, f in zip(cheap, full)])
    agreement = np.array([f["agreement"] for f in full])

    vectors = schema.embed([c["question"] for c in cheap]).astype(np.float32)
    similarity = vectors @ vectors.T
    # New databases have no logs of their own, so training must not look at them either.
    similarity[dbs[:, None] == dbs[None, :]] = -np.inf
    x = np.column_stack([sizes, neighbour_features(similarity, cheap_failed, agreement)])

    model = make_pipeline(StandardScaler(), LogisticRegression())
    held_out = cross_val_predict(model, x, needs_full, groups=dbs, cv=GroupKFold(5), method="predict_proba")[:, 1]
    points = curve(held_out, cheap, full)
    scaler, regression = model.fit(x, needs_full)
    return Router(
        regression.coef_[0], regression.intercept_[0], scaler.mean_, scaler.scale_, np.array(choose(points)["threshold"]),
        vectors, cheap_failed, agreement,
    ), points


if __name__ == "__main__":
    cheap, full = paired(LOGS)
    sizes = np.array([size_features(c["question"], SPIDER / "database" / c["db_id"] / f"{c['db_id']}.sqlite") for c in cheap])
    router, points = fit(cheap, full, sizes)
    router.save()
    best, always = choose(points), points[0]
    print(f"trained on {len(cheap)} questions; cross-validated by database:")
    print(f"  always full: {always['accuracy']:.1%} at ${always['cost'] * 1000:.2f} per 1,000")
    print(f"  routed:      {best['accuracy']:.1%} at ${best['cost'] * 1000:.2f} per 1,000, {best['full_share']:.0%} sent to the full pipeline")
