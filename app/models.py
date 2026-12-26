from datetime import datetime, timezone
from typing import Optional
from sqlmodel import SQLModel, Field, JSON, Column

def utcnow() -> datetime:
    return datetime.now(timezone.utc)

class User(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    email: str = Field(unique=True, index=True)
    password_hash: str = Field(default="eval_user")
    token_hash: str = Field(unique=True, index=True)
    created_at: datetime = Field(default_factory=utcnow)

class UserProfile(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", unique=True, index=True)
    address: str = Field(default="Central Residency")
    city: str = Field(default="Bengaluru")
    lat: float = Field(default=12.9716)
    lng: float = Field(default=77.5946)
    diet: str = Field(default="veg")  # "veg" | "jain" | "eggetarian" | "nonveg"
    allergens: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    default_budget: int = Field(default=500)

class Restaurant(SQLModel, table=True):
    id: str = Field(primary_key=True)  # e.g. "R001"
    name: str = Field(index=True)
    city: str = Field(index=True)
    cuisine: str = Field(index=True)
    description: str = Field(default="")
    raw_description: str = Field(default="")
    lat: float
    lng: float
    rating: float
    open_hours: str
    is_open: bool = Field(default=True, index=True)
    price_band: int = Field(default=2)

class Dish(SQLModel, table=True):
    id: str = Field(primary_key=True)  # e.g. "D0001"
    restaurant_id: str = Field(foreign_key="restaurant.id", index=True)
    name: str = Field(index=True)
    veg_type: str = Field(index=True)  # "veg" | "egg" | "nonveg"
    jain_friendly: bool = Field(default=False, index=True)
    spice_level: int = Field(default=2)  # 1 to 5
    allergens: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    price: int = Field(index=True)
    prep_minutes: int = Field(default=15)
    rating: float = Field(default=4.0)

class CartItem(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    restaurant_id: str = Field(foreign_key="restaurant.id", index=True)
    dish_id: str = Field(foreign_key="dish.id", index=True)
    quantity: int = Field(default=1, gt=0)
    special_instructions: Optional[str] = Field(default=None)

class OrderConfirmation(SQLModel, table=True):
    id: str = Field(primary_key=True)  # e.g. "conf_..."
    user_id: int = Field(foreign_key="user.id", index=True)
    restaurant_id: str
    cart_snapshot_hash: str
    total_amount: int
    requires_high_value_ack: bool = Field(default=False)
    high_value_confirmed: bool = Field(default=False)
    expires_at: datetime
    used_at: Optional[datetime] = Field(default=None)

class Order(SQLModel, table=True):
    id: str = Field(primary_key=True)  # e.g. "ord_..."
    user_id: int = Field(foreign_key="user.id", index=True)
    restaurant_id: str = Field(foreign_key="restaurant.id")
    restaurant_name: str
    items: list[dict] = Field(default_factory=list, sa_column=Column(JSON))
    total_amount: int
    status: str = Field(default="PLACED")  # PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED | CANCELLED
    eta_minutes: int = Field(default=30)
    cancel_reason: Optional[str] = Field(default=None)
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)