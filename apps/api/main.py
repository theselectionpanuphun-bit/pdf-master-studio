"""FastAPI application factory."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse

from database.session import migrate, new_session
from doc_service import storage
from shared.config import get_settings, resource_root
from shared.exceptions import PMSError

from . import about, auth, routes, users

log = logging.getLogger("pms.api")
CSP = ("default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; font-src 'self' data: blob:; "
       "worker-src 'self' blob:; script-src 'self' 'wasm-unsafe-eval'; connect-src 'self' blob:; object-src 'none'; "
       "base-uri 'none'; frame-ancestors 'none'; form-action 'self'")


@asynccontextmanager
async def _lifespan(app):
    storage.ensure_dirs()
    if get_settings().mode == "desktop" or get_settings().db_url.startswith("sqlite"):
        migrate()  # web runs this as a separate deployment step
    with new_session() as db:
        auth.bootstrap(db)
    yield


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(title="PDF MASTER STUDIO", version=about.VERSION, lifespan=_lifespan,
                  docs_url="/api/docs" if s.mode == "web" else None,  # that page loads from a CDN
                  openapi_url="/api/openapi.json", redoc_url=None)

    def err(status: int, code: str, message: str, **details):
        return JSONResponse({"error": {"code": code, "message": message, **details}}, status)

    @app.exception_handler(PMSError)
    async def _pms(_, e: PMSError):
        return err(e.status, e.code, e.message, **e.details)

    @app.exception_handler(RequestValidationError)
    async def _val(_, e: RequestValidationError):
        return err(422, "invalid_request", "; ".join(f"{x['loc'][-1]}: {x['msg']}" for x in e.errors()[:5]))

    @app.exception_handler(Exception)
    async def _any(_, e: Exception):
        log.error("unhandled", exc_info=e)
        return err(500, "internal", "เกิดข้อผิดพลาดภายในระบบ")

    @app.middleware("http")
    async def _guard(request: Request, call_next):
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            # A custom header cannot be sent cross-site without CORS approval, which is never given.
            if request.headers.get("x-pms-client") is None:
                return err(403, "csrf", "คำขอไม่ถูกต้อง")
            length = request.headers.get("content-length")
            if length is None and request.headers.get("transfer-encoding"):
                return err(411, "length_required", "ต้องระบุขนาดข้อมูล")
            if length and (not length.isdigit() or int(length) > (s.max_upload_mb + 1) * 1024 * 1024):
                return err(413, "limit_exceeded", f"ไฟล์ใหญ่เกินกำหนด ({s.max_upload_mb} MB)")
        r = await call_next(request)
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["Referrer-Policy"] = "no-referrer"
        r.headers["X-Frame-Options"] = "DENY"
        if not request.url.path.startswith("/api/docs"):
            r.headers["Content-Security-Policy"] = CSP
        if request.url.path.startswith("/api") and "cache-control" not in r.headers:
            r.headers["Cache-Control"] = "no-store"
        return r

    app.include_router(about.router, prefix="/api")
    app.include_router(users.router, prefix="/api")
    app.include_router(routes.router, prefix="/api")
    if s.mode == "desktop":
        from . import desktop  # needs apps/desktop, which the web image does not contain

        app.include_router(desktop.router, prefix="/api/desktop")

    @app.api_route("/api/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
    def _no_api(rest: str):
        return err(404, "not_found", "ไม่พบ API นี้")

    dist: Path = resource_root() / "apps" / "web" / "dist"
    if dist.is_dir():
        root = dist.resolve()

        @app.get("/{path:path}", include_in_schema=False)
        def _spa(path: str):
            f = (root / path).resolve()
            if path and f.is_file() and f.is_relative_to(root):
                cache = "public, max-age=31536000, immutable" if path.startswith("assets/") else "no-cache"
                media = "text/javascript" if f.suffix in (".js", ".mjs") else None  # Windows registry may lie
                return FileResponse(f, media_type=media, headers={"Cache-Control": cache})
            return FileResponse(root / "index.html", headers={"Cache-Control": "no-cache"})
    return app


def asgi() -> FastAPI:  # uvicorn apps.api.main:asgi --factory
    logging.basicConfig(level=logging.INFO)
    return create_app()
