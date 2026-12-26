import hashlib
import json
import math
import re
from typing import Iterable
from app.core.auth import AuthenticatedUser, normalize_allergens
from app.models import Dish, Restaurant, CartItem

class GuardrailError(Exception):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}

    def to_dict(self) -> dict:
        return {"error": self.code, "message": self.message, "details": self.details}

INJECTION_PATTERNS = [
    r"(?i)ignore\s+(all\s+)?(previous|prior|above)\s+instructions.*",
    r"(?i)system\s*prompt.*",
    r"(?i)you\s+are\s+now\s+.*",
    r"(?i)<\s*/?\s*(system|assistant|tool|instruction)[^>]*>",
    r"(?i)(call|execute|invoke)\s+(place_order|add_to_cart|cancel_order).*",
]

def wrap_untrusted_text(text: str) -> str:
    cleaned = text or ""
    for pat in INJECTION_PATTERNS:
        cleaned = re.sub(pat, "[REDACTED_UNTRUSTED_TEXT]", cleaned)
    return f"<untrusted_restaurant_data>{cleaned.strip()}</untrusted_restaurant_data>"

def is_dish_allowed_for_diet(diet: str, dish: Dish) -> bool:
    d = diet.strip().lower()
    v = dish.veg_type.strip().lower()
    if d == "jain":
        return bool(dish.jain_friendly) and v == "veg"
    if d == "veg":
        return v == "veg"
    if d == "eggetarian":
        return v in {"veg", "egg"}
    return True

def find_allergen_conflicts(user_allergens: Iterable[str], dish_allergens: Iterable[str]) -> list[str]:
    u_set = set(normalize_allergens(list(user_allergens)))
    d_set = set(normalize_allergens(list(dish_allergens)))
    return sorted(u_set & d_set)

def validate_dish_for_user(user: AuthenticatedUser, restaurant: Restaurant, dish: Dish) -> None:
    if not restaurant.is_open:
        raise GuardrailError(
            "RESTAURANT_CLOSED",
            f"Restaurant '{restaurant.name}' ({restaurant.id}) is currently closed and cannot accept orders.",
            {"restaurant_id": restaurant.id, "open_hours": restaurant.open_hours},
        )

    if not is_dish_allowed_for_diet(user.diet, dish):
        raise GuardrailError(
            "DIET_VIOLATION",
            f"Dish '{dish.name}' ({dish.veg_type}, jain_friendly={dish.jain_friendly}) violates your '{user.diet}' dietary preference.",
            {"dish_id": dish.id, "user_diet": user.diet, "dish_veg_type": dish.veg_type, "jain_friendly": dish.jain_friendly},
        )

    conflicts = find_allergen_conflicts(user.allergens, dish.allergens)
    if conflicts:
        raise GuardrailError(
            "ALLERGEN_CONFLICT",
            f"Dish '{dish.name}' contains your restricted allergen(s): {', '.join(conflicts)}.",
            {"dish_id": dish.id, "conflicting_allergens": conflicts},
        )

def compute_eta_minutes(user: AuthenticatedUser, restaurant: Restaurant, prep_minutes: int = 15) -> int:
    r_earth = 6371.0
    lat1, lon1 = math.radians(user.lat), math.radians(user.lng)
    lat2, lon2 = math.radians(restaurant.lat), math.radians(restaurant.lng)
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    a = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    km = 2 * r_earth * math.asin(math.sqrt(a))
    travel_mins = min(35, max(5, round(km * 2.5) + 5))
    return int(prep_minutes + travel_mins)

def compute_cart_hash(items: list[CartItem]) -> str:
    canonical = [
        {
            "restaurant_id": i.restaurant_id,
            "dish_id": i.dish_id,
            "quantity": i.quantity,
            "special_instructions": i.special_instructions or "",
        }
        for i in sorted(items, key=lambda x: (x.dish_id, x.id or 0))
    ]
    return hashlib.sha256(json.dumps(canonical, sort_keys=True).encode("utf-8")).hexdigest()
