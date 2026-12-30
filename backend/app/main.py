from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import auth, dashboard, documents, health, search
from app.core.config import settings
from app.core.errors import install_error_handlers
from app.core.logging import configure_logging, get_logger
from app.db.base import init_db
from app.services.worker import start_worker, stop_worker


logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    configure_logging()
    if settings.app_env == "production" and settings.auth_mode == "local":
        raise RuntimeError("APP_ENV=production requires AUTH_MODE=supabase; local dev authentication is not allowed in production.")
    init_db()
    start_worker()
    logger.info("application_started", extra={"auth_mode": settings.auth_mode, "db": settings.database_url.split("://")[0]})
    try:
        yield
    finally:
        stop_worker()
        logger.info("application_stopped")


app = FastAPI(title=settings.app_name, version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)
install_error_handlers(app)

for module in (health, auth, documents, search, dashboard):
    app.include_router(module.router)
