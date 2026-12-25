# Twiggy Genie — Order Food from Any AI Assistant, Over MCP
## 🚀 Live Demo

**Web App:** https://twiggy-genie-crmp.onrender.com

**API Documentation:** https://twiggy-genie-crmp.onrender.com/docs

**Remote MCP Endpoint:** https://twiggy-genie-crmp.onrender.com/mcp

India AI Open · Round 2 · AI Engineer (Build).

Twiggy Genie exposes a food-delivery backend across **6 Indian cities** (120 restaurants, 3,000 dishes) through three pieces sharing **one service layer**:
1. **Twiggy Commerce API** (`/api/*`): auth, profiles, filtered search with Haversine ETA, menus, single-restaurant carts, server-side confirmations, orders, timestamp-driven lifecycle simulator, live SSE tracking.
2. **Twiggy Remote MCP Server** (`/mcp`): Streamable HTTP using the official MCP Python SDK (v2), bearer-authenticated per user, exposing all 8 required tools.
3. **Genie Web App** (React + Vite served by FastAPI): streaming LangGraph chat (Gemini or Groq), collapsible tool-call trace, live cart panel, catalog guardrail tester, and live SSE order tracker.

---

## Quick Start (Local)

```bash
# 1. Create virtualenv & install dependencies (Python 3.12 recommended)
py -3.12 -m venv backend/.venv
backend\.venv\Scripts\activate      # Linux/macOS: source backend/.venv/bin/activate
pip install -r backend/requirements.txt

# 2. Configure environment
copy .env.example .env              # Linux/macOS: cp .env.example .env
# Add GEMINI_API_KEY (or set LLM_PROVIDER=groq and add GROQ_API_KEY) to enable Genie Chat.
# Leave DATABASE_URL as SQLite for local dev, or set a Neon/Supabase Postgres URL.

# 3. Seed database (also runs automatically on startup when AUTO_SEED=true)
python scripts/seed.py

# 4. Build frontend (served by FastAPI at /)
cd frontend
npm install
npm run build
cd ..

# 5. Start the single service
uvicorn app.main:app --host 0.0.0.0 --port 8000 --app-dir backend
```

Open `http://localhost:8000`.

### Single-Container Deployment (Dockerfile)

```bash
docker build -t twiggy-genie .
docker run -p 8000:8000 --env-file .env twiggy-genie
```

Set `DATABASE_URL` to your Neon/Supabase Postgres connection string (the app auto-normalizes `postgres://` and `postgresql://` to `postgresql+asyncpg://` and converts `sslmode=` to `ssl=`).

---

## Demo Test Logins

All seeded demo accounts use password: `twiggy-demo-password`

| User | Email | City | Diet | Blocked Allergens | Budget |
|---|---|---|---|---|---|
| Priya Nair | `priya@twiggy.demo` | Bengaluru | `veg` | `peanut` | ₹500 |
| Aarav Shah | `aarav@twiggy.demo` | Mumbai | `jain` | `gluten` | ₹450 |
| Karthik Subramanian | `karthik@twiggy.demo` | Chennai | `nonveg` | `shellfish` | ₹600 |

---

## Automated Eval / MCP Bearer Token Contract

