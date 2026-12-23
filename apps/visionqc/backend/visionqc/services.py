"""Inspections: submit an image, list and read results, and record a person's review.

The model recommends (ACCEPT, MANUAL_REVIEW or REJECT). Only ACCEPT becomes final on its own; anything
else waits for a person with quality.review. REJECT needs a reviewer other than whoever submitted the
image. An UNUSABLE image gets no score and waits for a recapture decision.
"""

from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path

from garmentos_contracts.events import QualityInspectionCompleted, QualityReviewCompleted
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from .config import get_settings
from .context import Context
from .errors import Conflict, DomainError, Forbidden, NotFound, Unavailable
from .identity import Perm
from .models import Device, Inspection, ModelVersion, Review, Station
from .vision.image import BadImage
from .vision.inspector import Inspector
from .vision.patchcore import ModelMissing

DISPOSITIONS = ("ACCEPT", "REJECT", "REPAIR_RECOMMENDED", "RECAPTURE")
SOURCES = ("UPLOAD", "REPLAY")
TYPES = {b"\x89PNG": "image/png", b"\xff\xd8\xff": "image/jpeg"}

_inspector: Inspector | None = None
_stamp: str | None = None
_lock = threading.Lock()


def inspector() -> Inspector:
    """The current fitted model, reloaded when `make fit-vision` points `current` at a new version."""
    global _inspector, _stamp
    folder = get_settings().model_dir
    current = folder / "current"
    version = current.read_text().strip() if current.exists() else None
    with _lock:
        if _inspector is None or version != _stamp:
            try:
                _inspector, _stamp = Inspector(folder), version
            except (ModelMissing, FileNotFoundError) as e:
                raise Unavailable("model_missing", f"No inspection model is available: {e}") from e
        return _inspector


def content_type(data: bytes) -> str:
    for magic, kind in TYPES.items():
        if data.startswith(magic):
            return kind
    raise DomainError("bad_image", "Send a PNG or JPEG image")


def _store(data: bytes, sha: str) -> str:
    rel = f"originals/{sha[:2]}/{sha}.{'png' if data.startswith(b'\x89PNG') else 'jpg'}"
    path = get_settings().image_dir / rel
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return rel


def _model_row(ctx: Context, insp: Inspector) -> ModelVersion:
    row = ctx.db.scalar(select(ModelVersion).where(ModelVersion.version == insp.version))
    if row is None:
        row = ModelVersion(version=insp.version, algorithm=insp.meta["algorithm"], meta=insp.meta)
        ctx.db.add(row)
        ctx.db.flush()
    return row


def submit(
    ctx: Context,
    data: bytes,
    *,
    station_code: str,
    source: str = "UPLOAD",
    filename: str | None = None,
    batch_ref: str | None = None,
    order_ref: str | None = None,
    idempotency_key: str | None = None,
) -> tuple[dict, bool]:
    """Inspect one image. Returns (inspection, created); a repeated idempotency key returns the first result."""
    ctx.require(Perm.INSPECT)
    if source not in SOURCES:
        raise DomainError("bad_source", "Source must be UPLOAD or REPLAY")
    if len(data) > get_settings().max_upload_mb * 1024 * 1024:
        raise DomainError("too_large", f"Images may be up to {get_settings().max_upload_mb} MB")
    if idempotency_key:
        seen = ctx.db.scalar(
            select(Inspection).where(
                Inspection.factory_id == ctx.factory_id, Inspection.idempotency_key == idempotency_key
            )
        )
        if seen:
            return detail(ctx, seen.id), False
    kind = content_type(data)
    station = ctx.db.scalar(
        select(Station).where(Station.factory_id == ctx.factory_id, Station.code == station_code)
    )
    if station is None:
        raise NotFound(f"Station {station_code}")
    device = ctx.db.scalar(
        select(Device).where(Device.station_id == station.id, Device.kind == source).order_by(Device.id)
    )
    if device is None:
        raise DomainError("no_device", f"Station {station_code} has no {source.lower()} source")
    insp = inspector()
    try:
        result = insp.inspect(data)
    except BadImage as e:
        raise DomainError("bad_image", str(e)) from e
    sha = hashlib.sha256(data).hexdigest()
    row = Inspection(
        factory_id=ctx.factory_id,
        station_id=station.id,
        device_id=device.id,
        source=source,
        batch_ref=(batch_ref or "").strip() or None,
        order_ref=(order_ref or "").strip() or None,
        idempotency_key=idempotency_key,
        image_sha256=sha,
        image_path=_store(data, sha),
        filename=(filename or "")[:200] or None,
        width=result.width,
        height=result.height,
        status=result.status,
        problems=result.problems,
        score=result.score,
        decision=result.decision,
        model_version_id=_model_row(ctx, insp).id,
        policy=insp.policy.to_dict(),
        latency_ms=round(result.latency_ms, 1),
        disposition="ACCEPT" if result.decision == "ACCEPT" else None,
        created_by=ctx.user.id,
        created_by_name=ctx.user.name,
    )
    ctx.db.add(row)
    try:
        with ctx.db.begin_nested():
            ctx.db.flush()
    except IntegrityError as e:  # the same key sent twice at once: the other request won
        raise Conflict("duplicate", "This capture was already submitted") from e
    if result.heatmap_png:
        rel = f"heatmaps/{row.id}.png"
        path = get_settings().image_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(result.heatmap_png)
        row.heatmap_path = rel
    device.last_seen_at = row.created_at
    ctx.audit("inspection.created", "inspection", row.id, decision=row.decision, status=row.status, type=kind)
    ctx.emit(
        "quality.inspection.completed",
        QualityInspectionCompleted(
            inspection_id=row.id,
            station_code=station.code,
            source=source,  # type: ignore[arg-type]
            batch_ref=row.batch_ref,
            order_ref=row.order_ref,
            status=row.status,  # type: ignore[arg-type]
            score=row.score,
            decision=row.decision,  # type: ignore[arg-type]
            model_version=insp.version,
            image_sha256=sha,
        ),
        "inspection",
        row.id,
    )
    ctx.db.flush()
    return detail(ctx, row.id), True


