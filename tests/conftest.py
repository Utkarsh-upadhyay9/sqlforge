import itertools
import re
from types import SimpleNamespace as NS

import pytest

from pipeline.llm import LLM


class FakeClient:
    """Stands in for anthropic.Anthropic. `script(params)` returns the reply text for a request."""

    def __init__(self, script):
        self.script, self.requests, self.batch_store = script, [], {}
        self.messages = NS(create=self.create, batches=NS(create=self.batch, retrieve=self.retrieve, results=self.batch_store.get))

    def create(self, **params):
        self.requests.append(params)
        return NS(content=[NS(type="thinking", thinking=""), NS(type="text", text=self.script(params))],
                  usage=NS(input_tokens=1000, output_tokens=100), stop_reason="end_turn")

    def batch(self, requests):
        assert all(re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", r["custom_id"]) for r in requests)
        id_ = f"batch_{len(self.batch_store)}"
        self.batch_store[id_] = [
            NS(custom_id=r["custom_id"], result=NS(type="succeeded", message=self.create(**r["params"]))) for r in reversed(requests)
        ]
        return NS(id=id_, request_counts=NS(processing=len(requests)))

    def retrieve(self, id_):
        return NS(processing_status="ended")


@pytest.fixture
def make_llm(tmp_path):
    count = itertools.count()

    def make(script, cap=100.0, **kwargs):
        if isinstance(script, list):
            replies = iter(script)
            text = lambda params: next(replies)  # noqa: E731
        else:
            text = script
        kwargs.setdefault("cache", tmp_path / f"cache{next(count)}.sqlite")
        return LLM("test", cap, client=FakeClient(text), workers=1, **kwargs)

    return make
