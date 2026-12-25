"""Claude calls with a disk cache, a spend ledger and a hard cap. Live or through the batch API."""

import hashlib
import json
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

SMALL = "claude-haiku-5-5"
STRONG = "claude-opus-5-6"
LOCAL = "qwen2.5:7b-instruct"  # free stand-in for the evaluation, served by Ollama
# USD per million (input, output) tokens, from platform.claude.com/docs/en/about-claude/pricing on 2026-12-22.
PRICES = {SMALL: (0.10, 0.50), STRONG: (4.00, 20.00), LOCAL: (0, 0)}
# Haiku 5.5 charges 5x once a prompt passes this many tokens.
LONG_PROMPT_TOKENS, LONG_PROMPT_FACTOR = 100_000, 5
BATCH_DISCOUNT = 0.5
MAX_TOKENS = 8_000
EFFORT = "medium"
CACHE = Path(__file__).parent.parent / "cache" / "llm.sqlite"


class BudgetExceeded(Exception):
    pass


@dataclass(frozen=True)
class Call:
    model: str
    prompt: str
    # The API has no temperature or seed, so identical prompts need a label to be sampled, and cached, separately.
    sample: str = "0"

    @property
    def params(self) -> dict:
        return {
            "model": self.model,
            "max_tokens": MAX_TOKENS,
            "output_config": {"effort": EFFORT},
            "messages": [{"role": "user", "content": self.prompt}],
        }

    @property
    def key(self) -> str:
        """Also the batch custom_id (at most 64 characters), so it carries the model for pricing late results."""
        digest = hashlib.sha256(json.dumps([self.params, self.sample], sort_keys=True).encode()).hexdigest()
        return f"{self.model}-{digest[:40]}"


@dataclass(frozen=True)
class Reply:
    text: str
    cost: float  # live list price, so cached and batched runs report what a user would pay
    seconds: float | None  # None when the reply came from a batch
    stop_reason: str = "end_turn"


def price(model: str, tokens_in: int, tokens_out: int) -> float:
    factor = LONG_PROMPT_FACTOR if model == SMALL and tokens_in > LONG_PROMPT_TOKENS else 1
    return factor * (tokens_in * PRICES[model][0] + tokens_out * PRICES[model][1]) / 1e6


