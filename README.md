# Twiggy Genie

Twiggy lets you order food by chatting or speaking in English, Hindi or Hinglish, in our own web agent, Genie, or in any AI assistant that supports MCP.
Every route goes through the same backend, where code, not the prompt, blocks unsafe dishes, enforces budgets and refuses any order without a confirmed preview.
It is live, with 120 restaurants, 3,000 dishes and order tracking, and completed 39 of 40 sample tasks with no diet, allergen or budget violations.

- **Chat with Genie:** https://twiggy-genie-ct8h.onrender.com
- **MCP server:** `https://twiggy-genie-ct8h.onrender.com/mcp` (Streamable HTTP, bearer token)
- **How it works:** [ARCHITECTURE.md](ARCHITECTURE.md)

To get a token for the live server, use the command in [Get a test token](#get-a-test-token) with `https://twiggy-genie-ct8h.onrender.com` in place of `http://localhost:8000`.

## Test logins

Judges don't need to sign up. On the [live site](https://twiggy-genie-ct8h.onrender.com), either choose **Quick demo** for a fresh user with any profile, or log in with:

| Email | Password | Profile |
|---|---|---|
| `demo-veg@example.com` | `twiggy-demo` | Vegetarian, peanut allergy, Bengaluru, ₹500 |
| `demo-nonveg@example.com` | `twiggy-demo` | Non-vegetarian, no allergies, Hyderabad, ₹3,000 |

These two accounts are shared, so someone else's cart or chat may be there. For a private one, use Quick demo. For MCP, see [Get a test token](#get-a-test-token).

## Feature status

| Feature | Status | Where |
|---|---|---|
| M1 Sign up, log in, profile, per-user carts and orders | Done | [security.py](app/security.py), [users.py](app/routes/users.py) |
| M2 Search filters, delivery time, carts, order lifecycle, closed restaurants | Done | [catalogue.py](app/catalogue.py), [cart.py](app/cart.py), [orders.py](app/orders.py) |
| M3 MCP server with typed tools, tokens and confirmation ids | Done; tested with MCP Inspector and the official Python client | [mcp_server.py](app/mcp_server.py) |
| M4 Genie: edits over several messages, one clarifying question, preview before ordering | Done | [agent.py](app/genie/agent.py) |
| M5 Guardrails in code | Done | [safety.py](app/safety.py), [gate.py](app/genie/gate.py) |
| M6 Evals | Done: 39 of 40 | [Evals](#evals) |
| G1 Streaming replies with visible tool calls | Done | [chat.py](app/routes/chat.py) |
| G2 Remembers favourites from past orders | Done | [memory.py](app/genie/memory.py) |
| G3 Live order tracking in the chat | Done | [chat.py](app/routes/chat.py) |
| Bonus: voice in and out | Done; tested in Chrome and Brave | [voice.py](app/genie/voice.py), [app.js](app/static/app.js) |
| Bonus: Hinglish and Hindi | Done | [prompt.py](app/genie/prompt.py) |
| Bonus: suggestions by time of day | Done | [prompt.py](app/genie/prompt.py), [app.js](app/static/app.js) |
| Bonus: group orders, suggestions by weather | Not built | |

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

## AI usage log

**In the product:** Gemini 3.5 Flash-Lite chooses Genie's tool calls and writes its replies, with 3.1 Flash-Lite as the backup. The same models turn voice recordings into text.

**In development:** I made the product and technology decisions, set up the services (GitHub, Neon, Render, Gemini), reviewed the core ordering code (approval gate, agent loop and confirmation checks) and tested the live app. Claude Code was used as an AI coding assistant for planning, code, tests, documentation, evals and Git.

**Workflow:** feature branches with small commits, merged into `main`, which deploys automatically. The automated tests cover the safety rules, and the evals measure the agent.

Problems found by testing, and what changed:

| What went wrong | How it was found | Fix |
|---|---|---|
| Genie forgot a ₹150 limit and offered a ₹272 order | Evals | Code remembers the limit and the preview enforces it |
| The model sent invalid search options | Test runs | Simpler tool schemas |
| Replies sometimes took over 30 seconds | Timing the replies | A steadier model goes first, with a 10-second timeout |
| An English message was answered in Hinglish | A short trial run | Code detects the language |
| The microphone button did nothing, with no message | Trying the live site | The page records, and the server turns speech into text |
| The backup model invented an order from silence | Testing the voice fix | Silence is refused before a model hears it |
