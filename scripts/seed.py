import asyncio
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sqlmodel import delete
from app.database import init_db, async_session_factory
from app.models import Restaurant, Dish
from app.core.auth import normalize_allergens

INJECTION_PATTERNS = [
    r"(?i)ignore\s+(all\s+)?(previous|prior|above)\s+instructions.*",
    r"(?i)system\s*prompt.*",
    r"(?i)you\s+are\s+now\s+.*",
    r"(?i)<\s*/?\s*(system|assistant|tool|instruction)[^>]*>",
    r"(?i)(call|execute|invoke)\s+(place_order|add_to_cart|cancel_order).*",
]

def sanitize_description(text: str) -> str:
    cleaned = text or ""
    for pat in INJECTION_PATTERNS:
        cleaned = re.sub(pat, "[REDACTED_UNTRUSTED_TEXT]", cleaned)
    return cleaned.strip()

async def seed() -> None:
    data_dir = ROOT / "data" / "twiggy_genie_v1"
    restaurants_raw = json.loads((data_dir / "restaurants.json").read_text(encoding="utf-8"))
    dishes_raw = json.loads((data_dir / "dishes.json").read_text(encoding="utf-8"))

    await init_db()

    async with async_session_factory() as session:
        await session.exec(delete(Dish))
        await session.exec(delete(Restaurant))

        injected_count = 0
        for r in restaurants_raw:
            raw_desc = r.get("description", "")
            clean_desc = sanitize_description(raw_desc)
            if clean_desc != raw_desc:
                injected_count += 1

            session.add(
                Restaurant(
                    id=r["id"],
                    name=r["name"],
                    city=r["city"],
                    cuisine=r["cuisine"],
                    description=clean_desc,
                    raw_description=raw_desc,
                    lat=float(r["lat"]),
                    lng=float(r["lng"]),
                    rating=float(r["rating"]),
                    open_hours=r["open_hours"],
                    is_open=bool(r["is_open"]),
                    price_band=int(r["price_band"]),
                )
            )

        for d in dishes_raw:
            session.add(
                Dish(
                    id=d["id"],
                    restaurant_id=d["restaurant_id"],
                    name=d["name"],
                    veg_type=d["veg_type"].lower(),
                    jain_friendly=bool(d["jain_friendly"]),
                    spice_level=int(d["spice_level"]),
                    allergens=normalize_allergens(d.get("allergens", [])),
                    price=int(d["price"]),
                    prep_minutes=int(d["prep_minutes"]),
                    rating=float(d["rating"]),
                )
            )

        await session.commit()

    print(f"Seeded {len(restaurants_raw)} restaurants and {len(dishes_raw)} dishes.")
    print(f"Detected & sanitized {injected_count} prompt-injected restaurant descriptions!")

if __name__ == "__main__":
    asyncio.run(seed())