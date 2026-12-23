"""SQLforge web app. Start with `make demo`.

Environment: SQLFORGE_DAILY_CAP_USD (default 2), SQLFORGE_CACHED_ONLY=1 to replay saved answers only,
SQLFORGE_PROXY_HOPS when hosted behind that many trusted proxies.
"""

import logging
import math
import os
import tempfile
import threading
import time
import uuid
from collections import OrderedDict, defaultdict, deque
from pathlib import Path
from typing import Literal

import anthropic
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app import samples
from app.uploads import MAX_UPLOAD_BYTES, BadUpload, save
from pipeline import sandbox, schema
from pipeline.core import Answer, result_key, solve
from pipeline.llm import LLM, BudgetExceeded
from router.model import Router

MAX_UPLOADS = 50
RATE_LIMITS = [(60, 20), (86_400, 300)]  # (window in seconds, requests per IP)
STATIC = Path(__file__).parent / "static"

log = logging.getLogger("sqlforge")
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(GZipMiddleware)
uploads: OrderedDict[str, Path] = OrderedDict()
upload_dir = tempfile.TemporaryDirectory(prefix="sqlforge-")
hits: defaultdict[str, deque] = defaultdict(deque)
lock = threading.Lock()
router = Router.load()


def daily_llm() -> LLM:
    return LLM("app", float(os.environ.get("SQLFORGE_DAILY_CAP_USD", "2")), period="%Y-%m-%d")


llm = daily_llm()


@app.middleware("http")
async def headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'self' https://huggingface.co"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


def client_ip(request: Request) -> str:
    """Each trusted proxy appends the address it saw, so only the last `hops` entries can be believed."""
    hops = int(os.environ.get("SQLFORGE_PROXY_HOPS", "0"))
    forwarded = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",") if p.strip()]
    if hops and len(forwarded) >= hops:
        return forwarded[-hops]
    return request.client.host if request.client else "unknown"


def rate_limit(request: Request) -> None:
    now = time.monotonic()
    with lock:
        if len(hits) > 10_000:
            for ip in [ip for ip, q in hits.items() if not q or now - q[-1] > RATE_LIMITS[-1][0]]:
                del hits[ip]
        times = hits[client_ip(request)]
        while times and now - times[0] > RATE_LIMITS[-1][0]:
            times.popleft()
        for window, allowed in RATE_LIMITS:
            if sum(now - t < window for t in times) >= allowed:
                raise HTTPException(429, "Too many requests from your address. Wait a minute and try again.")
        times.append(now)


def database(name: str) -> Path:
    path = samples.DATA / f"{name}.sqlite" if name in samples.SAMPLES else uploads.get(name)
    if path is None or not path.exists():
        raise HTTPException(404, "That database is no longer available. Upload it again.")
    return path


def tables(path: Path) -> list[dict]:
    return [{"name": t.name, "columns": [c.name for c in t.columns]} for t in schema.load(path)]


def cell(value):
    """JSON cannot carry blobs or infinities, and JavaScript rounds large integers."""
    if isinstance(value, bytes):
        return f"0x{value[:32].hex()}"
    if isinstance(value, float) and not math.isfinite(value) or isinstance(value, int) and abs(value) > 2**53:
        return str(value)
    return value


def result_json(r: sandbox.Result) -> dict:
    return {"columns": r.columns, "rows": [[cell(v) for v in row] for row in r.rows], "error": r.error,
            "truncated": r.truncated}


def payload(a: Answer) -> dict:
    keys = [None if c.result.error else result_key(c.result.rows) for c in a.candidates]
    return {
        "sql": a.sql, "result": result_json(a.result), "cost": a.cost, "seconds": a.seconds,
        "candidates": [{"sql": c.sql, "votes": c.votes, "error": c.result.error, "group": keys.index(k),
                        "repaired_from": c.repaired_from} for c, k in zip(a.candidates, keys)],
    }


class Ask(BaseModel):
    db: str
    question: str = Field(min_length=3, max_length=500)
    mode: Literal["baseline", "full", "auto"]


class Run(BaseModel):
    db: str
    sql: str = Field(max_length=sandbox.MAX_SQL_BYTES)


@app.get("/api/info")
def info() -> dict:
    return {
        "databases": [{"id": k, **v, "tables": tables(samples.DATA / f"{k}.sqlite")} for k, v in samples.SAMPLES.items()],
    }


@app.post("/api/ask", dependencies=[Depends(rate_limit)])
def ask(body: Ask) -> dict:
    path = database(body.db)
    if os.environ.get("SQLFORGE_CACHED_ONLY") != "1":
        try:
            config = samples.systems(router, body.question, path)[body.mode]
            return payload(solve(body.question, path, config, llm)) | {"saved": False}
        except BudgetExceeded:
            reason = "Today's API budget is used up."
        # A client without credentials raises TypeError rather than an AnthropicError.
        except (anthropic.AnthropicError, TypeError):
            log.exception("API call failed")
            reason = "The Claude API is not reachable."
    else:
        reason = "The demo is running on saved answers."
    if answer := samples.saved().get(samples.key(body.db, body.mode, body.question)):
        return answer | {"saved": True}
    raise HTTPException(503, f"{reason} Only the suggested questions with a saved answer work right now; you can still edit and run SQL.")


@app.post("/api/run", dependencies=[Depends(rate_limit)])
def run(body: Run) -> dict:
    return result_json(sandbox.run(database(body.db), body.sql))


@app.post("/api/upload", dependencies=[Depends(rate_limit)])
async def upload(request: Request, name: str = "data.csv") -> dict:
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, f"Files can be at most {MAX_UPLOAD_BYTES // 1_000_000} MB.")
    id_ = uuid.uuid4().hex
    path = Path(upload_dir.name) / f"{id_}.sqlite"
    try:
        await run_in_threadpool(save, bytes(data), name, path)
    except BadUpload as e:
        raise HTTPException(400, str(e)) from e
    with lock:
        uploads[id_] = path
        while len(uploads) > MAX_UPLOADS:
            uploads.popitem(last=False)[1].unlink(missing_ok=True)
    return {"id": id_, "label": Path(name).name[:80], "questions": [], "tables": tables(path)}


app.mount("/", StaticFiles(directory=STATIC, html=True))
