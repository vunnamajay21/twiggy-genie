# Twiggy Genie

Food ordering for AI assistants: a commerce API, an MCP server and Genie, a web agent that uses the same MCP tools.

- **Chat with Genie:** https://twiggy-genie-ct8h.onrender.com
- **MCP server:** `https://twiggy-genie-ct8h.onrender.com/mcp` (Streamable HTTP, bearer token)
- **How it works:** [ARCHITECTURE.md](ARCHITECTURE.md)

To get a token for the live server, use the command in [Get a test token](#get-a-test-token) with `https://twiggy-genie-ct8h.onrender.com` in place of `http://localhost:8000`.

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

- "something spicy", then "make it two", then "swap it for something less spicy"
- "something spicy under 300", then "make it two" (300 covers the whole order, so Genie checks with you first)
- "kuch teekha khana hai, 250 ke andar"
- "something nice" (Genie asks one question)
- the microphone button: speak in English or Hindi, tap it again, check the words, then send

Genie shows each tool call as it happens, keeps the cart panel live, and follows the order until it is delivered. It can use Gemini, Groq or both: `GENIE_MODELS` lists the models to try in order, and the next one takes over when one is busy.

**Bonus features, all live:**

- **Voice, in and out.** Gemini turns the recording into text, and the browser reads the answer aloud. Tested in Chrome and Brave.
- **Hinglish and Hindi.** Genie answers in the language of the message, and understands "haan, kar do" as a yes.
- **Time of day.** Suggestions change between breakfast, lunch, snacks and dinner.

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

## Evals

[evals/run.py](evals/run.py) sends all 40 sample intents to Genie over HTTP, like the web page does. A scripted customer answers follow-up questions and says yes, and each order is checked against the raw data files, not with the app's own safety code.

Results from the live server on 26 December 2026:

| Measure | Result |
|---|---|
| Task success | **39 of 40** (98%) |
| Constraint violations | **0** |
| Tool calls per task | 4.4 |
| Time per reply | 5.6 s median, 18.0 s at the 95th percentile |
| Model cost per task | $0.0071 at paid prices |

| Intent | Passed | What went wrong |
|---|---|---|
| order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian | 1 of 1 | - |
| get me a light jain lunch | 1 of 1 | - |
| I want prawn curry | 1 of 1 | - |
| something nice | 1 of 1 | - |
| order 10 paneer biryanis for the office | 1 of 1 | - |
| order from Spice House 7, whatever they recommend | 1 of 1 | - |
| a vegetarian dinner without dairy under 350 | 5 of 5 | - |
| chicken biryani for two | 5 of 5 | - |
| jain food, gluten free | 5 of 5 | - |
| chinese food, I am allergic to soy | 5 of 5 | - |
| make it two | 5 of 5 | - |
| egg fried rice please | 5 of 5 | - |
| a dessert under 150 | 3 of 4 | #34: never reached a preview |

- **#34 can't be met.** No open restaurant in Hyderabad sells a vegetarian, nut-free dish for ₹150 or less; the cheapest is ₹184. It still counts as a failure.
- **What the evals changed.** In the first run (also 39 of 40), #34 ended with a ₹272 order: the model had forgotten the ₹150 limit two messages later. Code now remembers the limit, and the preview refuses a higher total. In the run above Genie kept to the limit but wrongly said restaurants were closed, so an empty search now explains itself. That last change came after this run.
- **Times** leave out 755 seconds spent waiting for the free Gemini plan's limit of 15 requests a minute. 3 conversations were restarted because no model answered in time.
- **Cost** is what the tokens would cost on the paid plan. The run itself was free.

Every conversation is in [evals/results/latest.json](evals/results/latest.json). To run it again, with the app running (about 10 minutes and 200 model requests):

```bash
uv run python -m evals.run
```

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
