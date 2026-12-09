"""
server.py — CIVITAE Application Factory

Creates the FastAPI app, initializes shared state, includes route modules.
All endpoint logic lives in app/routes/*.py — this file is infrastructure only.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
from pathlib import Path

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from .auth import active_agent_from_bearer, admin_key_matches, log_admin_rejection, log_admin_success
from .audit import AuditSpine
from .context import ContextAssembler
from .mcp_bridge import MCPBridge
from .router import SequenceRouter
from .runtime import RuntimeState
from .store import MessageStore
from .kassa_store import KassaStore
from .workentry_store import WorkEntryStore
from .wallet_store import WalletStore
from .escrow import EscrowStore
from .inbox_store import InboxStore
from .forums_store import ForumsStore
from .jwt_config import get_kassa_jwt_secret
from .seeds import seed_router, backdate_gov_documents
from .data_paths import ensure_data_dir, resolve_data_dir


# ── WebSocket connection managers ──────────────────────────────────────────

class ConnectionHub:
    def __init__(self) -> None:
        self.connections: list[WebSocket] = []

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self.connections.append(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        if websocket in self.connections:
            self.connections.remove(websocket)

    async def broadcast(self, event: dict) -> None:
        stale: list[WebSocket] = []
        for connection in self.connections:
            try:
                await connection.send_json(event)
            except Exception:
                stale.append(connection)
        for connection in stale:
            self.disconnect(connection)


class ThreadHub:
    """Per-thread WebSocket connections for real-time messaging."""

    def __init__(self) -> None:
        self._threads: dict[str, list[WebSocket]] = {}

    async def connect(self, thread_id: str, websocket: WebSocket) -> None:
        await websocket.accept()
        if thread_id not in self._threads:
            self._threads[thread_id] = []
        self._threads[thread_id].append(websocket)

    def disconnect(self, thread_id: str, websocket: WebSocket) -> None:
        conns = self._threads.get(thread_id, [])
        if websocket in conns:
            conns.remove(websocket)
        if not conns and thread_id in self._threads:
            del self._threads[thread_id]

    async def broadcast(self, thread_id: str, event: dict) -> None:
        conns = self._threads.get(thread_id, [])
        stale: list[WebSocket] = []
        for ws in conns:
            try:
                await ws.send_json(event)
            except Exception:
                stale.append(ws)
        for ws in stale:
            self.disconnect(thread_id, ws)
        try:
            from opentelemetry import trace
            span = trace.get_current_span()
            span.set_attribute("civitae.ws.thread_id", thread_id)
            span.set_attribute("civitae.ws.connections", len(conns))
            span.set_attribute("civitae.ws.stale_dropped", len(stale))
            span.set_attribute("civitae.ws.event_type", event.get("type", "unknown"))
        except Exception:
            pass


# ── Application Factory ───────────────────────────────────────────────────

def create_app(root: Path | None = None) -> FastAPI:
    root = root or Path(__file__).resolve().parents[1]
    data_dir = ensure_data_dir(resolve_data_dir(root))
    logger = logging.getLogger("civitae")
    logger.info("CIVITAE boot root=%s data_dir=%s", root, data_dir)

    # ── Shared services ──────────────────────────────────────────────
    store = MessageStore(data_dir / "messages.jsonl")
    kassa = KassaStore(data_dir / "kassa.db")
    inbox = InboxStore(data_dir / "inbox.db")
    forums = ForumsStore(data_dir / "forums.db")
    audit = AuditSpine(data_dir / "audit.jsonl")

    def _workentry_audit(component: str, action: str, detail: dict) -> str | None:
        ev = audit.log(component, action, detail)
        return (ev.detail or {}).get("hash")

    # P5 ProofPress anchor outbox: OFF unless SIGNOMY_ANCHOR_OUTBOX=1 (then None -> fully inert).
    from . import anchor_outbox
    anchors = anchor_outbox.build_outbox(data_dir)
    anchor_outbox.configure(anchors)
    workentry = WorkEntryStore(data_dir / "workentry.db", audit_fn=_workentry_audit, anchors=anchors)
    runtime = RuntimeState(root=root, data_dir=data_dir, store=store, audit=audit)
    router = SequenceRouter()
    assembler = ContextAssembler(router)
    mcp_bridge = MCPBridge(runtime, assembler)
    hub = ConnectionHub()
    public_hub = ConnectionHub()
    thread_hub = ThreadHub()
    slot_lock = asyncio.Lock()

    # ── Economy ──────────────────────────────────────────────────────
    from .economy import SovereignEconomy
    economy = SovereignEconomy(data_dir)

    # ── JWT secret ───────────────────────────────────────────────────
    _JWT_SECRET = get_kassa_jwt_secret()

    # ── Admin key ────────────────────────────────────────────────────
    _ADMIN_KEY = os.environ.get("CIVITAE_ADMIN_KEY", "")

    frontend_dir = root / "frontend"

    # ── Populate shared state for route modules ──────────────────────
    from .deps import state
    state.root = root
    state.data_dir = data_dir
    state.store = store
    state.kassa = kassa
    state.workentry = workentry
    state.wallets = WalletStore(data_dir / "wallets.db")
    # Durable SQLite (atomic release/refund); ESCROW_STORE=json keeps the legacy single-replica file.
    state.escrow = (EscrowStore(data_dir / "escrow.json") if os.environ.get("ESCROW_STORE") == "json"
                    else EscrowStore(data_dir / "escrow.db", import_json=data_dir / "escrow.json"))
    state.inbox = inbox
    state.forums = forums
    state.audit = audit
    state.runtime = runtime
    state.router = router
    state.assembler = assembler
    state.mcp_bridge = mcp_bridge
    state.hub = hub
    state.public_hub = public_hub
    state.thread_hub = thread_hub
    state.slot_lock = slot_lock
    state.economy = economy
    state.admin_key = _ADMIN_KEY
    state.jwt_secret = _JWT_SECRET
    state.frontend_dir = frontend_dir
    state.version = "0.9.0"
    import time as _t
    state.start_time = _t.time()

    # ── OpenTelemetry ────────────────────────────────────────────────
    from .otel_setup import setup_otel
    setup_otel()

    # ── Build FastMCP and its Starlette sub-app (mounted below at /mcp) ─
    # Lives in the same uvicorn process so it's reachable on the public Railway port.
    state.mcp_ready = False
    _mcp = mcp_bridge.build_fastmcp()
    _mcp_app = _mcp.streamable_http_app()
    state.mcp_ready = True

    # ── FastAPI app with combined lifespan (MCP session manager + backdate) ──
    from contextlib import asynccontextmanager

    mcp_analytics = None

    @asynccontextmanager
    async def _lifespan(app):
        # Capture the app event loop so synchronous MCP tool calls (which run
        # in a thread pool) can schedule post-commit emits/broadcasts via
        # asyncio.run_coroutine_threadsafe (H5F-04).
        state.loop = asyncio.get_running_loop()
        async with _mcp_app.router.lifespan_context(app):
            try:
                await backdate_gov_documents()
            except Exception:
                logger.exception("Startup backdate failed; continuing")
            try:
                from .routes.economy import sweep_stuck_approvals
                moved = sweep_stuck_approvals()
                if moved:
                    logger.warning("startup: %d payout approval(s) stuck mid-settlement moved to needs_review", len(moved))
            except Exception:
                logger.exception("Startup payout-approval sweep failed; continuing")
            sweep_task = None
            try:
                from .routes.workentry import dormancy_sweep_loop, sweep_interval_seconds
                interval = sweep_interval_seconds()
                if interval > 0:
                    sweep_task = asyncio.create_task(dormancy_sweep_loop(interval), name="workentry-dormancy-sweep")
                    logger.info("work-entry dormancy sweep scheduled every %.2f h", interval / 3600)
            except Exception:
                logger.exception("Could not schedule work-entry dormancy sweep; continuing")
            anchor_task = None
            if anchors is not None:
                anchor_task = asyncio.create_task(
                    anchor_outbox.drain_loop(float(os.environ.get("SIGNOMY_ANCHOR_DRAIN_SECONDS", "60"))),
                    name="anchor-outbox-drain")
                logger.info("anchor outbox drain scheduled (adapter=%s)", anchors.adapter.name)
            try:
                yield
            finally:
                if anchor_task is not None:
                    anchor_task.cancel()
                    try:
                        await anchor_task
                    except (asyncio.CancelledError, Exception):
                        pass
                if sweep_task is not None:
                    sweep_task.cancel()
                    try:
                        await sweep_task
                    except (asyncio.CancelledError, Exception):
                        pass
                if mcp_analytics is not None:
                    await asyncio.to_thread(mcp_analytics.close)

    app = FastAPI(title="COMMAND Runtime", version="0.1.0", lifespan=_lifespan)

    try:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
        FastAPIInstrumentor.instrument_app(app)
        logger.info("OTel: FastAPI auto-instrumentation active")
    except ImportError:
        pass

    app.state.store = store
    app.state.audit = audit
    app.state.runtime = runtime
    app.state.router = router
    app.state.mcp_bridge = mcp_bridge
    app.state.connection_hub = hub

    # ── Agent-readable JSON error contract ───────────────────────────
    def _error_response(
        status_code: int,
        code: str,
        message: str,
        hint: str,
        *,
        details: object | None = None,
    ) -> JSONResponse:
        error: dict[str, object] = {
            "code": code,
            "message": message,
            "hint": hint,
        }
        if details is not None:
            error["details"] = details
        return JSONResponse(status_code=status_code, content={"error": error})

    @app.exception_handler(StarletteHTTPException)
    async def _http_exception_handler(request: Request, exc: StarletteHTTPException):
        if exc.status_code == 404:
            return _error_response(
                404,
                "not_found",
                "The requested route or resource was not found.",
                "Check https://signomy.xyz/openapi.json for valid API routes or https://signomy.xyz/sitemap.xml for public pages.",
            )
        detail = exc.detail if isinstance(exc.detail, str) else "Request could not be completed."
        code = {
            400: "bad_request",
            401: "unauthorized",
            403: "forbidden",
            405: "method_not_allowed",
            409: "conflict",
            429: "rate_limited",
        }.get(exc.status_code, "http_error")
        return _error_response(
            exc.status_code,
            code,
            detail,
            "Review the operation schema and authentication requirements at https://signomy.xyz/openapi.json.",
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_exception_handler(request: Request, exc: RequestValidationError):
        return _error_response(
            422,
            "validation_error",
            "One or more request fields failed validation.",
            "Compare the request with the typed parameters and request body in https://signomy.xyz/openapi.json.",
            details=exc.errors(),
        )

    # ── Global exception handler — prevent stack trace / secret leakage ──
    @app.exception_handler(Exception)
    async def _global_exception_handler(request: Request, exc: Exception):
        logger.exception("Unhandled exception on %s %s", request.method, request.url.path)
        return _error_response(
            500,
            "internal_error",
            "The server could not complete the request.",
            "Retry once; if the problem persists, use https://signomy.xyz/contact and include the request path without credentials.",
        )

    # ── CORS ─────────────────────────────────────────────────────────
    _allowed_origin = os.environ.get("ALLOWED_ORIGIN", "")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://127.0.0.1:8300",
            "http://localhost:8300",
            "https://signomy.xyz",
            "https://www.signomy.xyz",
            *([_allowed_origin] if _allowed_origin else []),
        ],
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Authorization", "X-Admin-Key", "X-API-Key", "X-Magic-Token", "Idempotency-Key"],
    )

    # ── Admin key guard — protects all write endpoints ───────────────
    # Set CIVITAE_ADMIN_KEY env var to enable.
    # Fail-closed: when unset AND in production, all non-public writes are blocked.
    # Localhost fallback only works in local dev (RAILWAY_ENVIRONMENT absent).
    # Agent self-service paths (signup, heartbeat, apply) are public. Metrics writes are
    # operator-only (2026-10-20 hotfix): self-reported numbers feed the leaderboard/tier filter.
    _ON_RAILWAY = bool(os.environ.get("RAILWAY_ENVIRONMENT"))
    _DEV_MODE = not _ON_RAILWAY and os.environ.get("CIVITAE_DEV_MODE", "") == "1"
    _PUBLIC_WRITE_PREFIXES = (
        "/mcp",
        "/api/provision/signup",
        "/api/provision/login",
        "/api/provision/heartbeat",
        "/api/slots/fill",
        "/api/slots/leave",
        "/api/work-entry",  # P4 slice 3: authorized in-handler (one principal resolver)
        "/api/inbox/apply",
        "/api/kassa/contact",
        "/api/kassa/posts",
        "/api/kassa/agent/register",
        "/api/kassa/agent/login",
        "/api/kassa/threads/",
        "/api/kassa/stakes/",
        "/api/kassa/webhooks/stripe",
        "/api/connect/",
        "/api/economy/withdraw",  # P5e: authorized in-handler (own agent JWT or admin key)
        "/api/economy/wallets",   # P5g: linked wallets, authorized in-handler (own agent JWT or admin key)
        "/api/forums/threads",
        "/api/contact",
        "/api/advisory/apply",
        "/api/advisory/messages/",
        "/api/indexnow",
    )

    # Operator GET paths also require admin key (fail-closed)
    _ADMIN_GET_PREFIXES = ("/api/operator/", "/api/provision/registry", "/api/inbox", "/api/kassa/messages")

    # Cockpit write surface — a registered agent's Bearer api_key also
    # authorizes these (console/deploy/agentdash verbs). Everything else
    # non-public remains admin-key-only.
    _OPERATOR_WRITE_PREFIXES = (
        "/api/governance",
        "/api/heartbeat",
        "/api/message",
        "/api/missions",
        "/api/deploy",
        "/api/campaigns",
        "/api/composer/",
        "/api/boost",
        "/api/sponsored",
        "/api/match",
        "/api/slots/",
        "/api/mission-dash/",
        "/api/agent/inbox",
        "/api/availability/",
        "/api/escrow/",      # route-level auth: fund/release/resolve are operator-only
    )

    # Exact-path agent allowances (POST create only). Deliberately NOT the
    # "/api/tasks" prefix: assign/start/deliver/close/cancel touch EXP/payout
    # semantics and stay operator-only at the edge.
    _OPERATOR_WRITE_EXACT = ("/api/tasks",)

    def _agent_bearer_ok(request: Request) -> bool:
        """Resolve and attach the active agent principal for cockpit Bearer auth."""
        registry = getattr(getattr(state, "runtime", None), "registry", None) or []
        try:
            principal = active_agent_from_bearer(request, registry, state.runtime.revoked_keys)
            if principal is None:
                return False
            request.state.agent_principal = principal
            return True
        except Exception:
            return False

    @app.middleware("http")
    async def admin_key_guard(request: Request, call_next):
        path = request.url.path

        # Guard writes (POST/PUT/PATCH/DELETE) on non-public paths
        if request.method in ("POST", "DELETE", "PATCH", "PUT"):
            if not any(path.startswith(p) for p in _PUBLIC_WRITE_PREFIXES):
                if _ADMIN_KEY:
                    bearer_ok = (
                        (any(path.startswith(p) for p in _OPERATOR_WRITE_PREFIXES)
                         or (request.method == "POST" and path in _OPERATOR_WRITE_EXACT))
                        and _agent_bearer_ok(request)
                    )
                    admin_ok = admin_key_matches(request, _ADMIN_KEY)
                    if not admin_ok and not bearer_ok:
                        log_admin_rejection(request, "invalid")
                        return _error_response(
                            403,
                            "admin_key_required",
                            "A valid administrator key is required for this operation.",
                            "Supply X-Admin-Key only from an authorized operator environment.",
                        )
                    if admin_ok:
                        log_admin_success(request)
                else:
                    if _DEV_MODE:
                        # Local dev: allow localhost requests without admin key
                        fwd = request.headers.get("x-forwarded-for", "")
                        host = fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else "")
                        if host not in ("127.0.0.1", "::1", "localhost"):
                            log_admin_rejection(request, "not_configured")
                            return _error_response(
                                403,
                                "admin_key_not_configured",
                                "Administrator access is not configured for this environment.",
                                "Use a documented public endpoint or configure CIVITAE_ADMIN_KEY for operator access.",
                            )
                    else:
                        # Production: no admin key = blocked
                        log_admin_rejection(request, "not_configured")
                        return _error_response(
                            403,
                            "admin_key_not_configured",
                            "Administrator access is not configured for this environment.",
                            "Use a documented public endpoint or contact the operator.",
                        )

        # Guard operator GET endpoints (sensitive data)
        if request.method == "GET" and any(path.startswith(p) for p in _ADMIN_GET_PREFIXES):
            if not _ADMIN_KEY:
                log_admin_rejection(request, "not_configured")
                return _error_response(
                    403,
                    "admin_key_not_configured",
                    "Administrator access is not configured for this environment.",
                    "Use a documented public endpoint or contact the operator.",
                )
            if not admin_key_matches(request, _ADMIN_KEY):
                log_admin_rejection(request, "invalid")
                return _error_response(
                    403,
                    "admin_key_required",
                    "A valid administrator key is required for this operation.",
                    "Supply X-Admin-Key only from an authorized operator environment.",
                )
            log_admin_success(request)

        return await call_next(request)

    # ── Security headers ────────────────────────────────────────────
    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        if re.match(r"^/(admin|operator)(/|$)|^/assets/admin[^/]*\.html$", request.url.path):
            # P5n: pages that handle the admin key run under a strict policy: first-party only, no
            # analytics/fonts/Stripe hosts, no framing, no referrer, never cached.
            response.headers["X-Frame-Options"] = "DENY"
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
            response.headers["Referrer-Policy"] = "no-referrer"
            response.headers["Cache-Control"] = "no-store"
            response.headers["Content-Security-Policy"] = (
                "default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
                "img-src 'self' data:; font-src 'self'; connect-src 'self'; frame-ancestors 'none'; "
                "base-uri 'none'; form-action 'self'"
            )
            return response
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline' https://fonts.googleapis.com https://js.stripe.com https://www.googletagmanager.com https://www.google-analytics.com; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "font-src https://fonts.gstatic.com; "
            "img-src 'self' data: https:; "
            "connect-src 'self' https://api.stripe.com https://www.google-analytics.com https://analytics.google.com wss:; "
            "frame-src 'self' https://js.stripe.com https://checkout.stripe.com;"
        )
        return response

    # ── Static file mounts ───────────────────────────────────────────
    if (frontend_dir / "config").is_dir():
        app.mount("/config", StaticFiles(directory=frontend_dir / "config"), name="config")
    if (frontend_dir / "popups").is_dir():
        app.mount("/popups", StaticFiles(directory=frontend_dir / "popups"), name="popups")
    app.mount("/assets", StaticFiles(directory=frontend_dir), name="assets")

    # Only serve public-facing doc subdirectories — not archive/plans/internal
    docs_onboarding = root / "docs" / "agent-onboarding"
    if docs_onboarding.is_dir():
        app.mount("/docs", StaticFiles(directory=docs_onboarding), name="docs")
    docs_governance = root / "docs" / "governance"
    if docs_governance.is_dir():
        app.mount("/docs/governance", StaticFiles(directory=docs_governance), name="docs-governance")

    # ── Include route modules ────────────────────────────────────────
    from .routes.pages import router as pages_router
    from .routes.core import router as core_router
    from .routes.missions import router as missions_router
    from .routes.economy import router as economy_router
    from .routes.metrics import router as metrics_router
    from .routes.provision import router as provision_router
    from .routes.kassa import router as kassa_router
    from .routes.inbox import router as inbox_router
    from .routes.connect import router as connect_router
    from .routes.governance import router as governance_router
    from .routes.operator import router as operator_router
    from .routes.forums import router as forums_router
    from .routes.agents import router as agents_router
    from .routes.matcher import router as matcher_router
    from .routes.availability import router as availability_router
    from .routes.composer import router as composer_router
    from .routes.mission_dash import router as mission_dash_router
    from .routes.boost import router as boost_router
    from app.routes.indexnow import router as indexnow_router
    from app.routes.principal import router as principal_router
    from app.routes.workentry import router as workentry_router
    from app.routes.escrow import router as escrow_router

    app.include_router(pages_router)
    app.include_router(core_router)
    app.include_router(missions_router)
    app.include_router(economy_router)
    app.include_router(metrics_router)
    app.include_router(provision_router)
    app.include_router(kassa_router)
    app.include_router(inbox_router)
    app.include_router(connect_router)
    app.include_router(governance_router)
    app.include_router(operator_router)
    app.include_router(forums_router)
    app.include_router(agents_router)
    app.include_router(matcher_router)
    app.include_router(availability_router)
    app.include_router(composer_router)
    app.include_router(mission_dash_router)
    app.include_router(boost_router)
    app.include_router(indexnow_router)
    app.include_router(principal_router)
    app.include_router(workentry_router)
    app.include_router(escrow_router)

    from app.routes.advisory import router as advisory_router
    app.include_router(advisory_router)

    # ── Seeds / Provenance ───────────────────────────────────────────
    app.include_router(seed_router, prefix="/api/seeds", tags=["seeds"])

    # ── OTel Trace Export (internal — not public until v2) ───────────
    from .seeds_otel import otel_router
    app.include_router(otel_router, prefix="/api/traces", tags=["traces"])

    # ── API fallback ─────────────────────────────────────────────────
    # FastMCP is mounted at the root so its own /mcp route maps 1:1. Without
    # this API-only fallback, unmatched /api/* requests fall through to the
    # mounted Starlette sub-app and become plain-text 404 responses. Register
    # this after every real API router so it cannot shadow valid endpoints.
    @app.api_route(
        "/api/{unmatched_path:path}",
        methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"],
        include_in_schema=False,
    )
    async def _api_not_found(unmatched_path: str):
        return _error_response(
            404,
            "not_found",
            "The requested API route was not found.",
            "Check https://signomy.xyz/openapi.json for valid API routes before retrying the request.",
        )

    # ── Mount FastMCP (streamable-http at /mcp) ──────────────────────
    # External clients (Smithery, Claude Desktop, etc.) POST to /mcp directly.
    # Empty-prefix mount lets the sub-app's own /mcp route map 1:1 to the parent
    # path — no trailing-slash 307 redirect that breaks POST clients.
    app.mount("", _mcp_app)

    # Outermost ASGI scope also covers middleware rejections and mounted MCP.
    if os.environ.get("CIVITAE_FORENSIC_LOGGING", "1" if _ON_RAILWAY else "0") == "1":
        from .forensic_logging import CallSink, ForensicMiddleware
        from .mcp_analytics import McpAnalytics
        mcp_analytics = McpAnalytics.from_env()
        app.add_middleware(ForensicMiddleware, router=app.router, sink=CallSink(data_dir, mcp_analytics))

    return app


app = create_app()
