import hashlib
import secrets
from datetime import datetime, timedelta
from typing import Optional

import bcrypt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app import models

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")


def hash_password(password: str) -> str:
    # bcrypt has a hard 72-byte input limit; truncate defensively.
    return bcrypt.hashpw(password.encode("utf-8")[:72], bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    return bcrypt.checkpw(plain.encode("utf-8")[:72], hashed.encode("utf-8"))


def create_access_token(subject: str, expires_minutes: Optional[int] = None) -> str:
    expire = datetime.utcnow() + timedelta(
        minutes=expires_minutes or settings.access_token_expire_minutes
    )
    payload = {"sub": subject, "exp": expire}
    return jwt.encode(payload, settings.secret_key, algorithm=settings.algorithm)


def decode_access_token(token: str) -> str:
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[settings.algorithm])
        user_id: str = payload.get("sub")
        if user_id is None:
            raise credentials_exception
        return user_id
    except JWTError:
        raise credentials_exception


def _hash_token(raw_token: str) -> str:
    # SHA-256 is fine here (not bcrypt): this is a high-entropy random
    # token, not a human password, so there's no brute-force risk to
    # defend against — we just don't want the raw token sitting in the DB.
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def issue_refresh_token(db: Session, user_id: str) -> str:
    raw_token = secrets.token_urlsafe(48)
    record = models.RefreshToken(
        user_id=user_id,
        token_hash=_hash_token(raw_token),
        expires_at=datetime.utcnow() + timedelta(days=settings.refresh_token_expire_days),
    )
    db.add(record)
    db.flush()
    return raw_token


def rotate_refresh_token(db: Session, raw_token: str) -> tuple[str, str]:
    """
    Validates a refresh token, revokes it, and issues a new access +
    refresh token pair. Raises credentials_exception if the token is
    missing, expired, or already revoked/used (which — since tokens are
    single-use — signals possible theft/replay).
    """
    record = (
        db.query(models.RefreshToken)
        .filter(models.RefreshToken.token_hash == _hash_token(raw_token))
        .first()
    )
    if not record or record.revoked_at is not None or record.expires_at < datetime.utcnow():
        raise credentials_exception

    record.revoked_at = datetime.utcnow()
    new_access = create_access_token(subject=record.user_id)
    new_refresh = issue_refresh_token(db, record.user_id)
    return new_access, new_refresh


def revoke_refresh_token(db: Session, raw_token: str) -> None:
    record = (
        db.query(models.RefreshToken)
        .filter(models.RefreshToken.token_hash == _hash_token(raw_token))
        .first()
    )
    if record and record.revoked_at is None:
        record.revoked_at = datetime.utcnow()


credentials_exception = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Could not validate credentials",
    headers={"WWW-Authenticate": "Bearer"},
)


def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
) -> models.User:
    user_id = decode_access_token(token)
    user = db.query(models.User).filter(models.User.id == user_id).first()
    if user is None or not user.is_active:
        raise credentials_exception
    return user
