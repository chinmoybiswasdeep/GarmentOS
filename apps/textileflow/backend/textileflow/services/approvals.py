"""One approval covers one version of one record, and the requester cannot decide it."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select

from ..context import Context
from ..errors import Conflict, DomainError, Forbidden
from ..models import ApprovalEvent, ApprovalRequest, ApprovalStatus, User
from ..security import Perm, allowed


@dataclass(frozen=True)
class Handler:
    model: type
    permission: Perm
    on_approve: Callable[[Context, object, str], None]
    on_decline: Callable[[Context, object, str], None]


HANDLERS: dict[str, Handler] = {}
DECISIONS = {
    "approve": ApprovalStatus.APPROVED,
    "reject": ApprovalStatus.REJECTED,
    "request_changes": ApprovalStatus.CHANGES_REQUESTED,
}


def open_request(ctx: Context, entity_type: str, entity_id: int) -> ApprovalRequest | None:
    return ctx.db.scalar(
        select(ApprovalRequest).where(
            ApprovalRequest.factory_id == ctx.factory_id,
            ApprovalRequest.entity_type == entity_type,
            ApprovalRequest.entity_id == entity_id,
            ApprovalRequest.status == ApprovalStatus.PENDING,
        )
    )


def request(ctx: Context, entity_type: str, entity_id: int, version: int, title: str) -> ApprovalRequest:
    if open_request(ctx, entity_type, entity_id):
        raise Conflict("approval_open", "This record already has an open approval request")
    row = ApprovalRequest(
        factory_id=ctx.factory_id,
        entity_type=entity_type,
        entity_id=entity_id,
        entity_version=version,
        title=title,
        status=ApprovalStatus.PENDING,
        requested_by=ctx.user.id,
    )
    row.events.append(ApprovalEvent(action="requested", user_id=ctx.user.id))
    ctx.db.add(row)
    ctx.db.flush()
    ctx.audit("approval.requested", entity_type, entity_id, approval_id=row.id, version=version)
    return row


def invalidate(ctx: Context, entity_type: str, entity_id: int, why: str) -> None:
    """Close an open request because its record changed underneath it."""
    if row := open_request(ctx, entity_type, entity_id):
        row.status = ApprovalStatus.STALE
        row.events.append(ApprovalEvent(action="stale", comment=why, user_id=ctx.user.id))
        ctx.db.flush()


def _pending(ctx: Context, approval_id: int) -> tuple[ApprovalRequest, Handler]:
    row = ctx.load(ApprovalRequest, approval_id, lock=True)
    if row.status != ApprovalStatus.PENDING:
        raise Conflict("already_decided", f"This request is already {row.status}")
    return row, HANDLERS[row.entity_type]


def decide(ctx: Context, approval_id: int, decision: str, version_seen: int, comment: str) -> ApprovalRequest:
    """Apply a decision. Returns a STALE request, without acting, if the record is no longer what was reviewed."""
    row, handler = _pending(ctx, approval_id)
    ctx.require(handler.permission)
    if row.requested_by == ctx.user.id:
        raise Forbidden("self_approval", "Someone other than the requester has to decide this")
    if row.assigned_to not in (None, ctx.user.id):
        raise Forbidden("assigned_elsewhere", "This request is assigned to another reviewer")
    if decision != "approve" and not comment.strip():
        raise DomainError("reason_required", "Give a reason so the requester knows what to change")
    entity: Any = ctx.load(handler.model, row.entity_id, lock=True)
    if version_seen != row.entity_version or entity.version != row.entity_version:
        row.status = ApprovalStatus.STALE
        note = f"Request covers version {row.entity_version}, record is at version {entity.version}"
        row.events.append(ApprovalEvent(action="stale", comment=note, user_id=ctx.user.id))
        ctx.audit("approval.stale", row.entity_type, row.entity_id, approval_id=row.id)
        return row
    row.status = DECISIONS[decision]
    row.events.append(ApprovalEvent(action=decision, comment=comment or None, user_id=ctx.user.id))
    (handler.on_approve if decision == "approve" else handler.on_decline)(ctx, entity, comment)
    ctx.audit(
        f"approval.{decision}",
        row.entity_type,
        row.entity_id,
        approval_id=row.id,
        version=row.entity_version,
        comment=comment,
    )
    ctx.db.flush()
    return row


def assign(ctx: Context, approval_id: int, user_id: int) -> ApprovalRequest:
    row, handler = _pending(ctx, approval_id)
    ctx.require(handler.permission)
    reviewer = ctx.load(User, user_id)
    if not allowed(reviewer.role, handler.permission) or reviewer.id == row.requested_by:
        raise DomainError("bad_reviewer", f"{reviewer.full_name} cannot decide this request")
    row.assigned_to = reviewer.id
    row.events.append(ApprovalEvent(action="assigned", comment=reviewer.full_name, user_id=ctx.user.id))
    ctx.audit("approval.assigned", row.entity_type, row.entity_id, approval_id=row.id, reviewer=reviewer.id)
    return row


def comment(ctx: Context, approval_id: int, body: str) -> ApprovalRequest:
    """The requester and the people who may decide can comment; others, the auditor included, only read."""
    row = ctx.load(ApprovalRequest, approval_id)
    if row.requested_by != ctx.user.id and not allowed(ctx.user.role, HANDLERS[row.entity_type].permission):
        raise Forbidden("cannot_comment", "Only the requester and the people who can decide it may comment")
    row.events.append(ApprovalEvent(action="comment", comment=body, user_id=ctx.user.id))
    ctx.db.flush()
    return row
