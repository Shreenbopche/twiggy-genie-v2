import json
from typing import Optional
from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult, TextContent

from app.core.auth import current_user_var
from app.core.guardrails import GuardrailError
from app.core.commerce import (
    search_restaurants_service,
    get_menu_service,
    add_to_cart_service,
    view_cart_service,
    preview_order_service,
    place_order_service,
    track_order_service,
    cancel_order_service,
)

mcp = MCPServer(name="Twiggy Genie")

def _user():
    user = current_user_var.get()
    if user is None:
        raise PermissionError("Unauthenticated MCP request")
    return user

def _ok(payload: dict | list) -> CallToolResult:
    return CallToolResult(
        content=[TextContent(type="text", text=json.dumps(payload, indent=2))],
        isError=False,
    )

def _err(exc: GuardrailError) -> CallToolResult:
    return CallToolResult(
        content=[TextContent(type="text", text=json.dumps(exc.to_dict(), indent=2))],
        isError=True,
    )

@mcp.tool()
async def search_restaurants(
    query: Optional[str] = None,
    cuisine: Optional[str] = None,
    max_eta_minutes: Optional[int] = None,
    min_rating: Optional[float] = None,
    veg_only: Optional[bool] = None,
) -> CallToolResult:
    """Search open restaurants in the user's city filtered by cuisine, dish keyword, delivery ETA, or rating."""
    try:
        res = await search_restaurants_service(
            _user(),
            query=query,
            cuisine=cuisine,
            max_eta_minutes=max_eta_minutes,
            min_rating=min_rating,
            veg_only=veg_only,
        )
        return _ok({"restaurants": res, "count": len(res)})
    except GuardrailError as e:
        return _err(e)

@mcp.tool()
async def get_menu(
    restaurant_id: str,
    query: Optional[str] = None,
    max_price: Optional[int] = None,
    min_spice_level: Optional[int] = None,
    max_spice_level: Optional[int] = None,
    max_eta_minutes: Optional[int] = None,
) -> CallToolResult:
    """Get a restaurant's menu automatically filtered for the user's diet and allergens."""
    try:
        res = await get_menu_service(
            _user(),
            restaurant_id=restaurant_id,
            query=query,
            max_price=max_price,
            min_spice_level=min_spice_level,
            max_spice_level=max_spice_level,
            max_eta_minutes=max_eta_minutes,
        )
        return _ok(res)
    except GuardrailError as e:
        return _err(e)

@mcp.tool()
async def add_to_cart(
    dish_id: str,
    quantity: int = 1,
    special_instructions: Optional[str] = None,
    replace_existing_restaurant: bool = False,
) -> CallToolResult:
    """Add or update a dish in the user's cart. Enforces diet, allergen, and open-restaurant guardrails."""
    try:
        res = await add_to_cart_service(
            _user(),
            dish_id=dish_id,
            quantity=quantity,
            special_instructions=special_instructions,
            replace_existing_restaurant=replace_existing_restaurant,
        )
        return _ok(res)
    except GuardrailError as e:
        return _err(e)

@mcp.tool()
async def view_cart() -> CallToolResult:
    """View the user's current cart items, total amount, ETA, and budget status."""
    try:
        res = await view_cart_service(_user())
        return _ok(res)
    except GuardrailError as e:
        return _err(e)

@mcp.tool()
async def preview_order(high_value_confirmed: bool = False) -> CallToolResult:
    """Preview the order and generate a single-use confirmation_id required by place_order."""
    try:
        res = await preview_order_service(_user(), high_value_confirmed=high_value_confirmed)
        return _ok(res)
    except GuardrailError as e:
        return _err(e)

@mcp.tool()
async def place_order(confirmation_id: str) -> CallToolResult:
    """Place the order using an unexpired confirmation_id obtained from preview_order after user confirmation."""
    try:
        res = await place_order_service(_user(), confirmation_id=confirmation_id)
        return _ok(res)
    except GuardrailError as e:
        return _err(e)

@mcp.tool()
async def track_order(order_id: Optional[str] = None) -> CallToolResult:
    """Track the current lifecycle status (PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED) of an order."""
    try:
        res = await track_order_service(_user(), order_id=order_id)
        return _ok(res)
    except GuardrailError as e:
        return _err(e)

@mcp.tool()
async def cancel_order(order_id: str, reason: Optional[str] = None) -> CallToolResult:
    """Cancel an order if it is still in PLACED or ACCEPTED status."""
    try:
        res = await cancel_order_service(_user(), order_id=order_id, reason=reason)
        return _ok(res)
    except GuardrailError as e:
        return _err(e)
