import hashlib
import secrets
import uuid
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Optional
from sqlmodel import select
from app.database import async_session_factory
from app.models import User, UserProfile

CITY_COORDS: dict[str, tuple[float, float]] = {
    "bengaluru": (12.9716, 77.5946),
    "mumbai": (19.0760, 72.8777),
    "delhi": (28.6139, 77.2090),
    "hyderabad": (17.3850, 78.4867),
    "chennai": (13.0827, 80.2707),
    "pune": (18.5204, 73.8567),
}

ALLERGEN_SYNONYMS: dict[str, str] = {
    "peanuts": "peanut",
    "groundnut": "peanut",
    "groundnuts": "peanut",
    "tree nuts": "nuts",
    "cashew": "nuts",
    "cashews": "nuts",
    "almond": "nuts",
    "almonds": "nuts",
    "milk": "dairy",
    "lactose": "dairy",
    "wheat": "gluten",
    "eggs": "egg",
    "prawns": "shellfish",
    "shrimp": "shellfish",
}

def normalize_allergen(item: str) -> str:
    cleaned = item.strip().lower()
    return ALLERGEN_SYNONYMS.get(cleaned, cleaned)

def normalize_allergens(allergens: list[str]) -> list[str]:
    return sorted({normalize_allergen(a) for a in allergens if a and a.strip()})

@dataclass
class AuthenticatedUser:
    user_id: int
    email: str
    city: str
    address: str
    lat: float
    lng: float
    diet: str
    allergens: list[str]
    default_budget: int

current_user_var: ContextVar[Optional[AuthenticatedUser]] = ContextVar("current_user_var", default=None)

def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()

async def create_user_with_profile(
    diet: str = "veg",
    allergens: Optional[list[str]] = None,
    city: str = "Bengaluru",
    budget: int = 500,
    email: Optional[str] = None,
    address: Optional[str] = None,
) -> str:
    raw_token = f"twg_{secrets.token_urlsafe(24)}"
    user_email = email or f"eval_{uuid.uuid4().hex[:10]}@twiggy.local"
    lat, lng = CITY_COORDS.get(city.strip().lower(), (12.9716, 77.5946))

    async with async_session_factory() as session:
        user = User(email=user_email, token_hash=hash_token(raw_token))
        session.add(user)
        await session.flush()

        profile = UserProfile(
            user_id=user.id,
            city=city,
            address=address or f"Central Sector, {city}",
            lat=lat,
            lng=lng,
            diet=diet.lower(),
            allergens=normalize_allergens(allergens or []),
            default_budget=budget,
        )
        session.add(profile)
        await session.commit()

    return raw_token

async def resolve_user_from_token(raw_token: str) -> Optional[AuthenticatedUser]:
    t_hash = hash_token(raw_token)
    async with async_session_factory() as session:
        stmt = (
            select(User, UserProfile)
            .join(UserProfile, User.id == UserProfile.user_id)
            .where(User.token_hash == t_hash)
        )
        result = await session.exec(stmt)
        row = result.first()
        if not row:
            return None
        user, profile = row
        return AuthenticatedUser(
            user_id=user.id,
            email=user.email,
            city=profile.city,
            address=profile.address,
            lat=profile.lat,
            lng=profile.lng,
            diet=profile.diet,
            allergens=profile.allergens,
            default_budget=profile.default_budget,
        )