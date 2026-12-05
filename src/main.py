"""FastAPI application entrypoint for SafeCall AI."""

from __future__ import annotations

from contextlib import asynccontextmanager
from collections.abc import AsyncIterator

from fastapi import FastAPI

from src.api.routes import router as api_router
from src.config import get_logger, get_settings
from src.database.session import init_db

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    init_db(settings.database_url)
    logger.info(f"{settings.app_name} initialized (env={settings.app_env})")
    yield
    logger.info("SafeCall AI shutting down cleanly.")


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        description="AI Voice Agent Safety & Invariant Verification Platform",
        version="1.0.0",
        lifespan=lifespan,
    )
    app.include_router(api_router)
    return app


app = create_app()
