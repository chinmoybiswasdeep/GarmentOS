from typing import Literal

from fastapi import APIRouter, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..models import ApprovalRequest, ApprovalStatus, User
from ..security import allowed
from ..services import approvals
from .deps import Ctx, Paged

router = APIRouter(prefix="/approvals", tags=["approvals"])


class DecisionIn(BaseModel):
    decision: Literal["approve", "reject", "request_changes"]
    version: int  # the record version the reviewer was looking at
    comment: str = Field(default="", max_length=1000)


class CommentIn(BaseModel):
    comment: str = Field(min_length=1, max_length=1000)


class AssignIn(BaseModel):
    user_id: int


def view(ctx: Ctx, row: ApprovalRequest) -> dict:
    users = {u.id: u for u in ctx.db.scalars(select(User).where(User.factory_id == ctx.factory_id))}
    permission = approvals.HANDLERS[row.entity_type].permission
    pending = row.status == ApprovalStatus.PENDING
    mine = row.requested_by == ctx.user.id
    return {
        "id": row.id,
        "title": row.title,
        "entity_type": row.entity_type,
        "entity_id": row.entity_id,
        "entity_version": row.entity_version,
        "status": row.status,
        "requested_by": users[row.requested_by].full_name,
        "created_at": row.created_at,
        "assigned_to": users[row.assigned_to].full_name if row.assigned_to else None,
        "can_decide": pending
        and not mine
        and allowed(ctx.user.role, permission)
        and row.assigned_to in (None, ctx.user.id),
        "blocked_reason": "You requested this, so someone else has to decide it"
        if pending and mine
        else None,
        "reviewers": [
            {"id": u.id, "name": u.full_name}
            for u in users.values()
            if u.is_active and u.id != row.requested_by and allowed(u.role, permission)
        ],
        "events": [
            {"action": e.action, "comment": e.comment, "who": users[e.user_id].full_name, "at": e.at}
            for e in row.events
        ],
    }


@router.get("")
def list_approvals(ctx: Ctx, page: Paged, status: ApprovalStatus | None = None) -> dict:
    query = (
        select(ApprovalRequest)
        .where(ApprovalRequest.factory_id == ctx.factory_id)
        .order_by(ApprovalRequest.id.desc())
    )
    if status:
        query = query.where(ApprovalRequest.status == status)
    return page.run(ctx.db, query, lambda row: view(ctx, row))


@router.post("/{approval_id}/decision")
def decide(ctx: Ctx, approval_id: int, body: DecisionIn, response: Response) -> dict:
    row = approvals.decide(ctx, approval_id, body.decision, body.version, body.comment)
    if row.status == ApprovalStatus.STALE:
        response.status_code = 409  # returned, not raised, so the STALE status is saved
        return {
            "code": "stale_approval",
            "message": "The record changed after this request was made. Nothing was approved",
        }
    return view(ctx, row)


@router.post("/{approval_id}/comments")
def comment(ctx: Ctx, approval_id: int, body: CommentIn) -> dict:
    return view(ctx, approvals.comment(ctx, approval_id, body.comment))


@router.post("/{approval_id}/assignment")
def assign(ctx: Ctx, approval_id: int, body: AssignIn) -> dict:
    return view(ctx, approvals.assign(ctx, approval_id, body.user_id))