class LLM:
    """`period` is the strftime prefix the cap resets on: '%Y-%m-%d' for daily, '%Y-%m' for monthly."""

    def __init__(self, scope: str, cap_usd: float, period: str = "%Y-%m", batch: bool = False,
                 client=None, cache: Path = CACHE, workers: int = 16):
        self.scope, self.cap_usd, self.period, self.batch = scope, cap_usd, period, batch
        self._client, self._cache = client, cache
        self._pool = ThreadPoolExecutor(workers)
        cache.parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("CREATE TABLE IF NOT EXISTS replies (key TEXT PRIMARY KEY, model TEXT, text TEXT, stop TEXT,"
                       " tokens_in INTEGER, tokens_out INTEGER, seconds REAL)")
            db.execute("CREATE TABLE IF NOT EXISTS spend (day TEXT, scope TEXT, usd REAL)")
            db.execute("CREATE TABLE IF NOT EXISTS batches (id TEXT PRIMARY KEY, scope TEXT)")

    def _db(self):
        return closing(sqlite3.connect(self._cache, timeout=30, isolation_level=None))

    @property
    def client(self):
        if self._client is None:
            import anthropic

            self._client = anthropic.Anthropic(max_retries=5, timeout=120)
        return self._client

    def spent(self) -> float:
        with self._db() as db:
            return db.execute("SELECT coalesce(sum(usd), 0) FROM spend WHERE scope = ? AND day LIKE ? || '%'",
                              (self.scope, time.strftime(self.period, time.gmtime()))).fetchone()[0]

    def estimate(self, calls: list[Call]) -> float:
        """Rough USD for the uncached calls, using the output length seen so far for each model."""
        with self._db() as db:
            seen = dict(db.execute("SELECT model, avg(tokens_out) FROM replies GROUP BY model"))
        todo = {c.key: c for c in calls if self._cached(c) is None}.values()
        total = sum(price(c.model, len(c.prompt) // 3, seen.get(c.model, 700)) for c in todo)
        return total * (BATCH_DISCOUNT if self.batch else 1)

    def complete(self, calls: list[Call]) -> list[Reply]:
        if self.batch:
            self._complete_batch(calls)
            return [self._cached(c) for c in calls]
        return list(self._pool.map(self._complete_live, calls))

    def _cached(self, call: Call) -> Reply | None:
        with self._db() as db:
            row = db.execute("SELECT text, stop, tokens_in, tokens_out, seconds FROM replies WHERE key = ?",
                             (call.key,)).fetchone()
        return row and Reply(row[0], price(call.model, row[2], row[3]), row[4], row[1])

    def _store(self, key: str, model: str, message, seconds: float | None) -> None:
        # Refusals and cut-off replies are kept as they are: the pipeline scores them as failed candidates.
        text = "".join(b.text for b in message.content if b.type == "text")
        tokens = message.usage.input_tokens, message.usage.output_tokens
        paid = price(model, *tokens) * (1 if seconds is not None else BATCH_DISCOUNT)
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT OR REPLACE INTO replies VALUES (?, ?, ?, ?, ?, ?, ?)",
                       (key, model, text, message.stop_reason, *tokens, seconds))
            db.execute("INSERT INTO spend VALUES (?, ?, ?)", (time.strftime("%Y-%m-%d", time.gmtime()), self.scope, paid))
            db.execute("COMMIT")

    def _complete_live(self, call: Call) -> Reply:
        if reply := self._cached(call):
            return reply
        # shortcut: checked before each call, so calls already in flight can overshoot by a few cents each;
        # reserve the worst case up front if that ever matters.
        if self.spent() >= self.cap_usd:
            raise BudgetExceeded(f"{self.scope} spend cap of ${self.cap_usd:g} reached")
        start = time.monotonic()
        message = self.client.messages.create(**call.params)
        self._store(call.key, call.model, message, time.monotonic() - start)
        return self._cached(call)

    def _complete_batch(self, calls: list[Call]) -> None:
        self._collect_batches()  # a run that was killed while waiting has already paid for these
        todo = {c.key: c for c in calls if self._cached(c) is None}
        if not todo:
            return
        estimate = self.estimate(calls)
        if self.spent() + estimate > self.cap_usd:
            raise BudgetExceeded(f"Batch would cost about ${estimate:.2f}; ${self.spent():.2f} of ${self.cap_usd:g} is spent")
        requests = [{"custom_id": k, "params": c.params} for k, c in todo.items()]
        for i in range(0, len(requests), 10_000):
            batch = self.client.messages.batches.create(requests=requests[i:i + 10_000])
            with self._db() as db:
                db.execute("INSERT INTO batches VALUES (?, ?)", (batch.id, self.scope))
            print(f"submitted {batch.id}: {batch.request_counts.processing} requests, about ${estimate:.2f} in total")
        self._collect_batches()
        if missing := sum(self._cached(c) is None for c in todo.values()):
            raise RuntimeError(f"{missing} batch requests failed. Finished ones are cached; run again to retry the rest.")

    def _collect_batches(self) -> None:
        with self._db() as db:
            ids = [i for (i,) in db.execute("SELECT id FROM batches WHERE scope = ?", (self.scope,))]
        for id_ in ids:
            while self.client.messages.batches.retrieve(id_).processing_status != "ended":
                time.sleep(30)
            for r in self.client.messages.batches.results(id_):
                if r.result.type == "succeeded":
                    if not self._has(r.custom_id):
                        self._store(r.custom_id, r.custom_id[:-41], r.result.message, None)
                else:
                    print(f"{id_} {r.custom_id[:12]}: {r.result.type}")
            with self._db() as db:
                db.execute("DELETE FROM batches WHERE id = ?", (id_,))

    def _has(self, key: str) -> bool:
        with self._db() as db:
            return db.execute("SELECT 1 FROM replies WHERE key = ?", (key,)).fetchone() is not None