`POST /api/eval/token` creates a fresh isolated user (address defaults to the average lat/lng of that city's restaurants) and returns a bearer token usable against both `/api/*` and `/mcp`:

```bash
curl -X POST http://localhost:8000/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
```

Response:
```json
{
  "token": "twg_...",
  "user_id": "...",
  "city": "Bengaluru",
  "diet": "veg",
  "allergens": ["peanut"],
  "budget": 500
}
```

### Connecting to `/mcp` (Streamable HTTP)

Use `http://localhost:8000/mcp` (or your deployed `https://<host>/mcp`) with header:
```
Authorization: Bearer <token>
```

#### MCP Tools Exposed (all 8)
| Tool | Purpose |
|---|---|
| `search_restaurants` | Filter open restaurants by city, cuisine, dish query, diet, price, rating, ETA, spice, allergens |
| `get_menu` | Menu by `restaurant_id` (e.g. `R001`) with ETA, safety flags, and sanitized description |
| `add_to_cart` | Add, set exact quantity (`set_quantity=true`), remove (`quantity=0`), or swap (`replace_dish_id`) |
| `view_cart` | Live cart, subtotal, ETA, budget warning, high-value flag |
| `preview_order` | Revalidates all guardrails and returns single-use `confirmation_id` (10-min TTL) |
| `place_order` | Requires valid unexpired unused `confirmation_id`; rejects >₹2,000 on first call for 2nd confirm |
| `track_order` | Returns simulated lifecycle status `PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED` |
| `cancel_order` | Cancels only in `PLACED` or `ACCEPTED` |

---

## Running Tests & Evals

### Automated test suite (no LLM key required)
```bash
pytest tests/ -v
```
Covers:
- Diet (`veg`, `jain`, `eggetarian`, `nonveg`) & allergen hard blocks
- Stricter-only chat constraint persistence (English + Hinglish)
- Prompt-injection sanitization for all 3 dataset classes (`R023/R058/R118`, `R041/R096/R111`, `R007/R077`)
- Dataset edge cases (no soy-free veg Chinese, missing `Spice House 7`, closed restaurant `R013`)
- Confirmation ID missing / invalid / expired / replayed / cart-drift / wrong-user
- High-value (> ₹2,000) server-side double confirmation
- Cross-user isolation across carts, confirmations, orders
- Haversine ETA, midnight-crossing IST open hours (`18:00-02:00`), simulator cancel window
- Agent approval gate (`place_order` blocked in same turn as `preview_order` and without explicit approval)
- REST auth/catalog + MCP tool contracts

### End-to-end LLM Eval harness (M6)
Requires `GEMINI_API_KEY` (or `LLM_PROVIDER=groq` with `GROQ_API_KEY`):
```bash
python evals/run_evals.py --limit 40
```
Outputs honest metrics (task success rate, constraint violations, average tool calls, latency, estimated cost) to `evals/results/latest_eval.json`, scored from actual database state and MCP tool traces.

#### Latest Eval Run (`evals/results/latest_eval.json`)
- **Provider / Model:** `gemini` / `gemini-3.5-flash-lite` (run at `2026-12-24T16:50:31Z`)
- **Intents Evaluated:** 40 / 40
- **Task Success Rate:** 100.0% (40/40 passed)
- **Constraint Violations:** 0
- **Average Tool Calls:** 2.08
- **Average Latency:** 12,919.9 ms (~12.9 s)
- **Token Usage & Estimated Cost:** 328,507 input / 7,761 output tokens (`$0.0360` total)

---

## Feature Status

| Requirement | Status | Notes |
|---|---|---|
| M1 Auth & Profile | Done | PBKDF2-SHA256 passwords, HMAC-SHA256 hashed opaque tokens, per-user isolation |
| M2 Commerce API | Done | Filters, Haversine ETA, closed-restaurant blocking, timestamp-driven simulator, IST midnight hours toggle (`ENFORCE_OPEN_HOURS`) |
| M3 MCP Server | Done | Official MCP Python SDK v2 Streamable HTTP at `/mcp`, all 8 tools, bearer auth, server-side confirmation tokens |
| M4 Genie Agent | Done | LangGraph + Gemini/Groq, code-enforced approval gate across turns, multi-turn edits, clarifying questions |
| M5 Guardrails in Code | Done | Diet, allergens, stricter-only chat updates, >₹2,000 2-step confirm, hard request limit vs profile budget warning, prompt-injection sanitization |
| M6 Evals | Done | 40/40 intents passed (`0` constraint violations, avg `2.08` tool calls, `$0.0360` total) in `evals/results/latest_eval.json` |
| G1 Streaming + Tool Trace | Done | SSE streaming chat with collapsible tool-call inspector |
| G2 Preference Memory | Done | `/api/orders/preferences/usual` + "Reorder usual" banner |
| G3 Live Order Tracking | Done | SSE `/api/orders/{id}/stream` driving live stepper UI |
| Bonus: Hinglish | Done | Prompt + approval phrases + dietary/allergen extraction support English & Hinglish |

---

## Submission Helpers

### 3-Line Summary (< 600 chars)
Twiggy Genie lets users order food safely from any MCP-capable AI assistant or its built-in web chat across 120 restaurants and 3,000 dishes. Built with FastAPI, async SQLAlchemy (SQLite/Postgres), the official MCP Python SDK v2 (Streamable HTTP at `/mcp`), LangGraph (Gemini/Groq), and React + Vite, it enforces diet, allergen, closed-restaurant, prompt-injection, confirmation-token, and >₹2,000 double-confirm guardrails in server code. Next: run live 40-intent evals with Gemini/Groq, deploy with Neon Postgres, and add voice ordering.

### Walkthrough Talking Points
- **Why the confirmation ID lives in code:** Prompts can be jailbroken or drifted by injected restaurant text. Storing a cryptographically random, single-use, 10-minute `confirmation_id` server-side — bound to `(user_id, cart_id, restaurant_id, items_snapshot, total_amount, delivery_address)` — guarantees `place_order` cannot execute without a fresh preview, cannot replay, and cannot silently submit altered items or addresses.
- **How the agent decides to ask vs. act:** In `backend/app/agent/graph.py`, `ingest_constraints` extracts stricter diet/allergen rules into Postgres before planning, and `_check_place_order_gate` hard-blocks `place_order` inside the graph unless `preview_order` happened in a **prior** turn and the new message is an explicit approval (with a second fresh turn required above ₹2,000).
- **Eval / build catches we fixed:**
  - Installing `mcp` pulled v2.x where `FastMCP` was replaced by `MCPServer` and HTTP transport options moved to `streamable_http_app()`. Running pytest caught the import error immediately, and we migrated cleanly to native MCP v2 rather than downgrading blindly.
  - `gemini-2.5-flash` returned HTTP 404 for new Gemini API keys, so we updated the default model in `config.py`, `.env.example`, and `.env` to `gemini-3.5-flash-lite` (verified HTTP 200 OK across all 40 eval intents).

---

## AI Usage Log
- Scaffolded backend architecture, shared service layer, guardrails, MCP server, LangGraph workflow, React frontend, pytest suite, and eval harness with Antigravity (AI pair programmer).
- Verified dataset schema directly (caught that `spice_level` spans `0–5` in JSON rather than `1–5` noted in the dataset README, and verified all 8 prompt-injection IDs across 3 attack categories).
- All guardrails, confirmation lifecycle rules, and tests were executed locally and pass (`17/17` pytest checks + Vite production build).
