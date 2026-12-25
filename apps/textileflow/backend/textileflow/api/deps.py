from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Query, Request
from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from ..context import Context
from ..db import get_session
from ..errors import DomainError
from ..models import User
from ..security import Perm, allowed, read_token

COOKIE = "textileflow_session"

# scope="function" commits before the response is sent. The default commits afterwards, and a failed
# commit would then reach the user as a success.
Db = Annotated[Session, Depends(get_session, scope="function")]


class Unauthenticated(DomainError):
    status = 401


def get_context(request: Request, db: Db) -> Context:
    user_id = read_token(request.cookies.get(COOKIE, ""))
    user = db.get(User, user_id) if user_id else None
    if user is None or not user.is_active:
        raise Unauthenticated("signed_out", "Sign in to continue")
    return Context(db, user, request.state.correlation_id)


Ctx = Annotated[Context, Depends(get_context)]


def requires(permission: Perm, *alternatives: Perm):
    """The user needs the permission, or any one of the alternatives."""

    def check(ctx: Ctx) -> None:
        if not any(allowed(ctx.user.role, p) for p in alternatives):
            ctx.require(permission)

    return Depends(check)


class Page:
    def __init__(
        self, page: Annotated[int, Query(ge=1)] = 1, size: Annotated[int, Query(ge=1, le=100)] = 25
    ) -> None:
        self.page, self.size = page, size

    def run(self, db: Session, query: Select, convert) -> dict:
        total = db.scalar(select(func.count()).select_from(query.order_by(None).subquery()))
        rows = db.execute(query.limit(self.size).offset((self.page - 1) * self.size)).all()
        return {
            "items": [convert(*row) for row in rows],
            "total": total,
            "page": self.page,
            "size": self.size,
        }


Paged = Annotated[Page, Depends()]
