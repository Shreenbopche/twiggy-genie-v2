from fastapi import APIRouter
from pydantic import BaseModel, Field
from app.core.auth import create_user_with_profile

router = APIRouter(prefix="/api/eval", tags=["eval"])

class EvalTokenRequest(BaseModel):
    diet: str = Field(default="veg", pattern="^(veg|jain|eggetarian|nonveg)$")
    allergens: list[str] = Field(default_factory=list)
    city: str = Field(default="Bengaluru")
    budget: int = Field(default=500, gt=0)

class EvalTokenResponse(BaseModel):
    token: str

@router.post("/token", response_model=EvalTokenResponse)
async def issue_eval_token(payload: EvalTokenRequest):
    token = await create_user_with_profile(
        diet=payload.diet,
        allergens=payload.allergens,
        city=payload.city,
        budget=payload.budget,
    )
    return EvalTokenResponse(token=token)
