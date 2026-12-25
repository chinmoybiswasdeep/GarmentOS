"""What the Control Tower reads from VisionQC: key figures with their definitions, and the inspections of an
order or batch for its timeline. Reading only."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import func, select

from .context import Context
from .identity import Perm
from .models import Device, Inspection, Review, Station, now
from .services import health

VERDICTS = ("ACCEPT", "REJECT", "REPAIR_RECOMMENDED")  # REINSPECT and RECAPTURE say nothing about the item


def kpis(ctx: Context) -> dict[str, Any]:
    ctx.require(Perm.READ)
    at = now()
    since = at - timedelta(days=30)
    verdicts = dict(
        ctx.db.execute(
            select(Review.disposition, func.count())
            .join(Inspection, Inspection.id == Review.inspection_id)
            .where(Inspection.factory_id == ctx.factory_id, Review.reviewed_at > since)
            .where(Review.disposition.in_(VERDICTS))
            .group_by(Review.disposition)
        ).all()
    )
    judged = sum(verdicts.values())
    waiting = ctx.db.scalar(
        select(func.count()).where(
            Inspection.factory_id == ctx.factory_id,
            Inspection.disposition.is_(None),
            Inspection.status == "SCORED",
        )
    )
    devices = ctx.db.scalars(
        select(Device).join(Station).where(Station.factory_id == ctx.factory_id, Device.kind != "UPLOAD")
    ).all()
    states = [health(d, at) for d in devices]
    down = sum(s in ("OFFLINE", "NEVER_SEEN") for s in states)
    return {
        "application": "visionqc",
        "as_of": at,
        "mode": "Synthetic fabric images; stations report from replay clients",
        "metrics": [
            {
                "key": "qc_rejection_rate",
                "label": "Fabric rejected in inspection",
                "value": round(100 * verdicts.get("REJECT", 0) / judged, 1) if judged else None,
                "unit": "percent",
                "definition": "Share of inspected items a person rejected, of those a person judged.",
                "calculation": "REJECT reviews / (ACCEPT + REJECT + REPAIR_RECOMMENDED reviews) x 100",
                "source": "VisionQC review",
                "time_range": "Last 30 days, server clock",
                "drilldown": "/quality",
                "detail": f"{judged} judged" if judged else "No review in 30 days",
            },
            {
                "key": "qc_waiting",
                "label": "Inspections waiting for a person",
                "value": waiting,
                "unit": "count",
                "definition": "Scored inspections without a human decision.",
                "calculation": "count of scored inspections with no disposition",
                "source": "VisionQC inspection",
                "time_range": "Now",
                "drilldown": "/quality",
                "detail": None,
            },
            {
                "key": "qc_stations_down",
                "label": "Inspection stations not reporting",
                "value": down,
                "unit": "count",
                "definition": "Cameras and replay clients offline or never seen.",
                "calculation": "count of non-upload devices whose last heartbeat is older than the online window",
                "source": "VisionQC device",
                "time_range": "Now",
                "drilldown": "/quality",
                "detail": f"of {len(devices)}",
            },
        ],
    }


def timeline(ctx: Context, order: str | None, batches: list[str]) -> dict[str, Any]:
    """Inspections and reviews of the given order and batches, oldest first."""
    ctx.require(Perm.READ)
    codes = [b.strip().upper() for b in batches if b.strip()][:200]
    wanted = []
    if order:
        wanted.append(Inspection.order_ref == order)
    if codes:
        wanted.append(func.upper(Inspection.batch_ref).in_(codes))
    events: list[dict[str, Any]] = []
    if wanted:
        rows = ctx.db.execute(
            select(Inspection, Station.code, Review)
            .join(Station, Station.id == Inspection.station_id)
            .outerjoin(Review, Review.inspection_id == Inspection.id)
            .where(Inspection.factory_id == ctx.factory_id)
            .where(wanted[0] if len(wanted) == 1 else wanted[0] | wanted[1])
            .order_by(Inspection.id)
            .limit(500)
        ).all()
        for i, station, review in rows:
            again = f", again for {i.reinspection_of}" if i.reinspection_of else ""
            events.append(
                {
                    "at": i.created_at,
                    "kind": "inspection",
                    "entity": i.batch_ref or i.order_ref,
                    "text": f"Inspection {i.id} at {station}{again}: model says {(i.decision or i.status).lower()}",
                    "link": f"/quality/{i.id}",
                }
            )
            if review:
                events.append(
                    {
                        "at": review.reviewed_at,
                        "kind": "review",
                        "entity": i.batch_ref or i.order_ref,
                        "text": f"{review.reviewer_name} decided {review.disposition.lower()} on inspection {i.id}: "
                        f"{review.comment}",
                        "link": f"/quality/{i.id}",
                    }
                )
    return {"application": "visionqc", "as_of": now(), "events": events}
