"""FastAPI entry point serving Commerce API (/api), MCP server (/mcp), and built React frontend."""
from __future__ import annotations

import sys
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

# Ensure `scripts/seed.py` can be imported when auto-seeding
PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.api.auth import router as auth_router
from app.api.cart import router as cart_router
from app.api.catalog import router as catalog_router
from app.api.chat import router as chat_router
from app.api.eval_token import router as eval_token_router
from app.api.orders import router as orders_router
from app.config import get_settings
from app.db.session import AsyncSessionLocal, init_db
from app.mcp_server.server import build_mcp_asgi_app, mcp
from app.services.errors import AppError

settings = get_settings()
mcp_app = build_mcp_asgi_app()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await init_db()
    if settings.auto_seed:
        try:
            from scripts.seed import seed_database

            async with AsyncSessionLocal() as db:
                await seed_database(db)
        except Exception as exc:  # pragma: no cover - logged on startup
            print(f"[startup] auto-seed skipped/failed: {exc}")

    async with mcp.session_manager.run():
        yield


app = FastAPI(
    title="Twiggy Genie API",
    version="1.0.0",
    description="Twiggy Commerce API + Remote Streamable HTTP MCP server + Genie LangGraph Agent.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class _NormalizeMcpPathMiddleware:
    """Route both /mcp and /mcp/ directly to the mounted MCP server without redirects or 405s."""

    def __init__(self, asgi_app):
        self.asgi_app = asgi_app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope.get("path") == "/mcp":
            scope = dict(scope)
            scope["path"] = "/mcp/"
            if "raw_path" in scope:
                scope["raw_path"] = b"/mcp/"
        await self.asgi_app(scope, receive, send)


app.add_middleware(_NormalizeMcpPathMiddleware)


@app.exception_handler(AppError)
async def app_error_handler(_request: Request, exc: AppError):
    return JSONResponse(status_code=exc.status_code, content=exc.to_dict())


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "service": "twiggy-genie",
        "mcp_endpoint": "/mcp",
        "llm_provider": settings.llm_provider,
        "llm_configured": bool(settings.active_llm_api_key),
    }


# REST API routers
app.include_router(auth_router)
app.include_router(eval_token_router)
app.include_router(catalog_router)
app.include_router(cart_router)
app.include_router(orders_router)
app.include_router(chat_router)

# Remote Streamable HTTP MCP server (handles both /mcp and /mcp/)
app.mount("/mcp", mcp_app)

# Built React frontend (served in single-container production deployment)
FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"
if FRONTEND_DIST.exists():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}")
    async def serve_spa(full_path: str):
        if full_path.startswith(("api/", "mcp", "health")):
            return JSONResponse(status_code=404, content={"error": True, "code": "NOT_FOUND", "message": "Not found"})
        candidate = FRONTEND_DIST / full_path
        if full_path and candidate.exists() and candidate.is_file():
            return FileResponse(str(candidate))
        return FileResponse(str(FRONTEND_DIST / "index.html"))
