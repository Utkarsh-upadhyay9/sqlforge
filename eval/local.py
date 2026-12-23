"""Time retrieval and the sandbox, and count reference queries the app's limits would stop. Needs no API calls.

python -m eval.local spider-dev bird-dev
"""

import sys
import time
from collections import Counter

import numpy as np

from eval.data import load
from pipeline import sandbox, schema

if __name__ == "__main__":
    print("| Dataset | Reference queries | Run within limits | Over 1,000 rows | Stopped or failed |"
          " Query time, median / 95th | Retrieval time, median / 95th |\n| --- | --- | --- | --- | --- | --- | --- |")
    errors = Counter()
    for name in sys.argv[1:]:
        items = load(name)
        for db in {i.db for i in items}:  # reading a schema happens once per database, so it is not part of a question
            schema.retrieve("warm up", db)
        found, ran = [], []
        for item in items:
            start = time.perf_counter()
            schema.retrieve(item.question, item.db)
            found.append((time.perf_counter() - start) * 1000)
            ran.append(sandbox.run(item.db, item.gold))
        errors.update(f"{name}: {r.error}" for r in ran if r.error)
        failed, cut = sum(r.error is not None for r in ran), sum(r.truncated for r in ran)
        spread = [" / ".join(f"{np.quantile(ms, q):.1f}" for q in (0.5, 0.95)) + " ms"
                  for ms in ([r.seconds * 1000 for r in ran], found)]
        print(f"| {name} | {len(items):,} | {1 - (failed + cut) / len(items):.1%} | {cut} | {failed} | {' | '.join(spread)} |")
    for error, n in errors.most_common():
        print(f"{n} x {error}")
