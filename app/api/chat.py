from fastapi import APIRouter, HTTPException, Header
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlmodel import select
from app.core.auth import resolve_user_from_token
from app.core.commerce import view_cart_service, clear_cart_service
from app.agent.genie import stream_genie_turn, run_genie_turn, clear_history
from app.database import async_session_factory
from app.models import Order
from app.core.simulator import advance_order_status

router = APIRouter(prefix="/api/chat", tags=["chat"])

class ChatRequest(BaseModel):
    message: str
    reset: bool = False

async def _require_user(authorization: str):
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing Bearer token")
    raw_token = authorization.removeprefix("Bearer ").strip()
    user = await resolve_user_from_token(raw_token)
    if not user:
        raise HTTPException(status_code=401, detail="Invalid Bearer token")
    return raw_token, user

@router.post("/stream")
async def chat_stream(payload: ChatRequest, authorization: str = Header(default="")):
    raw_token, user = await _require_user(authorization)
    if payload.reset:
        clear_history(user.user_id)
    return StreamingResponse(
        stream_genie_turn(raw_token, user, payload.message),
        media_type="text/event-stream",
    )

@router.post("/turn")
async def chat_turn(payload: ChatRequest, authorization: str = Header(default="")):
    raw_token, user = await _require_user(authorization)
    return await run_genie_turn(raw_token, user, payload.message, reset_history=payload.reset)

@router.get("/state")
async def get_live_state(authorization: str = Header(default="")):
    _, user = await _require_user(authorization)
    cart = await view_cart_service(user)

    async with async_session_factory() as session:
        stmt = select(Order).where(Order.user_id == user.user_id).order_by(Order.created_at.desc()).limit(5)
        orders = (await session.exec(stmt)).all()
        orders_out = []
        for o in orders:
            advance_order_status(o)
            session.add(o)
            orders_out.append({
                "order_id": o.id,
                "restaurant_name": o.restaurant_name,
                "status": o.status,
                "total_amount": o.total_amount,
                "eta_minutes": o.eta_minutes,
                "items": o.items,
            })
        await session.commit()

    return {"profile": user, "cart": cart, "orders": orders_out}

@router.post("/cart/clear")
async def clear_user_cart(authorization: str = Header(default="")):
    _, user = await _require_user(authorization)
    return await clear_cart_service(user)
