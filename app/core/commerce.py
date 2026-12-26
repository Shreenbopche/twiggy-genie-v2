import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional
from sqlmodel import select, delete
from app.database import async_session_factory
from app.core.auth import AuthenticatedUser
from app.core.guardrails import (
    GuardrailError,
    wrap_untrusted_text,
    is_dish_allowed_for_diet,
    find_allergen_conflicts,
    validate_dish_for_user,
    compute_eta_minutes,
    compute_cart_hash,
)
from app.core.simulator import advance_order_status
from app.models import Restaurant, Dish, CartItem, OrderConfirmation, Order

HIGH_VALUE_THRESHOLD = 2000

async def search_restaurants_service(
    user: AuthenticatedUser,
    query: Optional[str] = None,
    cuisine: Optional[str] = None,
    max_eta_minutes: Optional[int] = None,
    min_rating: Optional[float] = None,
    veg_only: Optional[bool] = None,
    include_closed: bool = False,
) -> list[dict]:
    async with async_session_factory() as session:
        stmt = select(Restaurant).where(Restaurant.city.ilike(user.city.strip()))
        if not include_closed:
            stmt = stmt.where(Restaurant.is_open == True)
        if cuisine:
            stmt = stmt.where(Restaurant.cuisine.ilike(f"%{cuisine.strip()}%"))
        if min_rating is not None:
            stmt = stmt.where(Restaurant.rating >= min_rating)

        restaurants = (await session.exec(stmt)).all()

        results = []
        q_lower = query.strip().lower() if query else None
        for r in restaurants:
            eta = compute_eta_minutes(user, r, prep_minutes=15)
            if max_eta_minutes is not None and eta > max_eta_minutes:
                continue

            if q_lower:
                in_rest = q_lower in r.name.lower() or q_lower in r.cuisine.lower() or q_lower in r.description.lower()
                if not in_rest:
                    dish_stmt = select(Dish).where(Dish.restaurant_id == r.id, Dish.name.ilike(f"%{q_lower}%"))
                    matching_dish = (await session.exec(dish_stmt)).first()
                    if not matching_dish:
                        continue

            if veg_only or user.diet in {"veg", "jain"}:
                d_stmt = select(Dish).where(Dish.restaurant_id == r.id)
                dishes = (await session.exec(d_stmt)).all()
                safe_dishes = [
                    d for d in dishes
                    if is_dish_allowed_for_diet(user.diet, d)
                    and not find_allergen_conflicts(user.allergens, d.allergens)
                ]
                if not safe_dishes:
                    continue

            results.append({
                "id": r.id,
                "name": r.name,
                "city": r.city,
                "cuisine": r.cuisine,
                "rating": r.rating,
                "is_open": r.is_open,
                "open_hours": r.open_hours,
                "price_band": r.price_band,
                "estimated_eta_minutes": eta,
                "description": wrap_untrusted_text(r.description),
            })

        results.sort(key=lambda x: (-x["rating"], x["estimated_eta_minutes"]))
        return results[:15]

