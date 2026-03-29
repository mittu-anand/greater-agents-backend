"""
Authentication — Google OAuth2 + Email/Password.

Security:
- Passwords hashed with bcrypt (cost factor 12)
- JWTs signed with HS256, 7-day expiry
- Timing-safe password comparison via passlib
- Email uniqueness enforced at DB level
"""

from datetime import datetime, timezone, timedelta
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import RedirectResponse
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from pydantic import BaseModel, EmailStr
import httpx
from jose import jwt, JWTError
import bcrypt
from app.database import get_db
from app.models.orm import User
from app.config import settings

router = APIRouter(prefix="/auth", tags=["auth"], redirect_slashes=False)

GOOGLE_AUTH_URL     = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL    = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://www.googleapis.com/oauth2/v3/userinfo"

def _hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=12)).decode()

def _verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode(), hashed.encode())
    except Exception:
        return False


# ── JWT helpers ───────────────────────────────────────────────────────────────

def _make_jwt(user: User) -> str:
    expire = datetime.now(timezone.utc) + timedelta(hours=settings.JWT_EXPIRE_HOURS)
    return jwt.encode(
        {"sub": user.id, "email": user.email, "name": user.name,
         "picture": user.picture, "exp": expire},
        settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM,
    )


def decode_jwt(token: str) -> dict:
    try:
        return jwt.decode(token, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM])
    except JWTError as e:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, f"Invalid token: {e}")


# ── Schemas ───────────────────────────────────────────────────────────────────

class RegisterRequest(BaseModel):
    name: str
    email: EmailStr
    password: str

class LoginRequest(BaseModel):
    email: EmailStr
    password: str

class AuthResponse(BaseModel):
    token: str
    user: dict


# ── Email / Password ──────────────────────────────────────────────────────────

@router.post("/register", response_model=AuthResponse, status_code=201)
async def register(body: RegisterRequest, db: AsyncSession = Depends(get_db)):
    if len(body.password) < 8:
        raise HTTPException(400, "Password must be at least 8 characters")

    existing = await db.execute(select(User).where(User.email == body.email))
    if existing.scalar_one_or_none():
        raise HTTPException(409, "An account with this email already exists")

    user = User(
        email=body.email,
        name=body.name.strip(),
        password_hash=_hash_password(body.password),
        is_verified=True,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)

    token = _make_jwt(user)
    return AuthResponse(token=token, user={"id": user.id, "email": user.email, "name": user.name, "picture": user.picture})


@router.post("/login", response_model=AuthResponse)
async def login(body: LoginRequest, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(User).where(User.email == body.email))
    user = result.scalar_one_or_none()

    # Timing-safe: always run verify even if user not found (prevents user enumeration)
    dummy_hash = _hash_password("dummy-never-matches")
    stored = user.password_hash if (user and user.password_hash) else dummy_hash

    if not _verify_password(body.password, stored) or not user or not user.password_hash:
        raise HTTPException(401, "Invalid email or password")

    user.last_login = datetime.now(timezone.utc)
    await db.commit()

    token = _make_jwt(user)
    return AuthResponse(token=token, user={"id": user.id, "email": user.email, "name": user.name, "picture": user.picture})


# ── Google OAuth ──────────────────────────────────────────────────────────────

@router.get("/google")
async def google_login():
    if not settings.GOOGLE_CLIENT_ID:
        raise HTTPException(503, "Google OAuth not configured")
    callback_url = f"{settings.BACKEND_URL}/api/auth/google/callback"
    params = {
        "client_id":     settings.GOOGLE_CLIENT_ID,
        "redirect_uri":  callback_url,
        "response_type": "code",
        "scope":         "openid email profile",
        "access_type":   "offline",
        "prompt":        "select_account",
    }
    query = "&".join(f"{k}={v}" for k, v in params.items())
    return RedirectResponse(f"{GOOGLE_AUTH_URL}?{query}")


@router.get("/google/callback")
async def google_callback(code: str, db: AsyncSession = Depends(get_db)):
    callback_url = f"{settings.BACKEND_URL}/api/auth/google/callback"
    async with httpx.AsyncClient() as client:
        token_resp = await client.post(GOOGLE_TOKEN_URL, data={
            "code": code, "client_id": settings.GOOGLE_CLIENT_ID,
            "client_secret": settings.GOOGLE_CLIENT_SECRET,
            "redirect_uri": callback_url, "grant_type": "authorization_code",
        })
        if token_resp.status_code != 200:
            raise HTTPException(400, f"Google token exchange failed: {token_resp.text}")
        tokens = token_resp.json()

        profile_resp = await client.get(
            GOOGLE_USERINFO_URL,
            headers={"Authorization": f"Bearer {tokens['access_token']}"},
        )
        if profile_resp.status_code != 200:
            raise HTTPException(400, "Failed to fetch Google profile")
        profile = profile_resp.json()

    google_id = profile.get("sub")
    email     = profile.get("email", "")
    name      = profile.get("name", "")
    picture   = profile.get("picture", "")

    result = await db.execute(select(User).where(User.google_id == google_id))
    user = result.scalar_one_or_none()
    if not user:
        result = await db.execute(select(User).where(User.email == email))
        user = result.scalar_one_or_none()

    if user:
        user.name = name; user.picture = picture
        user.google_id = google_id; user.last_login = datetime.now(timezone.utc)
    else:
        user = User(email=email, name=name, picture=picture, google_id=google_id, is_verified=True)
        db.add(user)

    await db.commit()
    await db.refresh(user)
    token = _make_jwt(user)
    return RedirectResponse(f"{settings.FRONTEND_URL}/auth/callback?token={token}")


# ── Me ────────────────────────────────────────────────────────────────────────

@router.get("/me")
async def me(credentials: HTTPAuthorizationCredentials | None = Depends(HTTPBearer(auto_error=False))):
    if not credentials:
        raise HTTPException(401, "Not authenticated")
    payload = decode_jwt(credentials.credentials)
    return {"id": payload["sub"], "email": payload["email"],
            "name": payload["name"], "picture": payload.get("picture", "")}
