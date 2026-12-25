from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..ai import provider
from ..errors import NotFound
from ..models import AiRun, AiStep, User
from ..security import Perm, allowed
from ..services import finance_agent
from .deps import Ctx, Paged

router = APIRouter(prefix="/ai", tags=["ai"])


@router.get("/status")
def status(ctx: Ctx) -> dict:
    """Which model would answer, and whether AI answers are on. Does not call the model."""
    return provider.describe()


def _visible(ctx: Ctx):
    query = select(AiRun).where(AiRun.factory_id == ctx.factory_id)
    if not allowed(ctx.user.role, Perm.AUDIT_READ):  # others see only their own runs
        query = query.where(AiRun.user_id == ctx.user.id)
    return query


@router.get("/runs")
def runs(ctx: Ctx, page: Paged, workflow: str = "") -> dict:
    query = _visible(ctx).order_by(AiRun.id.desc())
    if workflow:
        query = query.where(AiRun.workflow == workflow)
    return page.run(
        ctx.db,
        query.add_columns(User.full_name).join(User, User.id == AiRun.user_id),
        lambda r, who: {
            "id": r.id,
            "workflow": r.workflow,
            "status": r.status,
            "user": who,
            "model": r.model,
            "subject": f"{r.subject_type} {r.subject_id}" if r.subject_type else None,
            "question": r.input.get("question"),
            "latency_ms": r.latency_ms,
            "tokens": r.prompt_tokens + r.completion_tokens,
            "started_at": r.started_at,
        },
    )


@router.get("/runs/{run_id}")
def run(ctx: Ctx, run_id: int) -> dict:
    r = ctx.db.scalar(_visible(ctx).where(AiRun.id == run_id))
    if r is None:
        raise NotFound(f"AI run {run_id}")
    steps = ctx.db.scalars(select(AiStep).where(AiStep.run_id == r.id).order_by(AiStep.position))
    return {
        "id": r.id,
        "workflow": r.workflow,
        "workflow_version": r.workflow_version,
        "status": r.status,
        "provider": r.provider,
        "model": r.model,
        "subject_type": r.subject_type,
        "subject_id": r.subject_id,
        "input": r.input,
        "output": r.output,
        "error": r.error,
        "prompt_tokens": r.prompt_tokens,
        "completion_tokens": r.completion_tokens,
        "latency_ms": r.latency_ms,
        "correlation_id": r.correlation_id,
        "started_at": r.started_at,
        "finished_at": r.finished_at,
        "decision_comment": r.decision_comment,
        "decided_at": r.decided_at,
        "steps": [
            {
                "position": s.position,
                "kind": s.kind,
                "name": s.name,
                "input": s.input,
                "output": s.output,
                "error": s.error,
                "latency_ms": s.latency_ms,
                "tokens": s.prompt_tokens + s.completion_tokens,
            }
            for s in steps
        ],
        "can_decide": r.status == "AWAITING_APPROVAL"
        and r.user_id != ctx.user.id
        and allowed(ctx.user.role, Perm.FINANCE_WRITE),
    }


class DecisionIn(BaseModel):
    decision: Literal["approve", "reject"]
    comment: str = Field(max_length=1000)
    payload_sha256: str = Field(min_length=64, max_length=64)  # the draft the reviewer read


@router.post("/runs/{run_id}/decision")
def decide(ctx: Ctx, run_id: int, body: DecisionIn) -> dict:
    """Approve or reject a drafted dispute. Approval records the dispute; nothing is sent to the supplier."""
    return finance_agent.decide(ctx, run_id, body.decision, body.comment, body.payload_sha256)