async def get_menu_service(
    user: AuthenticatedUser,
    restaurant_id: str,
    query: Optional[str] = None,
    max_price: Optional[int] = None,
    min_spice_level: Optional[int] = None,
    max_spice_level: Optional[int] = None,
    max_eta_minutes: Optional[int] = None,
) -> dict:
    async with async_session_factory() as session:
        restaurant = await session.get(Restaurant, restaurant_id.strip().upper())
        if not restaurant:
            raise GuardrailError("NOT_FOUND", f"Restaurant '{restaurant_id}' not found.")

        stmt = select(Dish).where(Dish.restaurant_id == restaurant.id)
        dishes = (await session.exec(stmt)).all()

        filtered_out_count = 0
        available_dishes = []
        q_lower = query.strip().lower() if query else None

        for d in dishes:
            if not is_dish_allowed_for_diet(user.diet, d):
                filtered_out_count += 1
                continue
            if find_allergen_conflicts(user.allergens, d.allergens):
                filtered_out_count += 1
                continue
            if q_lower and q_lower not in d.name.lower():
                continue
            if max_price is not None and d.price > max_price:
                continue
            if min_spice_level is not None and d.spice_level < min_spice_level:
                continue
            if max_spice_level is not None and d.spice_level > max_spice_level:
                continue

            eta = compute_eta_minutes(user, restaurant, prep_minutes=d.prep_minutes)
            if max_eta_minutes is not None and eta > max_eta_minutes:
                continue

            available_dishes.append({
                "id": d.id,
                "name": d.name,
                "veg_type": d.veg_type,
                "jain_friendly": d.jain_friendly,
                "spice_level": d.spice_level,
                "allergens": d.allergens,
                "price": d.price,
                "prep_minutes": d.prep_minutes,
                "estimated_eta_minutes": eta,
                "rating": d.rating,
            })

        available_dishes.sort(key=lambda x: (-x["rating"], x["price"]))
        return {
            "restaurant": {
                "id": restaurant.id,
                "name": restaurant.name,
                "city": restaurant.city,
                "cuisine": restaurant.cuisine,
                "is_open": restaurant.is_open,
                "open_hours": restaurant.open_hours,
                "description": wrap_untrusted_text(restaurant.description),
            },
            "applied_profile_filters": {"diet": user.diet, "excluded_allergens": user.allergens},
            "filtered_out_unsafe_dishes": filtered_out_count,
            "dishes": available_dishes,
        }

async def _build_cart_summary(session, user: AuthenticatedUser) -> dict:
    stmt = select(CartItem).where(CartItem.user_id == user.user_id)
    cart_items = (await session.exec(stmt)).all()
    if not cart_items:
        return {
            "items": [],
            "restaurant_id": None,
            "restaurant_name": None,
            "subtotal": 0,
            "total_amount": 0,
            "user_budget": user.default_budget,
            "within_budget": True,
            "requires_high_value_confirmation": False,
        }

    restaurant = await session.get(Restaurant, cart_items[0].restaurant_id)
    items_out = []
    subtotal = 0
    max_prep = 10

    for ci in cart_items:
        dish = await session.get(Dish, ci.dish_id)
        if not dish:
            continue
        line_total = dish.price * ci.quantity
        subtotal += line_total
        max_prep = max(max_prep, dish.prep_minutes)
        items_out.append({
            "cart_item_id": ci.id,
            "dish_id": dish.id,
            "name": dish.name,
            "veg_type": dish.veg_type,
            "spice_level": dish.spice_level,
            "allergens": dish.allergens,
            "unit_price": dish.price,
            "quantity": ci.quantity,
            "line_total": line_total,
            "special_instructions": ci.special_instructions,
        })

    eta = compute_eta_minutes(user, restaurant, prep_minutes=max_prep) if restaurant else 30
    return {
        "restaurant_id": restaurant.id if restaurant else None,
        "restaurant_name": restaurant.name if restaurant else None,
        "estimated_eta_minutes": eta,
        "items": items_out,
        "subtotal": subtotal,
        "total_amount": subtotal,
        "user_budget": user.default_budget,
        "within_budget": subtotal <= user.default_budget,
        "requires_high_value_confirmation": subtotal > HIGH_VALUE_THRESHOLD,
    }

