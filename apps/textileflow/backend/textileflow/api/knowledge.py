from typing import Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from ..services import answers, knowledge
from .deps import Ctx

router = APIRouter(prefix="/knowledge", tags=["knowledge"])


@router.get("/documents")
def documents(ctx: Ctx) -> list[dict]:
    """Current handbook documents in the departments the user's role may read."""
    return knowledge.documents(ctx)


@router.get("/search")
def search(
    ctx: Ctx,
    q: str = Query(min_length=3, max_length=500),
    k: int = Query(5, ge=1, le=10),
    mode: Literal["hybrid", "vector", "text"] = "hybrid",
) -> dict:
    """Sections that match the question, best first. Only departments the role may read are searched."""
    return knowledge.search(ctx, q, k, mode)


class AskIn(BaseModel):
    question: str = Field(min_length=3, max_length=500)


@router.post("/ask")
def ask(ctx: Ctx, body: AskIn) -> dict:
    """Answer from the handbook with citations, or say the evidence is insufficient. Needs FULL_AI mode."""
    return answers.ask(ctx, body.question)
