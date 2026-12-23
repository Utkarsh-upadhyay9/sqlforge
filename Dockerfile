FROM python:3.12-slim
RUN pip install --no-cache-dir uv && useradd -m -u 1000 app
WORKDIR /app
RUN chown app /app
USER app
COPY --chown=app pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev
# Fetch the embedding model now, so a sleeping host does not need the network to wake up.
RUN uv run --no-sync python -c "from model2vec import StaticModel; StaticModel.from_pretrained('minishlab/potion-base-8M')"
COPY --chown=app pipeline ./pipeline
COPY --chown=app router ./router
COPY --chown=app app ./app
COPY --chown=app data/harbor.sqlite data/library.sqlite ./data/
ENV SQLFORGE_PROXY_HOPS=1 HF_HUB_OFFLINE=1
EXPOSE 7860
CMD ["sh", "-c", "uv run --no-sync uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-7860}"]
