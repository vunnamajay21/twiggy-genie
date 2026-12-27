# Architecture

Twiggy is one Python (FastAPI) service with a Postgres database. It offers the same food-ordering features in three ways: a REST API, an MCP server, and Genie, a web chat agent.

```mermaid
flowchart LR
    Page[Genie web page] -->|chat, SSE| Genie[Genie agent loop]
    Page -->|cart buttons, tracking| REST[REST API]
    Page -->|voice recording| REST
    Genie <-->|OpenAI format| LLM[Gemini]
    REST -->|speech to text| LLM
    Genie -->|MCP, user's token| MCP[MCP server /mcp]
    Other[Claude, Cursor, any MCP client] -->|MCP, user's token| MCP
    REST --> Rules[Shared rules: search, cart, orders, safety]
    MCP --> Rules
    Rules --> DB[(Postgres)]
```

**The main idea: every path goes through the same rules.** The REST routes and MCP tools hold no logic. They find the user from the bearer token and call the shared functions, so an assistant can't do anything the API would refuse. Genie has no shortcut either: it is an MCP client of our own server.

## Where things are

| Part | Files |
|---|---|
| Accounts, tokens, profile | [security.py](app/security.py), [routes/users.py](app/routes/users.py) |
| Search and menus | [catalogue.py](app/catalogue.py), [travel.py](app/travel.py) |
| Cart, orders and the order simulator | [cart.py](app/cart.py), [orders.py](app/orders.py) |
| Diet and allergen rules | [safety.py](app/safety.py) |
| MCP tools | [mcp_server.py](app/mcp_server.py) |
| Genie: loop, approval gate, model client, prompt | [genie/](app/genie) |
| Web page | [static/](app/static) |
| Evals | [evals/run.py](evals/run.py) |

## Data model

- `users`: login, address, diet, allergens and usual budget.
- `restaurant`, `dish`: the supplied dataset.
- `cart_item`: one row per user and dish.
- `order_preview`: exactly what the user was shown. **Its id is the confirmation id.**
- `orders`, `order_item`: copies of names and prices, so old orders stay correct when a menu changes.
- `chat`: the conversation, any allergens and spending limit mentioned in it, and the preview waiting for a yes.

## Placing an order

```mermaid
sequenceDiagram
    participant U as User
    participant G as Genie (code)
    participant L as Model
    participant M as MCP server
    U->>G: something spicy under 300
    G->>L: message, profile, cart, tools
    L->>G: search, add_to_cart, preview_order
    G->>M: runs each tool as this user
    M-->>G: preview and confirmation id
    G-->>L: preview without the id
    G-->>U: preview card
    U->>G: yes
    Note over G: Code checks that the message is a clear yes
    L->>G: place_order
    G->>M: place_order with the stored id
    M->>M: id valid, unused, unexpired? cart unchanged?
    M-->>U: order placed, live tracking starts
```

### Why the confirmation id lives in code

A prompt is a request, and a model can misread it, forget it or be tricked. A confirmation id is a database row that only `preview_order` can create. It is random, belongs to one user, expires after 10 minutes, works once, and is tied to the exact dishes, prices and address. If any of those change, the order is refused.

For other MCP clients, the server can prove that a preview happened, but not that a person said yes. Genie closes that gap, because it can see the user's own message. [gate.py](app/genie/gate.py) reads it, and the model never receives the id. "Yes, but make it two" is not a yes.

## Guardrails

| Risk | What stops it | Enforced in |
|---|---|---|
| Allergen or diet broken | Checked when searching, adding, previewing and placing | Code, all clients |
| Allergen only mentioned in chat | Code reads it from the message and adds it to every later tool call | Code, Genie |
| Spending limit forgotten later in the chat | Code remembers "under 150" until the user changes it; the preview refuses a higher total | Code, Genie; `max_total` for other clients |
| Order without approval | Confirmation id, and a clear yes in the user's own words | Code |
| Total above ₹2,000 | Refused until confirmed again; Genie counts two yeses in a row | Code |
| Instructions hidden in restaurant descriptions | Descriptions never leave the database, so no model reads them | Code, all clients |
| Another user's cart or order | No tool accepts a user id; the token decides | Code, all clients |
| Double order from a repeated request | One order per confirmation id, enforced by the database | Database |

## How Genie decides to ask or act

It **acts** when the message names at least one thing to search for: a dish, a cuisine, a taste, a diet, or a meal with a limit. It **asks** one question when there is nothing to go on, such as "something nice". Acting early is safe because nothing is ordered before the preview and the yes. If the wanted dish is unavailable or unsafe, Genie says why and offers alternatives instead of swapping it silently.

This choice is made by the model, guided by the prompt. Code supports it with facts the model would otherwise have to fetch or guess: the current cart, the profile, the time, and the language to answer in.

## Trade-offs

- **Our own agent loop, no framework.** It is short, and it let us put the approval gate exactly where tools are run. The cost: we maintain streaming, retries and switching models ourselves.
- **Plain JSON schemas for the model.** References and "or null" types are flattened, because the model sent invalid values with the originals.
- **Two models.** If one is busy, fails or is silent for 10 seconds, the next takes over.
- **Voice goes through our server.** Speech recognition built into browsers doesn't work in all of them, so the page records and Gemini writes down the words. Silence is refused in code, because a model given silence once invented an order. The words wait in the message box, so a misheard "yes" can't place an order. The cost: one more tap, about 3 seconds and one more model request.
- **No background worker.** An order's status is worked out from the time since it was placed, so a restart or sleeping server loses nothing. The cost: a real restaurant's updates would need a different design.
- **Stateless MCP.** Any request can be answered after a restart, without a session.
- **Delivery time** is cooking time plus travel: straight-line distance × 1.3 for roads, at 25 km/h.

## Known limits

- Genie allows one message at a time per user, tracked in memory, so it must run as a single process.
- The simulator is not a real restaurant: orders always succeed.
- Dishes list only seven allergens. For any other, Genie warns that they can't be confirmed safe.
- Opening hours are shown, but only the dataset's `is_open` flag decides whether a restaurant takes orders.
- Free hosting sleeps when idle, and the free model plan allows 15 requests a minute per model.
