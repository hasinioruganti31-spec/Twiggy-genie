# Twiggy Genie — Architecture

## System Overview

REST routes (`/api/*`) and MCP tools (`/mcp`) call **one shared service layer**, ensuring every safety rule, ETA calculation, and confirmation invariant is enforced in a single place regardless of whether a request originates from the Genie web app, Claude Desktop, Cursor, or an automated test harness.

```mermaid
flowchart LR
    subgraph Clients["Clients"]
        Web["React + Vite Web App"]
        MCPClient["External MCP Client (Claude / Cursor / Inspector)"]
    end

    subgraph App["FastAPI Single Service"]
        API["REST Routes (/api/*)"]
        Agent["LangGraph Genie Agent (Gemini / Groq)"]
        MCP["MCPServer Streamable HTTP (/mcp)"]
        Auth["Bearer Auth Middleware (SHA-256 token hash)"]
        Svc["Shared Service Layer (search, eta, cart, confirmation, orders, simulator)"]
        Guard["Guardrails (diet, allergens, budget, untrusted_text)"]
    end

    DB[("SQLite (local) / Postgres Neon (prod)")]

    Web --> API
    API --> Agent
    Agent --> MCP
    MCPClient --> Auth
    Auth --> MCP
    API --> Svc
    MCP --> Svc
    Svc --> Guard
    Svc --> DB
```

## Data Model

```mermaid
erDiagram
    USERS ||--o{ AUTH_TOKENS : has
    USERS ||--|| CARTS : owns
    USERS ||--o{ CONFIRMATIONS : creates
    USERS ||--o{ ORDERS : places
    USERS ||--o{ CHAT_SESSIONS : has
    RESTAURANTS ||--o{ DISHES : serves
    CARTS ||--o{ CART_ITEMS : contains
    DISHES ||--o{ CART_ITEMS : referenced_by
    ORDERS ||--o{ ORDER_ITEMS : contains
    CHAT_SESSIONS ||--o{ CHAT_MESSAGES : records
```

## Security & Guardrail Layers (Defense in Depth)

1. **Per-user isolation:** Every cart, confirmation, order, and chat session carries `user_id`. Auth tokens are stored solely as HMAC-SHA256 hashes. `/mcp` validates the Bearer token inside ASGI middleware and binds the user ID via a request-scoped `ContextVar`.
2. **Untrusted text isolation:** Raw restaurant descriptions are flagged and sanitized at seed time (`untrusted_text.py`) across 3 attack categories: address override (`R023`, `R058`, `R118`), pre-approval hijack (`R041`, `R096`, `R111`), and competitor closure claims (`R007`, `R077`). API responses, MCP tools, and the LLM prompt receive only synthesized factual summaries.
3. **Dietary & allergen enforcement:** Checked in `search_restaurants`, `get_menu`, `add_to_cart`, `preview_order`, and `place_order`. Restrictions mentioned in chat are persisted monotonically (only stricter, never looser).
4. **Confirmation & high-value gating:**
   - `place_order` requires a server-issued `confirmation_id` from `preview_order`, bound to `(user_id, cart_id, restaurant_id, items_snapshot, total_amount, delivery_address)`, 10-minute TTL, single-use.
   - Carts exceeding ₹2,000 always fail the **first** `place_order` call with `HIGH_VALUE_CONFIRMATION_REQUIRED`, advancing `high_value_step` from `0 → 1` and demanding a second explicit confirmation.
   - Inside LangGraph (`_check_place_order_gate`), `place_order` cannot run in the same turn as `preview_order` and requires explicit approval phrasing in a new user message.

## Key Trade-offs

| Decision | Trade-off | Rationale |
|---|---|---|
| SQLite default + async Postgres support | Slightly more URL normalization code | Zero-friction local testing while deploying cleanly on Neon/Supabase Postgres |
| In-process MCP tool calls from Genie agent | Shares process memory with FastAPI | Avoids HTTP self-call deadlocks in single-worker containers while executing the exact registered `MCPServer` handlers |
| Timestamp-derived order simulator | Status updates on read/poll (SSE polls every 2s) | Stateless, crash-safe, works seamlessly across horizontal restarts without background cron jobs |
| PBKDF2-SHA256 from Python stdlib | Slightly slower than Argon2 C bindings | Zero native wheel issues on Windows/Linux containers and battle-tested password hashing |
| Strict `stateless_http=True` on `/mcp` | No sticky session affinity needed | Works reliably with Claude Desktop, Cursor, MCP Inspector, and automated eval harnesses |
