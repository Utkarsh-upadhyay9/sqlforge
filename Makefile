.PHONY: setup test data demo samples

setup:
	uv sync

test:
	uv run pytest -q

data:            ## Spider (about 1.7 GB unpacked) and BIRD dev (about 1.4 GB)
	uv run python -m eval.download

demo:            ## http://localhost:8000
	uv run uvicorn app.main:app --port 8000

samples:         ## save answers to the sample questions for cached mode (needs credentials)
	uv run python -m app.samples
