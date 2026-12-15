from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api.routes import router as api_router
from app.core.config import get_settings
from app.web.routes import router as web_router

BASE_DIR = Path(__file__).resolve().parent
settings = get_settings()


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.app_name,
        description="Personal BDT invoice and SMS-assisted payment automation.",
        version="0.1.0",
    )
    app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
    app.include_router(api_router)
    app.include_router(web_router)

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok", "service": "amarpay"}

    return app


app = create_app()
