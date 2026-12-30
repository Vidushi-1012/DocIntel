from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.core.config import settings
from app.core.errors import AppError
from app.core.rate_limit import SlidingWindowLimiter, client_ip, retry_after_headers
from app.core.security import create_local_access_token, hash_password, verify_password
from app.db.models import User
from app.schemas.auth import AuthConfigOut, LoginRequest, RegisterRequest, TokenResponse, UserOut


router = APIRouter(prefix="/api/auth", tags=["auth"])

# Generous enough for normal development/E2E traffic, tight enough to slow brute force.
register_limiter = SlidingWindowLimiter(max_requests=20, window_seconds=60.0)
login_ip_limiter = SlidingWindowLimiter(max_requests=60, window_seconds=60.0)
login_failure_limiter = SlidingWindowLimiter(max_requests=10, window_seconds=60.0)


def _rate_limited(retry_after: float) -> AppError:
    return AppError(
        429,
        "RATE_LIMITED",
        "Too many attempts. Please wait a moment and try again.",
        headers=retry_after_headers(retry_after),
    )


def _user_out(user: User) -> UserOut:
    return UserOut(id=user.id, email=user.email, created_at=user.created_at.isoformat() + "Z")


@router.get("/config", response_model=AuthConfigOut)
def auth_config() -> AuthConfigOut:
    return AuthConfigOut(
        mode=settings.auth_mode,
        local_enabled=settings.auth_mode == "local",
        supabase_url=settings.supabase_url if settings.has_supabase_config else None,
        supabase_anon_key=settings.supabase_anon_key if settings.has_supabase_config else None,
    )


@router.post("/register", response_model=TokenResponse)
def register(payload: RegisterRequest, request: Request, db: Session = Depends(get_db)) -> TokenResponse:
    if settings.auth_mode != "local":
        raise AppError(403, "LOCAL_AUTH_DISABLED", "Local registration is disabled in Supabase auth mode.")
    retry_after = register_limiter.hit(("register", client_ip(request)))
    if retry_after is not None:
        raise _rate_limited(retry_after)
    email = payload.email.lower().strip()
    exists = db.execute(select(User).where(User.email == email)).scalars().first()
    if exists:
        raise AppError(409, "EMAIL_EXISTS", "An account with this email already exists.")
    user = User(email=email, password_hash=hash_password(payload.password))
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise AppError(409, "EMAIL_EXISTS", "An account with this email already exists.") from exc
    db.refresh(user)
    return TokenResponse(access_token=create_local_access_token(user.id, user.email), user=_user_out(user))


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)) -> TokenResponse:
    if settings.auth_mode != "local":
        raise AppError(403, "LOCAL_AUTH_DISABLED", "Local sign-in is disabled in Supabase auth mode.")
    ip = client_ip(request)
    retry_after = login_ip_limiter.hit(("login", ip))
    if retry_after is not None:
        raise _rate_limited(retry_after)
    email = payload.email.lower().strip()
    failure_key = ("login_fail", ip, email)
    retry_after = login_failure_limiter.check(failure_key)
    if retry_after is not None:
        raise _rate_limited(retry_after)
    user = db.execute(select(User).where(User.email == email)).scalars().first()
    if user is None or not user.password_hash or not verify_password(payload.password, user.password_hash):
        login_failure_limiter.record(failure_key)
        raise AppError(401, "INVALID_CREDENTIALS", "Incorrect email or password.")
    return TokenResponse(access_token=create_local_access_token(user.id, user.email), user=_user_out(user))


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)) -> UserOut:
    return _user_out(user)
