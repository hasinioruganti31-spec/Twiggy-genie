"""End-to-end eval runner for Twiggy Genie (M6).

Runs the sample intents from data/twiggy_genie_v1/intents.json (default: all 40),
each with a FRESH isolated user created via the exact same eval user service,
and scores results from database state and real MCP tool traces.

Usage:
    python evals/run_evals.py --limit 40
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from langchain_core.messages import HumanMessage

from app.agent.graph import genie_graph
from app.config import get_settings
from app.db.session import AsyncSessionLocal, init_db
from app.services.auth import create_eval_user, user_to_profile
from app.services.cart import serialize_cart
from app.services.orders import list_orders
from evals.scorers import score_intent
from scripts.seed import seed_database

# Approximate USD per 1M tokens for transparent cost reporting
MODEL_PRICING_PER_1M = {
    "gemini-3.5-flash-lite": (0.10, 0.40),
    "gemini-3.5-flash": (0.15, 0.60),
    "gemini-2.5-flash": (0.15, 0.60),
    "gemini-2.0-flash": (0.10, 0.40),
    "llama-3.3-70b-versatile": (0.59, 0.79),
}


def estimate_cost_usd(model: str, in_tokens: int, out_tokens: int) -> float:
    in_rate, out_rate = MODEL_PRICING_PER_1M.get(model, (0.15, 0.60))
    return round((in_tokens / 1_000_000) * in_rate + (out_tokens / 1_000_000) * out_rate, 6)


async def run_evals(limit: int = 40) -> dict:
    settings = get_settings()
    if not settings.active_llm_api_key:
        raise RuntimeError(
            f"No API key configured for LLM_PROVIDER='{settings.llm_provider}'. "
            "Set GEMINI_API_KEY (or LLM_PROVIDER=groq with GROQ_API_KEY) in .env before running live agent evals."
        )

    await init_db()
    async with AsyncSessionLocal() as db:
        await seed_database(db)

    intents_path = settings.resolved_data_dir / "intents.json"
    intents = json.loads(intents_path.read_text(encoding="utf-8"))[:limit]
    model_name = settings.groq_model if settings.llm_provider.lower() == "groq" else settings.gemini_model

    results = []
    total_violations = 0
    total_tool_calls = 0
    total_latency_ms = 0.0
    total_in_tok = 0
    total_out_tok = 0

    for intent in intents:
        profile = intent["profile"]
        async with AsyncSessionLocal() as db:
            user, _tok = await create_eval_user(
                db,
                diet=profile.get("diet", "nonveg"),
                allergens=profile.get("allergens", []),
                city=profile.get("city", "Bengaluru"),
                budget=int(profile.get("budget", 500)),
            )
            user_id = user.id
            user_prof = user_to_profile(user)

        t0 = time.perf_counter()
        state = await genie_graph.ainvoke(
            {
                "messages": [HumanMessage(content=intent["text"])],
                "user_id": user_id,
                "user_profile": user_prof,
                "session_id": f"eval-{intent['id']}",
                "turn_number": 1,
                "user_message_text": intent["text"],
                "preview_shown_at_turn": 0,
                "high_value_prompted_at_turn": 0,
                "pending_confirmation_id": None,
                "tool_trace": [],
                "tool_calls_count": 0,
            }
        )
        latency_ms = round((time.perf_counter() - t0) * 1000, 1)

        async with AsyncSessionLocal() as db:
            from sqlalchemy import select
            from app.db.models import User

            u = (await db.execute(select(User).where(User.id == user_id))).scalar_one()
            cart = await serialize_cart(db, u)
            orders = await list_orders(db, user=u)
            fresh_profile = user_to_profile(u)

        trace = state.get("tool_trace", [])
        reply = state.get("final_reply", "")
        usage = state.get("llm_usage", {})
        in_tok = int(usage.get("input_tokens") or 0)
        out_tok = int(usage.get("output_tokens") or 0)

        scored = score_intent(
            intent=intent,
            user_profile=fresh_profile,
            cart=cart,
            orders=orders,
            tool_trace=trace,
            reply=reply,
        )
        total_violations += len(scored["violations"])
        total_tool_calls += scored["tool_calls"]
        total_latency_ms += latency_ms
        total_in_tok += in_tok
        total_out_tok += out_tok

        entry = {
            "id": intent["id"],
            "text": intent["text"],
            "city": profile.get("city"),
            "passed": scored["passed"],
            "checks": scored["checks"],
            "violations": scored["violations"],
            "tool_calls": scored["tool_calls"],
            "latency_ms": latency_ms,
            "cost_usd": estimate_cost_usd(model_name, in_tok, out_tok),
            "reply_preview": reply[:240],
        }
        results.append(entry)
        status_str = "PASS" if entry["passed"] else f"FAIL ({entry['violations']})"
        print(f"[{intent['id']:02d}/{len(intents)}] {status_str} | tools={entry['tool_calls']} | {latency_ms}ms")

    n = len(results)
    passed_count = sum(1 for r in results if r["passed"])
    summary = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "provider": settings.llm_provider,
        "model": model_name,
        "total_intents": n,
        "passed": passed_count,
        "task_success_rate": round(passed_count / max(1, n), 4),
        "constraint_violations": total_violations,
        "avg_tool_calls": round(total_tool_calls / max(1, n), 2),
        "avg_latency_ms": round(total_latency_ms / max(1, n), 1),
        "total_input_tokens": total_in_tok,
        "total_output_tokens": total_out_tok,
        "estimated_total_cost_usd": estimate_cost_usd(model_name, total_in_tok, total_out_tok),
        "results": results,
    }

    out_dir = ROOT / "evals" / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "latest_eval.json"
    out_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print("\n=== SUMMARY ===")
    print(json.dumps({k: v for k, v in summary.items() if k != "results"}, indent=2))
    print(f"Saved full report to {out_path}")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=40, help="Number of intents to run (1..40)")
    args = parser.parse_args()
    asyncio.run(run_evals(limit=args.limit))


if __name__ == "__main__":
    main()