def _load(ctx: Context, inspection_id: int, lock: bool = False) -> Inspection:
    q = select(Inspection).where(Inspection.id == inspection_id, Inspection.factory_id == ctx.factory_id)
    row = ctx.db.scalar(q.with_for_update() if lock else q)
    if row is None:
        raise NotFound(f"Inspection {inspection_id}")
    return row


def needs_review(row: Inspection) -> bool:
    return row.disposition is None


def summary_row(row: Inspection, station: str, version: str) -> dict:
    return {
        "id": row.id,
        "station": station,
        "source": row.source,
        "batch_ref": row.batch_ref,
        "order_ref": row.order_ref,
        "filename": row.filename,
        "status": row.status,
        "score": row.score,
        "decision": row.decision,
        "disposition": row.disposition,
        "needs_review": needs_review(row),
        "model_version": version,
        "latency_ms": row.latency_ms,
        "created_by": row.created_by_name,
        "created_at": row.created_at,
    }


def detail(ctx: Context, inspection_id: int) -> dict:
    ctx.require(Perm.READ)
    row = _load(ctx, inspection_id)
    station = ctx.db.get_one(Station, row.station_id)
    version = ctx.db.get_one(ModelVersion, row.model_version_id)
    review = ctx.db.scalar(select(Review).where(Review.inspection_id == row.id))
    out = summary_row(row, station.code, version.version) | {
        "station_name": station.name,
        "image_sha256": row.image_sha256,
        "width": row.width,
        "height": row.height,
        "problems": row.problems,
        "policy": row.policy,
        "has_heatmap": row.heatmap_path is not None,
        "review": None,
        "can_review": False,
        "blocked_reason": None,
    }
    if review:
        out["review"] = {
            "model_decision": review.model_decision,
            "disposition": review.disposition,
            "comment": review.comment,
            "reviewer": review.reviewer_name,
            "reviewed_at": review.reviewed_at,
        }
    elif needs_review(row):
        if not ctx.user.can(Perm.REVIEW):
            out["blocked_reason"] = "Waiting for a quality reviewer"
        else:
            if row.created_by == ctx.user.id and row.decision == "REJECT":
                out["blocked_reason"] = (
                    "You submitted this image and the model proposed rejecting it, so someone else must decide"
                )
            else:
                out["can_review"] = True
                if row.created_by == ctx.user.id:
                    out["blocked_reason"] = (
                        "You submitted this image, so someone else must confirm a rejection"
                    )
    return out


def file_path(ctx: Context, inspection_id: int, which: str) -> tuple[Path, str]:
    ctx.require(Perm.READ)
    row = _load(ctx, inspection_id)
    rel = row.image_path if which == "image" else row.heatmap_path
    if rel is None:
        raise NotFound("Heat map")
    path = get_settings().image_dir / rel
    if not path.exists():
        raise NotFound("Image file")
    return path, ("image/png" if rel.endswith(".png") else "image/jpeg")


