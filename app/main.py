from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from app.config import settings
from app.logging_config import setup_logging, setup_error_tracking, request_logging_middleware
from app.rate_limit import limiter
from app.routers import auth_router, wallet_router, meters_router, outages_router, merchants_router
from app.scheduler import start_scheduler, stop_scheduler

# Logging must be configured before anything else logs (including the
# scheduler, which can start during the lifespan handler below).
setup_logging()
setup_error_tracking()

# Schema is managed by Alembic now — run `alembic upgrade head` before
# starting the app (see README). We deliberately do NOT call
# Base.metadata.create_all() here anymore: letting two sources of truth
# (migrations + auto-create) manage the schema is how you get drift
# between environments.


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.enable_background_scheduler:
        start_scheduler()
    yield
    if settings.enable_background_scheduler:
        stop_scheduler()


app = FastAPI(
    lifespan=lifespan,
    title=settings.app_name,
    description=(
        "MVP backend for LytePay: wallet & P2P payments, electricity meter "
        "linking with mocked token loading, crowdsourced outage reporting, "
        "and basic merchant payments. The DisCo/smart-meter integration is "
        "mocked (see app/services/mock_disco.py) pending real API access."
    ),
    version="0.1.0",
)

app.middleware("http")(request_logging_middleware)

# Allows the frontend (a different origin — its own dev server, or a
# separately-hosted production build) to make credentialed requests.
# Configure via CORS_ALLOWED_ORIGINS; defaults cover the frontend's
# local dev server only.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_allowed_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.include_router(auth_router.router)
app.include_router(wallet_router.router)
app.include_router(meters_router.router)
app.include_router(outages_router.router)
app.include_router(merchants_router.router)


@app.get("/", tags=["health"])
def health_check():
    return {"status": "ok", "service": settings.app_name}
