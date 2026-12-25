"""Turn logged runs into results/<dataset>.md and the router's accuracy-cost curve.

python -m eval.report spider-dev
"""

import csv
import json
import sys
from collections import Counter

import numpy as np

from eval.data import load
from eval.run import ABLATIONS, LOCALS, RESULTS, SYSTEMS
from router.model import Router
from router.train import curve, paired

BASELINES = ("single-small", "single-strong")
MIN_HUMAN = 30


def by_question(records: list[dict], key: str = "correct") -> dict[str, float]:
    """Mean over repeated runs, so the bootstrap resamples questions rather than runs."""
    groups: dict[str, list] = {}
    for r in records:
        groups.setdefault(r["id"], []).append(r[key])
    return {k: float(np.mean(v)) for k, v in groups.items()}


def bootstrap(values: np.ndarray, n: int = 10_000) -> tuple[float, float]:
    rng = np.random.default_rng(0)
    means = [values[rng.integers(0, len(values), len(values))].mean() for _ in range(n)]
    return tuple(np.quantile(means, [0.025, 0.975]))


def table(systems: list[str], logs: dict[str, list[dict]]) -> list[str]:
    lines = ["| System | Questions x runs | Execution accuracy (95% CI) | Valid SQL | Median latency | Cost per 1,000 |",
             "| --- | --- | --- | --- | --- | --- |"]
    for s in systems:
        if s not in logs:
            continue
        r = logs[s]
        correct = np.array(list(by_question(r).values()))
        low, high = bootstrap(correct)
        seconds = [x["seconds"] for x in r]
        latency = "not timed" if None in seconds else f"{np.median(seconds):.1f} s"
        lines.append(
            f"| {s} | {len(correct)} x {len(r) // len(correct)} | {correct.mean():.1%} ({low:.1%} to {high:.1%}) |"
            f" {np.mean([x['valid'] for x in r]):.1%} | {latency} | ${np.mean([x['cost'] for x in r]) * 1000:.2f} |")
    return lines


def checked(path) -> str:
    with path.open() as f:
        rows = list(csv.DictReader(f))
    human = [r for r in rows if r["human"].strip()]
    counts = Counter(r["human"].strip().lower() or r["claude"] for r in rows)
    status = f"{len(human)} of {len(rows)} checked by hand"
    if len(human) < min(MIN_HUMAN, len(rows)):
        status += f"; DRAFT until {MIN_HUMAN} are"
    elif human:
        status += f", {np.mean([r['human'].strip().lower() == r['claude'] for r in human]):.0%} agreed with Claude's draft"
    return f"{', '.join(f'{k} {v}' for k, v in counts.most_common())} ({status})"


def plot(dataset: str, points: list[dict]) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(6, 4))
    ax.plot([p["cost"] * 1000 for p in points], [p["accuracy"] * 100 for p in points], marker="o", markersize=3)
    ax.annotate("always cheap", (points[-1]["cost"] * 1000, points[-1]["accuracy"] * 100), xytext=(6, -12), textcoords="offset points")
    ax.annotate("always full", (points[0]["cost"] * 1000, points[0]["accuracy"] * 100), xytext=(-60, -12), textcoords="offset points")
    ax.set(xlabel="Cost per 1,000 questions (USD)", ylabel="Execution accuracy (%)", title=f"Router threshold sweep, {dataset}")
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(RESULTS / f"{dataset}-router.png", dpi=160)


def main(dataset: str) -> None:
    folder = RESULTS / "runs" / dataset
    logs = {p.stem: [json.loads(line) for line in p.read_text().splitlines()] for p in folder.glob("*.jsonl")}
    if not logs:
        raise SystemExit(f"no runs in {folder}")
    if len(versions := {r["prompt_version"] for rs in logs.values() for r in rs}) > 1:
        raise SystemExit(f"runs mix prompt versions {versions}; rerun the older ones (unchanged calls are cached)")

    lines = [f"# {dataset}", "", *table([*SYSTEMS, *LOCALS], logs)]

    lines += ["", "## Differences on the same questions", ""]
    for new, old in [("full", b) for b in BASELINES] + [("routed", "full"), ("local+retrieval", "local-single"), ("local-full", "local-single")]:
        if new in logs and old in logs:
            a, b = by_question(logs[new]), by_question(logs[old])
            diff = np.array([a[k] - b[k] for k in sorted(a.keys() & b.keys())])
            low, high = bootstrap(diff)
            lines.append(f"- {new} minus {old}: {diff.mean() * 100:+.1f} points (95% CI {low * 100:+.1f} to {high * 100:+.1f})")
    if "full" in logs and "routed" in logs:
        full, routed = (np.mean([r["cost"] for r in logs[s]]) for s in ("full", "routed"))
        lines.append(f"- the router changes cost per question by {(routed / full - 1):+.0%}")

    if logs.keys() & ABLATIONS.keys():
        # Ablations may cover a subset, so the reference row is cut to the same questions.
        ids = set.intersection(*({r["id"] for r in logs[s]} for s in ABLATIONS if s in logs))
        cut = {s: [r for r in rs if r["id"] in ids and r["run"] == 0] for s, rs in logs.items()}
        lines += ["", "## Ablations", "", "`full` is up to 5 candidates with retrieval and repair. Every system stops once a majority agrees. First run only.", "",
                  *table(["full", *ABLATIONS], cut)]

    router = Router.load()
    if router and {"single-small", "full"} <= logs.keys():
        cheap, full = paired(folder)
        dbs = {i.id: i.db for i in load(dataset)}
        points = curve(np.array([router.probability(c["question"], dbs[c["id"]]) for c in cheap]), cheap, full)
        plot(dataset, points)
        lines += ["", "## Router threshold", "", f"![accuracy against cost]({dataset}-router.png)", "",
                  f"Deployed threshold: {float(router.threshold):.3f}, chosen on Spider train only."]

    notes = [f"- {p.stem.removeprefix(dataset + '-')}: {checked(p)}" for p in sorted(RESULTS.glob(f"{dataset}-*.csv"))]
    if notes:
        lines += ["", "## Failures", "", *notes]
    (RESULTS / f"{dataset}.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main(sys.argv[1])
