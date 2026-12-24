# Twiggy Genie

Food ordering for AI assistants: a commerce API, an MCP server and Genie, a web agent that uses the same MCP tools.

## Run locally

You need [uv](https://docs.astral.sh/uv/) and Docker.

```bash
cp .env.example .env
docker compose up -d --wait
uv sync
uv run python -m app.seed
uv run fastapi dev app/main.py
```

Open http://localhost:8000/docs to try the API.

## Test

```bash
uv run pytest
uv run ruff check .
```
