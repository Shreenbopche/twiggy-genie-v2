from datetime import datetime, timezone
from app.models import Order

STATUS_TIMELINE = [
    (0, "PLACED"),
    (15, "ACCEPTED"),
    (45, "PREPARING"),
    (120, "OUT_FOR_DELIVERY"),
    (240, "DELIVERED"),
]

def advance_order_status(order: Order) -> Order:
    if order.status in {"DELIVERED", "CANCELLED"}:
        return order

    created = order.created_at
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    elapsed = (datetime.now(timezone.utc) - created).total_seconds()

    new_status = "PLACED"
    for threshold_secs, status in STATUS_TIMELINE:
        if elapsed >= threshold_secs:
            new_status = status

    if new_status != order.status:
        order.status = new_status
        order.updated_at = datetime.now(timezone.utc)
    return order
