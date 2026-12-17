from pathlib import Path
from urllib.parse import quote

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError

from app.api.companion import router as companion_api_router
from app.api.public import router as public_api_router
from app.api.routes import router as api_router
from app.api.webhooks import router as webhooks_router
from app.core.config import get_settings
from app.db.session import get_db
from app.models import Invoice
from app.web.admin import router as admin_router
from app.web.auth import AdminAuthRequired, AdminMfaRequired
from app.web.routes import router as web_router
from app.web.signup import router as signup_router

BASE_DIR = Path(__file__).resolve().parent
settings = get_settings()

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "X-XSS-Protection": "1; mode=block",
    "Content-Security-Policy": (
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline'; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; "
        "connect-src 'self'; "
        "font-src 'self'; "
        "object-src 'none'; "
        "base-uri 'self'; "
        "form-action 'self';"
    ),
}


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.app_name,
        description="Personal BDT invoice and SMS-assisted payment automation.",
        version="0.2.0",
        docs_url=None if settings.environment == "production" else "/docs",
        redoc_url=None if settings.environment == "production" else "/redoc",
        openapi_url=None if settings.environment == "production" else "/openapi.json",
    )
    app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
    app.include_router(api_router)
    app.include_router(public_api_router)
    app.include_router(companion_api_router)
    app.include_router(webhooks_router)
    app.include_router(web_router)
    app.include_router(admin_router)
    app.include_router(signup_router)

    @app.middleware("http")
    async def request_size_limit(request: Request, call_next):
        content_length = request.headers.get("content-length")
        if content_length is not None:
            try:
                size = int(content_length)
            except ValueError:
                size = 0
            if size > settings.max_request_body_bytes:
                return JSONResponse(
                    status_code=413,
                    content={"detail": "Request body too large."},
                )
        response = await call_next(request)
        return response

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers[name] = value
        if request.url.scheme == "https":
            response.headers["Strict-Transport-Security"] = (
                "max-age=31536000; includeSubDomains"
            )
        return response

    @app.exception_handler(AdminMfaRequired)
    def admin_mfa_required(request: Request, _exc: AdminMfaRequired):
        return RedirectResponse(
            url=f"/admin/mfa?next={quote(request.url.path)}",
            status_code=303,
        )

    @app.exception_handler(AdminAuthRequired)
    def admin_auth_required(request: Request, _exc: AdminAuthRequired):
        return RedirectResponse(
            url=f"/admin/login?next={quote(request.url.path)}",
            status_code=303,
        )

    @app.get("/health")
    async def health(db=Depends(get_db)) -> dict:
        try:
            db.execute(select(func.count()).select_from(Invoice))
            db_status = "ok"
        except SQLAlchemyError:
            db_status = "error"
        return {"status": "ok", "service": "amarpay", "database": db_status}

    return app


app = create_app()
