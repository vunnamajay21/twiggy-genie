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

## Connect an MCP client

The server is at `/mcp` (Streamable HTTP). Every request needs a bearer token, and the token decides whose cart and orders are used. Get one from the step above.

**MCP Inspector:** run `npx @modelcontextprotocol/inspector`, choose **Streamable HTTP**, enter `http://localhost:8000/mcp`, and add the header `Authorization: Bearer <token>`.

**Claude Code:**

```bash
claude mcp add --transport http twiggy http://localhost:8000/mcp --header "Authorization: Bearer <token>"
```

**Cursor** (`.cursor/mcp.json`):

```json
{
  "mcpServers": {
    "twiggy": {
      "url": "http://localhost:8000/mcp",
      "headers": { "Authorization": "Bearer <token>" }
    }
  }
}
```

| Tool | What it does |
|---|---|
| `search_restaurants` | Finds dishes that are safe for the user, with filters |
| `get_menu` | Shows a full menu, with the reason any dish is blocked |
| `add_to_cart` | Adds a dish after checking diet, allergens and opening status |
| `update_cart_item` | Sets a quantity, or removes a dish with 0 |
| `view_cart` | Shows the cart, total, delivery time and any problems |
| `preview_order` | Returns the order summary and a confirmation id |
| `place_order` | Orders, only with a valid confirmation id |
| `track_order` | Shows an order's status and history |
| `cancel_order` | Cancels before the restaurant starts cooking |

## Test

```bash
uv run pytest
uv run ruff check .
```