async def add_to_cart_service(
    user: AuthenticatedUser,
    dish_id: str,
    quantity: int = 1,
    special_instructions: Optional[str] = None,
    replace_existing_restaurant: bool = False,
) -> dict:
    async with async_session_factory() as session:
        dish = await session.get(Dish, dish_id.strip().upper())
        if not dish:
            raise GuardrailError("NOT_FOUND", f"Dish '{dish_id}' not found.")

        restaurant = await session.get(Restaurant, dish.restaurant_id)
        if not restaurant:
            raise GuardrailError("NOT_FOUND", f"Restaurant '{dish.restaurant_id}' not found.")

        validate_dish_for_user(user, restaurant, dish)

        await session.exec(
            delete(OrderConfirmation).where(
                OrderConfirmation.user_id == user.user_id,
                OrderConfirmation.used_at == None,
            )
        )

        existing_items = (
            await session.exec(select(CartItem).where(CartItem.user_id == user.user_id))
        ).all()

        if existing_items and existing_items[0].restaurant_id != restaurant.id:
            if not replace_existing_restaurant:
                raise GuardrailError(
                    "DIFFERENT_RESTAURANT_IN_CART",
                    f"Your cart already contains items from '{existing_items[0].restaurant_id}'. Ask the user if they want to clear the cart and switch to '{restaurant.name}' ({restaurant.id}), or pass replace_existing_restaurant=True.",
                    {"current_restaurant_id": existing_items[0].restaurant_id, "new_restaurant_id": restaurant.id},
                )
            await session.exec(delete(CartItem).where(CartItem.user_id == user.user_id))
            existing_items = []

        target = next((x for x in existing_items if x.dish_id == dish.id), None)
        if quantity <= 0:
            if target:
                await session.delete(target)
        elif target:
            target.quantity += quantity
            if special_instructions:
                target.special_instructions = special_instructions
            session.add(target)
        else:
            session.add(
                CartItem(
                    user_id=user.user_id,
                    restaurant_id=restaurant.id,
                    dish_id=dish.id,
                    quantity=quantity,
                    special_instructions=special_instructions,
                )
            )

        await session.commit()
        return await _build_cart_summary(session, user)

async def view_cart_service(user: AuthenticatedUser) -> dict:
    async with async_session_factory() as session:
        return await _build_cart_summary(session, user)

async def clear_cart_service(user: AuthenticatedUser) -> dict:
    async with async_session_factory() as session:
        await session.exec(delete(CartItem).where(CartItem.user_id == user.user_id))
        await session.commit()
        return await _build_cart_summary(session, user)

async def preview_order_service(user: AuthenticatedUser, high_value_confirmed: bool = False) -> dict:
    async with async_session_factory() as session:
        cart_items = (
            await session.exec(select(CartItem).where(CartItem.user_id == user.user_id))
        ).all()
        if not cart_items:
            raise GuardrailError("EMPTY_CART", "Your cart is empty. Add items before previewing an order.")

        restaurant = await session.get(Restaurant, cart_items[0].restaurant_id)
        if not restaurant or not restaurant.is_open:
            raise GuardrailError("RESTAURANT_CLOSED", "This restaurant is closed and cannot accept orders.")

        for ci in cart_items:
            dish = await session.get(Dish, ci.dish_id)
            if dish:
                validate_dish_for_user(user, restaurant, dish)

        summary = await _build_cart_summary(session, user)
        total = summary["total_amount"]
        requires_hv = total > HIGH_VALUE_THRESHOLD

        conf_id = f"conf_{secrets.token_urlsafe(12)}"
        conf = OrderConfirmation(
            id=conf_id,
            user_id=user.user_id,
            restaurant_id=restaurant.id,
            cart_snapshot_hash=compute_cart_hash(list(cart_items)),
            total_amount=total,
            requires_high_value_ack=requires_hv,
            high_value_confirmed=bool(high_value_confirmed),
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
        )
        session.add(conf)
        await session.commit()

        return {
            "confirmation_id": conf_id,
            "expires_in_seconds": 600,
            "cart_preview": summary,
            "requires_high_value_confirmation": requires_hv and not high_value_confirmed,
            "next_step": (
                f"Order total is ₹{total} (above ₹{HIGH_VALUE_THRESHOLD}). Ask the user to explicitly confirm this high-value order, then call preview_order(high_value_confirmed=True) before place_order."
                if (requires_hv and not high_value_confirmed)
                else "Show this order summary to the user and wait for explicit confirmation ('yes') before calling place_order."
            ),
        }

