"""
Structured logging setup.

Two things this gives you that plain `logging.basicConfig()` doesn't:

1. JSON-formatted logs. Free-text log lines are fine to read in a
   terminal during development, but once this is running somewhere
   real, you (or whoever's on call) will be grepping/filtering logs in
   a dashboard (CloudWatch, Datadog, whatever). JSON lines are what
   those tools actually parse well — structured fields instead of
   string-matching a sentence.

2. A request-logging middleware that logs every request with a
   correlation ID, status code, and duration — so a failed request
   shows up as one line you can search for, not just an unlabelled
   500 in a sea of output.

Error tracking (Sentry) is wired but OFF unless you set SENTRY_DSN —
see setup_error_tracking(). Without it, exceptions still get logged
(via the request middleware + FastAPI's own handlers) but nothing
pages anyone or aggregates error rates.
"""
import json
import logging
import sys
import time
import uuid
from contextvars import ContextVar

from app.config import settings

request_id_ctx: ContextVar[str] = ContextVar("request_id", default="-")


class JSONFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": request_id_ctx.get(),
        }
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        # Allow call sites to attach extra structured fields, e.g.
        # logger.info("meter polled", extra={"meter_id": meter.id})
        for key, value in record.__dict__.items():
            if key not in payload and key not in (
                "args", "msg", "levelname", "levelno", "pathname", "filename",
                "module", "exc_info", "exc_text", "stack_info", "lineno", "funcName",
                "created", "msecs", "relativeCreated", "thread", "threadName",
                "processName", "process", "name",
            ):
                payload[key] = value
        return json.dumps(payload, default=str)


def setup_logging():
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JSONFormatter())

    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(settings.log_level)

    # Quiet down noisy third-party loggers unless we're debugging.
    for noisy in ("uvicorn.access", "apscheduler"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def setup_error_tracking():
    """Initializes Sentry if SENTRY_DSN is configured. No-op otherwise."""
    if not settings.sentry_dsn:
        return
    try:
        import sentry_sdk

        sentry_sdk.init(
            dsn=settings.sentry_dsn,
            environment=settings.environment,
            traces_sample_rate=0.1,
        )
    except ImportError:
        logging.getLogger("lytepay.logging").warning(
            "SENTRY_DSN is set but sentry-sdk isn't installed — "
            "add it to requirements.txt to enable error tracking"
        )


async def request_logging_middleware(request, call_next):
    """
    Assigns a request ID (reused from the client's X-Request-ID header
    if present, so a request can be traced across services), logs
    start/end with duration, and always sets the ID on the response
    header so the client can report it back if something goes wrong.
    """
    request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
    token = request_id_ctx.set(request_id)
    logger = logging.getLogger("lytepay.request")
    start = time.monotonic()
    try:
        response = await call_next(request)
    except Exception:
        duration_ms = round((time.monotonic() - start) * 1000, 1)
        logger.exception(
            "request failed",
            extra={"method": request.method, "path": request.url.path, "duration_ms": duration_ms},
        )
        raise
    else:
        duration_ms = round((time.monotonic() - start) * 1000, 1)
        logger.info(
            "request completed",
            extra={
                "method": request.method,
                "path": request.url.path,
                "status_code": response.status_code,
                "duration_ms": duration_ms,
            },
        )
        response.headers["X-Request-ID"] = request_id
        return response
    finally:
        request_id_ctx.reset(token)
