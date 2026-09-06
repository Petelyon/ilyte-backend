"""
Rate limiting via slowapi (a Flask-Limiter-style wrapper around a
token-bucket limiter). Two key functions:

- `get_remote_address`: used for endpoints with no logged-in user yet
  (signup, login) — the only identity we have is the caller's IP.
- `user_or_ip_key`: used for authenticated money-movement endpoints —
  limits per logged-in user, so users behind a shared IP (common on
  mobile networks/NAT in Nigeria) don't get throttled by each other's
  activity. Falls back to IP if the token is missing/invalid so the
  limiter still has *something* to key on.

In-memory storage is fine for local dev / a single-process deployment.
For anything running more than one worker process, point `storage_uri`
at Redis (e.g. `redis://localhost:6379`) so limits are shared across
processes — see the commented line below.
"""
from fastapi import Request
from jose import jwt, JWTError
from slowapi import Limiter
from slowapi.util import get_remote_address

from app.config import settings


def user_or_ip_key(request: Request) -> str:
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header.removeprefix("Bearer ").strip()
        try:
            payload = jwt.decode(token, settings.secret_key, algorithms=[settings.algorithm])
            user_id = payload.get("sub")
            if user_id:
                return f"user:{user_id}"
        except JWTError:
            pass
    return f"ip:{get_remote_address(request)}"


limiter = Limiter(key_func=get_remote_address)
# For multi-process/production deployments, use shared storage instead:
# limiter = Limiter(key_func=get_remote_address, storage_uri="redis://localhost:6379")
