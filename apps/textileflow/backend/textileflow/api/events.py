"""Events from other GarmentOS applications, delivered by their relays and signed (garmentos_integration)."""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from garmentos_integration.inbox import Refused
from garmentos_integration.inbox import receive as receive_event
from garmentos_integration.signing import PRODUCER, SIGNATURE

from ..config import get_settings
from ..errors import DomainError
from ..models import InboxEvent
from ..services.consumers import HANDLERS
from .deps import Db, Unauthenticated

router = APIRouter(tags=["events"])


@router.post("/events")
async def receive(request: Request, db: Db) -> JSONResponse:
    body = await request.body()
    try:
        result = receive_event(
            db,
            InboxEvent,
            body=body,
            producer=request.headers.get(PRODUCER, ""),
            signature=request.headers.get(SIGNATURE, ""),
            secret=get_settings().event_secret,
            expected_factory=None,
            handlers=HANDLERS,
        )
    except Refused as e:
        if e.status == 401:
            raise Unauthenticated(e.code, e.message) from e
        raise DomainError(e.code, e.message) from e
    return JSONResponse(result, status_code=200 if result["duplicate"] else 202)