def review(ctx: Context, inspection_id: int, disposition: str, comment: str) -> dict:
    ctx.require(Perm.REVIEW)
    if disposition not in DISPOSITIONS:
        raise DomainError("bad_disposition", f"Choose one of {', '.join(DISPOSITIONS)}")
    if len(comment.strip()) < 5:
        raise DomainError("reason_required", "Give the reason in a few words")
    row = _load(ctx, inspection_id, lock=True)
    if not needs_review(row):
        raise Conflict("already_decided", "This inspection already has a final disposition")
    # A rejection, and any decision on an image the model proposed to reject, needs a second person: the one
    # who submitted the image may neither confirm the rejection nor overturn it alone.
    if row.created_by == ctx.user.id and (disposition == "REJECT" or row.decision == "REJECT"):
        raise Forbidden(
            "own_submission",
            "Someone other than the person who submitted the image must confirm or overturn a proposed rejection",
        )
    if row.status == "UNUSABLE" and disposition != "RECAPTURE":
        raise DomainError("unusable", "An unusable image can only be sent back for a new capture")
    if row.status == "SCORED" and disposition == "RECAPTURE":
        raise DomainError("scored", "This image was usable; choose accept, reject or repair")
    ctx.db.add(
        Review(
            inspection_id=row.id,
            model_decision=row.decision,
            disposition=disposition,
            comment=comment.strip(),
            reviewer_id=ctx.user.id,
            reviewer_name=ctx.user.name,
        )
    )
    row.disposition = disposition
    ctx.audit(
        "inspection.reviewed", "inspection", row.id, model_decision=row.decision, disposition=disposition
    )
    if row.status == "SCORED":
        version = ctx.db.get_one(ModelVersion, row.model_version_id).version
        ctx.emit(
            "quality.review.completed",
            QualityReviewCompleted(
                inspection_id=row.id,
                batch_ref=row.batch_ref,
                order_ref=row.order_ref,
                model_decision=row.decision,  # type: ignore[arg-type]
                disposition=disposition,  # type: ignore[arg-type]
                reviewer_id=ctx.user.id,
                model_version=version,
            ),
            "inspection",
            row.id,
        )
    ctx.db.flush()
    return detail(ctx, row.id)


def summary(ctx: Context) -> dict:
    """Counts computed from stored inspections, with how often people agreed with the model."""
    ctx.require(Perm.READ)
    base = select(Inspection).where(Inspection.factory_id == ctx.factory_id)
    by = dict(
        ctx.db.execute(
            select(func.coalesce(Inspection.decision, Inspection.status), func.count())
            .where(Inspection.factory_id == ctx.factory_id)
            .group_by(func.coalesce(Inspection.decision, Inspection.status))
        ).all()
    )
    pending = ctx.db.scalar(
        select(func.count()).select_from(base.where(Inspection.disposition.is_(None)).subquery())
    )
    pairs = ctx.db.execute(
        select(Review.model_decision, Review.disposition)
        .join(Inspection, Inspection.id == Review.inspection_id)
        .where(Inspection.factory_id == ctx.factory_id, Inspection.status == "SCORED")
    ).all()
    proposed_reject = [d for m, d in pairs if m == "REJECT"]
    latency = ctx.db.execute(
        select(
            func.percentile_cont(0.5).within_group(Inspection.latency_ms),
            func.percentile_cont(0.95).within_group(Inspection.latency_ms),
        ).where(Inspection.factory_id == ctx.factory_id, Inspection.status == "SCORED")
    ).one()
    return {
        "inspections": sum(by.values()),
        "by_decision": by,
        "awaiting_review": pending,
        "reviewed": len(pairs),
        "rejections_confirmed": sum(d == "REJECT" for d in proposed_reject),
        "rejections_overturned": sum(d != "REJECT" for d in proposed_reject),
        "review_sent_rejected": sum(m == "MANUAL_REVIEW" and d == "REJECT" for m, d in pairs),
        "latency_ms_p50": round(latency[0], 1) if latency[0] is not None else None,
        "latency_ms_p95": round(latency[1], 1) if latency[1] is not None else None,
        "definitions": {
            "rejections_confirmed": "Model proposed REJECT and a reviewer rejected",
            "rejections_overturned": "Model proposed REJECT and a reviewer chose otherwise",
            "review_sent_rejected": "Model sent to review and a reviewer rejected",
            "latency": "Whole inspection on the server, scored images only",
        },
    }


def model_info(ctx: Context) -> dict:
    ctx.require(Perm.READ)
    insp = inspector()
    evaluation = Path(__file__).resolve().parents[4] / "evaluations/visionqc/vision.json"
    report = None
    if evaluation.exists():
        r = json.loads(evaluation.read_text())
        if r["model"]["version"] == insp.version:
            t = r["patchcore"]["splits"]["test"]
            report = {
                "run_at": r["run_at"],
                "auroc": t["auroc"],
                "average_precision": t["average_precision"],
                "pixel_auroc": t["pixel_auroc"],
                **{
                    k: t["at_thresholds"][k]
                    for k in ("recall", "false_accept_rate", "false_reject_rate", "good_sent_to_review")
                },
                "baseline_auroc": r["baseline"]["splits"]["test"]["auroc"],
                "unseen_auroc": r["patchcore"]["splits"]["unseen"]["auroc"],
                "latency": r["latency"],
            }
    m = insp.meta
    return {
        "version": insp.version,
        "algorithm": m["algorithm"],
        "backbone": m["backbone"],
        "settings": m["settings"],
        "fit": m["fit"],
        "policy": m["policy"],
        "quality": m["quality"],
        "dataset": m["dataset"],
        "fitted_at": m["fitted_at"],
        "evaluation": report,
    }
