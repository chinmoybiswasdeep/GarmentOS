"""The management copilot: read-only tools, run directly or chosen by the local model."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from ..services import copilot, copilot_tools
from .deps import Ctx

router = APIRouter(prefix="/copilot", tags=["copilot"])


class ToolIn(BaseModel):
    args: dict[str, Any] = Field(default_factory=dict)


class AskIn(BaseModel):
    question: str = Field(min_length=5, max_length=500)


@router.get("/tools")
def list_tools(ctx: Ctx) -> list[dict]:
    """The tools the signed-in role may use, with their argument schemas."""
    return copilot_tools.catalogue(ctx.user.role)


@router.post("/tools/{name}")
def run_tool(ctx: Ctx, name: str, body: ToolIn) -> dict:
    """Run one tool without a model. Same rights and arguments as when the model chooses it."""
    return copilot_tools.run(ctx, name, body.args)


@router.post("/ask")
def ask(ctx: Ctx, body: AskIn) -> dict:
    """Needs FULL_AI mode and the local model; refused with `ai_off` otherwise, never answered by a stand-in."""
    return copilot.ask(ctx, body.question)
