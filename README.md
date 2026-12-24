# Twiggy Genie

Food ordering for AI assistants: a commerce API, an MCP server and Genie, a web agent that uses the same MCP tools.

## Run locally

You need [uv](https://docs.astral.sh/uv/) and Docker.

```bash
cp .env.example .env   # then set JWT_SECRET; the file explains how
docker compose up -d --wait
uv sync
uv run python -m app.seed
uv run fastapi dev app/main.py
```

Open http://localhost:8000/docs to try the API.

## Get a test token

This creates a fresh user with the given profile and returns their bearer token:

```bash
curl -X POST http://localhost:8000/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
```

`diet` is `veg`, `jain`, `eggetarian` or `nonveg`. `budget` is optional. Send the token as `Authorization: Bearer <token>`.

## Test

```bash
uv run pytest
uv run ruff check .
```
