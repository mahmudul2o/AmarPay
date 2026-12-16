from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.api.companion import router as companion_api_router
from app.api.public import router as public_api_router
from app.api.routes import router as api_router
from app.api.webhooks import router as webhooks_router
from app.core.config import get_settings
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
}


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.app_name,
        description="Personal BDT invoice and SMS-assisted payment automation.",
        version="0.2.0",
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
    def health() -> dict:
        return {"status": "ok", "service": "amarpay"}

    return app


app = create_app()