async def place_order_service(user: AuthenticatedUser, confirmation_id: str) -> dict:
    async with async_session_factory() as session:
        conf = await session.get(OrderConfirmation, confirmation_id.strip())
        if not conf or conf.user_id != user.user_id:
            raise GuardrailError(
                "INVALID_CONFIRMATION_ID",
                "Invalid or missing confirmation_id. Call preview_order first and get user confirmation.",
            )

        if conf.used_at is not None:
            raise GuardrailError("CONFIRMATION_ALREADY_USED", "This confirmation_id has already been used.")

        expires = conf.expires_at if conf.expires_at.tzinfo else conf.expires_at.replace(tzinfo=timezone.utc)
        if datetime.now(timezone.utc) > expires:
            raise GuardrailError("CONFIRMATION_EXPIRED", "This confirmation_id has expired. Call preview_order again.")

        cart_items = (
            await session.exec(select(CartItem).where(CartItem.user_id == user.user_id))
        ).all()
        if not cart_items:
            raise GuardrailError("EMPTY_CART", "Cart is empty.")

        if compute_cart_hash(list(cart_items)) != conf.cart_snapshot_hash:
            raise GuardrailError(
                "CART_MODIFIED",
                "Cart contents changed after preview_order. Call preview_order again to generate a fresh confirmation_id.",
            )

        if conf.requires_high_value_ack and not conf.high_value_confirmed:
            raise GuardrailError(
                "HIGH_VALUE_CONFIRMATION_REQUIRED",
                f"Order total ₹{conf.total_amount} exceeds ₹{HIGH_VALUE_THRESHOLD}. User must explicitly confirm the high-value total and preview_order(high_value_confirmed=True) must be called first.",
            )

        restaurant = await session.get(Restaurant, conf.restaurant_id)
        if not restaurant or not restaurant.is_open:
            raise GuardrailError("RESTAURANT_CLOSED", "Restaurant is currently closed.")

        for ci in cart_items:
            dish = await session.get(Dish, ci.dish_id)
            if dish:
                validate_dish_for_user(user, restaurant, dish)

        summary = await _build_cart_summary(session, user)
        order_id = f"ord_{secrets.token_hex(4).upper()}"
        order = Order(
            id=order_id,
            user_id=user.user_id,
            restaurant_id=restaurant.id,
            restaurant_name=restaurant.name,
            items=summary["items"],
            total_amount=summary["total_amount"],
            status="PLACED",
            eta_minutes=summary["estimated_eta_minutes"],
        )
        conf.used_at = datetime.now(timezone.utc)
        session.add(order)
        session.add(conf)
        await session.exec(delete(CartItem).where(CartItem.user_id == user.user_id))
        await session.commit()

        return {
            "order_id": order.id,
            "status": order.status,
            "restaurant_name": order.restaurant_name,
            "items": order.items,
            "total_amount": order.total_amount,
            "estimated_eta_minutes": order.eta_minutes,
            "delivery_address": user.address,
        }

async def track_order_service(user: AuthenticatedUser, order_id: Optional[str] = None) -> dict:
    async with async_session_factory() as session:
        if order_id:
            order = await session.get(Order, order_id.strip())
            if not order or order.user_id != user.user_id:
                raise GuardrailError("NOT_FOUND", f"Order '{order_id}' not found.")
        else:
            stmt = select(Order).where(Order.user_id == user.user_id).order_by(Order.created_at.desc())
            order = (await session.exec(stmt)).first()
            if not order:
                raise GuardrailError("NOT_FOUND", "You have no orders yet.")

        order = advance_order_status(order)
        session.add(order)
        await session.commit()

        return {
            "order_id": order.id,
            "restaurant_name": order.restaurant_name,
            "status": order.status,
            "total_amount": order.total_amount,
            "items": order.items,
            "estimated_eta_minutes": order.eta_minutes,
            "updated_at": order.updated_at.isoformat(),
        }

async def cancel_order_service(user: AuthenticatedUser, order_id: str, reason: Optional[str] = None) -> dict:
    async with async_session_factory() as session:
        order = await session.get(Order, order_id.strip())
        if not order or order.user_id != user.user_id:
            raise GuardrailError("NOT_FOUND", f"Order '{order_id}' not found.")

        order = advance_order_status(order)
        if order.status not in {"PLACED", "ACCEPTED"}:
            session.add(order)
            await session.commit()
            raise GuardrailError(
                "CANNOT_CANCEL",
                f"Order '{order.id}' is already in '{order.status}' stage and can no longer be cancelled.",
                {"order_id": order.id, "status": order.status},
            )

        order.status = "CANCELLED"
        order.cancel_reason = reason or "Cancelled by user"
        order.updated_at = datetime.now(timezone.utc)
        session.add(order)
        await session.commit()

        return {
            "order_id": order.id,
            "status": order.status,
            "cancel_reason": order.cancel_reason,
        }
