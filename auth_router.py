from fastapi import APIRouter, Depends, HTTPException, status, Request
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session

from app import models, schemas, auth
from app.database import get_db
from app.rate_limit import limiter

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/signup", response_model=schemas.UserOut, status_code=201, operation_id="signup")
@limiter.limit("5/minute")
def signup(request: Request, payload: schemas.UserCreate, db: Session = Depends(get_db)):
    if db.query(models.User).filter(models.User.email == payload.email).first():
        raise HTTPException(400, "Email already registered")

    user = models.User(
        full_name=payload.full_name,
        email=payload.email,
        phone_number=payload.phone_number,
        hashed_password=auth.hash_password(payload.password),
        role=payload.role,
    )
    db.add(user)
    db.flush()  # get user.id before creating wallet

    wallet = models.Wallet(user_id=user.id)
    db.add(wallet)

    db.commit()
    db.refresh(user)
    return user


@router.post("/login", response_model=schemas.Token, operation_id="login")
@limiter.limit("10/minute")
def login(request: Request, form_data: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    # OAuth2PasswordRequestForm uses 'username' field for the email.
    user = db.query(models.User).filter(models.User.email == form_data.username).first()
    if not user or not auth.verify_password(form_data.password, user.hashed_password):
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    access_token = auth.create_access_token(subject=user.id)
    refresh_token = auth.issue_refresh_token(db, user.id)
    db.commit()
    return schemas.Token(access_token=access_token, refresh_token=refresh_token)


@router.post("/refresh", response_model=schemas.Token, operation_id="refreshToken")
def refresh(payload: schemas.RefreshRequest, db: Session = Depends(get_db)):
    """
    Exchange a refresh token for a new access token — and a new refresh
    token (rotation: the old one is revoked in the same step, so it
    can't be replayed).
    """
    new_access, new_refresh = auth.rotate_refresh_token(db, payload.refresh_token)
    db.commit()
    return schemas.Token(access_token=new_access, refresh_token=new_refresh)


@router.post("/logout", status_code=204, operation_id="logout")
def logout(payload: schemas.RefreshRequest, db: Session = Depends(get_db)):
    """Revokes a refresh token so it can no longer be used to get new access tokens."""
    auth.revoke_refresh_token(db, payload.refresh_token)
    db.commit()


@router.get("/me", response_model=schemas.UserOut, operation_id="getCurrentUser")
def read_current_user(current_user: models.User = Depends(auth.get_current_user)):
    return current_user
