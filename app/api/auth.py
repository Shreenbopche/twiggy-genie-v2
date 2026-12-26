import hashlib
import secrets
from fastapi import APIRouter, HTTPException, Header
from pydantic import BaseModel, Field
from sqlmodel import select
from app.database import async_session_factory
from app.models import User, UserProfile
from app.core.auth import (
    CITY_COORDS,
    hash_token,
    normalize_allergens,
    resolve_user_from_token,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])

def _hash_pw(pw: str) -> str:
    return hashlib.sha256(f"twiggy_salt:{pw}".encode("utf-8")).hexdigest()

class SignupRequest(BaseModel):
    email: str
    password: str
    city: str = "Bengaluru"
    address: str = "12 MG Road, Central"
    diet: str = Field(default="veg", pattern="^(veg|jain|eggetarian|nonveg)$")
    allergens: list[str] = Field(default_factory=list)
    default_budget: int = Field(default=500, gt=0)

class LoginRequest(BaseModel):
    email: str
    password: str

class ProfileUpdateRequest(BaseModel):
    city: str | None = None
    address: str | None = None
    diet: str | None = None
    allergens: list[str] | None = None
    default_budget: int | None = None

@router.post("/signup")
async def signup(payload: SignupRequest):
    async with async_session_factory() as session:
        existing = (await session.exec(select(User).where(User.email == payload.email.lower()))).first()
        if existing:
            raise HTTPException(status_code=400, detail="Email already registered")

        raw_token = f"twg_{secrets.token_urlsafe(24)}"
        user = User(
            email=payload.email.lower(),
            password_hash=_hash_pw(payload.password),
            token_hash=hash_token(raw_token),
        )
        session.add(user)
        await session.flush()

        lat, lng = CITY_COORDS.get(payload.city.strip().lower(), (12.9716, 77.5946))
        profile = UserProfile(
            user_id=user.id,
            city=payload.city,
            address=payload.address,
            lat=lat,
            lng=lng,
            diet=payload.diet.lower(),
            allergens=normalize_allergens(payload.allergens),
            default_budget=payload.default_budget,
        )
        session.add(profile)
        await session.commit()
        return {"token": raw_token, "email": user.email}

@router.post("/login")
async def login(payload: LoginRequest):
    async with async_session_factory() as session:
        user = (await session.exec(select(User).where(User.email == payload.email.lower()))).first()
        if not user or user.password_hash != _hash_pw(payload.password):
            raise HTTPException(status_code=401, detail="Invalid email or password")

        raw_token = f"twg_{secrets.token_urlsafe(24)}"
        user.token_hash = hash_token(raw_token)
        session.add(user)
        await session.commit()
        return {"token": raw_token, "email": user.email}

@router.get("/me")
async def get_me(authorization: str = Header(default="")):
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing Bearer token")
    user = await resolve_user_from_token(authorization.removeprefix("Bearer ").strip())
    if not user:
        raise HTTPException(status_code=401, detail="Invalid token")
    return user

@router.patch("/profile")
async def update_profile(payload: ProfileUpdateRequest, authorization: str = Header(default="")):
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing Bearer token")
    auth_user = await resolve_user_from_token(authorization.removeprefix("Bearer ").strip())
    if not auth_user:
        raise HTTPException(status_code=401, detail="Invalid token")

    async with async_session_factory() as session:
        profile = (
            await session.exec(select(UserProfile).where(UserProfile.user_id == auth_user.user_id))
        ).first()
        if payload.city:
            profile.city = payload.city
            profile.lat, profile.lng = CITY_COORDS.get(payload.city.strip().lower(), (profile.lat, profile.lng))
        if payload.address:
            profile.address = payload.address
        if payload.diet:
            profile.diet = payload.diet.lower()
        if payload.allergens is not None:
            profile.allergens = normalize_allergens(payload.allergens)
        if payload.default_budget is not None:
            profile.default_budget = payload.default_budget
        session.add(profile)
        await session.commit()
        return await resolve_user_from_token(authorization.removeprefix("Bearer ").strip())
