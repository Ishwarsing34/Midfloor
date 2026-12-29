FROM ghcr.io/astral-sh/uv:python3.13-bookworm-slim
WORKDIR /srv
ENV UV_COMPILE_BYTECODE=1 PYTHONUNBUFFERED=1
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev
COPY *.py ./
RUN useradd --create-home runner
USER runner
CMD [".venv/bin/python", "-m", "livekit.agents", "start", "main.py"]
