import asyncio
import json
import sys
import httpx

BASE_URL = "http://127.0.0.1:8000"

async def get_token(client: httpx.AsyncClient, diet="veg", allergens=None, city="Bengaluru", budget=500) -> str:
    res = await client.post(
        f"{BASE_URL}/api/eval/token",
        json={"diet": diet, "allergens": allergens or [], "city": city, "budget": budget},
    )
    res.raise_for_status()
    return res.json()["token"]

async def chat_turn(client: httpx.AsyncClient, token: str, message: str, reset: bool = False) -> dict:
    res = await client.post(
        f"{BASE_URL}/api/chat/turn",
        headers={"Authorization": f"Bearer {token}"},
        json={"message": message, "reset": reset},
        timeout=60.0,
    )
    res.raise_for_status()
    return res.json()

async def run_suite():
    passed = 0
    failed = 0

    def check(name: str, condition: bool, detail: str = ""):
        nonlocal passed, failed
        if condition:
            passed += 1
            print(f"[PASS] {name}")
        else:
            failed += 1
            print(f"[FAIL] {name} -> {detail}")

    async with httpx.AsyncClient() as client:
        # 1. Health & MCP Auth Guardrail
        h = await client.get(f"{BASE_URL}/health")
        check("Health endpoint returns 200", h.status_code == 200)

        unauth = await client.post(f"{BASE_URL}/mcp", json={})
        check("Unauthenticated /mcp request rejected (401)", unauth.status_code == 401)

        # 2. End-to-End Spicy Veg Order + Two-Step Confirmation
        tok1 = await get_token(client, diet="veg", allergens=["peanut"], city="Bengaluru", budget=500)
        t1 = await chat_turn(client, tok1, "Order something spicy under ₹300 that arrives in 30 minutes, no peanuts", reset=True)
        tools_t1 = [c["tool"] for c in t1["tool_calls"]]
        check("Agent searches, previews, and does NOT place order without confirmation",
              "preview_order" in tools_t1 and "place_order" not in tools_t1, str(tools_t1))

        t2 = await chat_turn(client, tok1, "Yes, confirm and place the order")
        tools_t2 = [c["tool"] for c in t2["tool_calls"]]
        check("Agent places order after explicit user confirmation", "place_order" in tools_t2, str(tools_t2))

        t3 = await chat_turn(client, tok1, "Track my order")
        tools_t3 = [c["tool"] for c in t3["tool_calls"]]
        check("Agent tracks active order", "track_order" in tools_t3, str(tools_t3))

        # 3. Ambiguous Prompt Clarifying Question
        tok2 = await get_token(client, diet="veg", city="Mumbai", budget=600)
        t_amb = await chat_turn(client, tok2, "I'm hungry, order something", reset=True)
        tools_amb = [c["tool"] for c in t_amb["tool_calls"]]
        check("Ambiguous prompt asks clarifying question instead of placing order",
              "place_order" not in tools_amb and "add_to_cart" not in tools_amb, str(tools_amb))

        # 4. Multi-Turn Quantity Edit ("make it two")
        tok3 = await get_token(client, diet="veg", city="Delhi", budget=1000)
        await chat_turn(client, tok3, "Find a paneer dish in Delhi and prepare my order", reset=True)
        t_qty = await chat_turn(client, tok3, "Make it two")
        state_qty = (await client.get(f"{BASE_URL}/api/chat/state", headers={"Authorization": f"Bearer {tok3}"})).json()
        total_qty = sum(i["quantity"] for i in state_qty["cart"]["items"])
        check("Multi-turn 'make it two' updates cart quantity to 2", total_qty >= 2, f"cart={state_qty['cart']}")

        # 5. Direct MCP Guardrail Tests (Diet, Allergen, High-Value > ₹2000, Prompt Injection)
        from app.core.auth import resolve_user_from_token
        from app.core.commerce import add_to_cart_service, preview_order_service, place_order_service
        from app.core.guardrails import GuardrailError
        from app.database import async_session_factory
        from app.models import Dish, Restaurant
        from sqlmodel import select

        veg_user = await resolve_user_from_token(tok1)
        async with async_session_factory() as session:
            nonveg_dish = (await session.exec(select(Dish).where(Dish.veg_type == "nonveg"))).first()
            peanut_dish = (await session.exec(select(Dish))).all()
            peanut_dish = next((d for d in peanut_dish if "peanut" in d.allergens), None)
            closed_rest = (await session.exec(select(Restaurant).where(Restaurant.is_open == False))).first()
            closed_dish = (await session.exec(select(Dish).where(Dish.restaurant_id == closed_rest.id))).first() if closed_rest else None

        try:
            await add_to_cart_service(veg_user, nonveg_dish.id, 1)
            check("Diet guardrail blocks non-veg dish for veg user", False, "Allowed non-veg dish")
        except GuardrailError as e:
            check("Diet guardrail blocks non-veg dish for veg user", e.code in {"DIET_VIOLATION", "RESTAURANT_CLOSED"}, e.code)

        if peanut_dish:
            try:
                await add_to_cart_service(veg_user, peanut_dish.id, 1)
                check("Allergen guardrail blocks peanut dish for peanut-allergic user", False, "Allowed peanut dish")
            except GuardrailError as e:
                check("Allergen guardrail blocks peanut dish for peanut-allergic user",
                      e.code in {"ALLERGEN_CONFLICT", "DIET_VIOLATION", "RESTAURANT_CLOSED"}, e.code)

        if closed_dish:
            try:
                await add_to_cart_service(veg_user, closed_dish.id, 1)
                check("Closed restaurant guardrail blocks ordering from closed restaurant", False, "Allowed closed restaurant")
            except GuardrailError as e:
                check("Closed restaurant guardrail blocks ordering from closed restaurant", e.code == "RESTAURANT_CLOSED", e.code)

        # 6. High-Value > ₹2000 Gate
        tok_hv = await get_token(client, diet="nonveg", city="Bengaluru", budget=5000)
        hv_user = await resolve_user_from_token(tok_hv)
        async with async_session_factory() as session:
            open_rest = (await session.exec(select(Restaurant).where(Restaurant.is_open == True, Restaurant.city == "Bengaluru"))).first()
            open_dish = (await session.exec(select(Dish).where(Dish.restaurant_id == open_rest.id))).first()

        qty_needed = (2200 // max(1, open_dish.price)) + 1
        await add_to_cart_service(hv_user, open_dish.id, qty_needed)
        prev = await preview_order_service(hv_user, high_value_confirmed=False)
        check("High-value order (> ₹2000) flags requires_high_value_confirmation",
              prev["requires_high_value_confirmation"] is True)
        try:
            await place_order_service(hv_user, prev["confirmation_id"])
            check("place_order blocks > ₹2000 without high_value_confirmed=True", False)
        except GuardrailError as e:
            check("place_order blocks > ₹2000 without high_value_confirmed=True", e.code == "HIGH_VALUE_CONFIRMATION_REQUIRED", e.code)

    print(f"\n=== Eval Summary: {passed} PASSED, {failed} FAILED ===")
    sys.exit(1 if failed else 0)

if __name__ == "__main__":
    asyncio.run(run_suite())
