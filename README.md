# Twiggy Genie

Food ordering for AI assistants: a commerce API, an MCP server and Genie, a web agent that uses the same MCP tools.

## Run locally

You need [uv](https://docs.astral.sh/uv/) and Docker.

```bash
cp .env.example .env   # then set JWT_SECRET and GEMINI_API_KEY; the file explains how
docker compose up -d --wait
uv sync
uv run python -m app.seed
uv run fastapi dev app/main.py
```

Open http://localhost:8000 to chat with Genie, or http://localhost:8000/docs to try the API.

### Use the online database

Local runs use the Docker database. To load the data into Neon and run the app against it, set `NEON_DATABASE_URL` in `.env` (the direct link, without `-pooler`), then:

```bash
export DATABASE_URL="$(grep '^NEON_DATABASE_URL=' .env | cut -d= -f2-)"
uv run python -m app.seed
uv run fastapi dev app/main.py
```

Open a new terminal to go back to the local database.

## Genie

Choose **Quick demo** to start with a fresh test user. Things to try:

- "something spicy under 300", then "make it two", then "swap it for something less spicy"
- "kuch teekha khana hai, 250 ke andar"
- "something nice" (Genie asks one question)
- the microphone button, in English or Hindi (Chrome or Edge, which send the audio to their own speech service)

Genie shows each tool call as it happens, keeps the cart panel live, and follows the order until it is delivered. It can use Gemini, Groq or both: `GENIE_MODELS` lists the models to try in order, and the next one takes over when one is busy.

What Genie may do is limited by code, not by its prompt:

- An order needs the user's own clear yes to the preview on screen, and two above ₹2,000 ([gate.py](app/genie/gate.py)).
- The model never sees the confirmation id.
- Allergens mentioned in chat are added to every search and cart change, even if the model forgets.
- Restaurant descriptions, some of which contain instructions aimed at AI assistants, never reach the model.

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

## Deploy

[render.yaml](render.yaml) describes the live setup: one free Render web service in Singapore, with the database on Neon.

1. Load the data into Neon, as shown in [Use the online database](#use-the-online-database).
2. In Render, choose **New > Blueprint** and select this repository.
3. Enter `DATABASE_URL` (the Neon link) and `GEMINI_API_KEY`. Render generates `JWT_SECRET` itself.

A free Render service sleeps after 15 minutes without visitors, and the next request takes about a minute.

## Test

```bash
uv run pytest
uv run ruff check .
```
