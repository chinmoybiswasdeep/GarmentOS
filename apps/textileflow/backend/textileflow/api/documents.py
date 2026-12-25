from fastapi import APIRouter, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..config import get_settings
from ..errors import DomainError, NotFound
from ..models import DocStatus, Document, SalesOrder, User
from ..security import Perm, allowed
from ..services import approvals, documents
from .deps import Ctx, Paged

router = APIRouter(prefix="/documents", tags=["documents"])


class FieldIn(BaseModel):
    version: int
    path: str
    value: str | None = Field(default=None, max_length=500)
    confirm: bool = False


class VersionIn(BaseModel):
    version: int


class RejectIn(VersionIn):
    reason: str = Field(min_length=3, max_length=1000)


def view(ctx: Ctx, doc: Document) -> dict:
    order = ctx.db.execute(
        select(SalesOrder.id, SalesOrder.order_no).where(SalesOrder.source_document_id == doc.id)
    ).first()
    pending = approvals.open_request(ctx, "document", doc.id)
    users = {u.id: u.full_name for u in ctx.db.scalars(select(User).where(User.factory_id == ctx.factory_id))}
    return {
        "id": doc.id,
        "filename": doc.filename,
        "media_type": doc.media_type,
        "doc_type": doc.doc_type,
        "status": doc.status,
        "version": doc.version,
        "method": doc.extraction_method,
        "error": doc.error,
        "sha256": doc.sha256,
        "text": doc.text_content,
        "uploaded_at": doc.uploaded_at,
        "uploaded_by": users.get(doc.uploaded_by),
        "approval_id": pending.id if pending else None,
        "order": {"id": order.id, "order_no": order.order_no} if order else None,
        "editable": doc.status == DocStatus.NEEDS_REVIEW and allowed(ctx.user.role, Perm.DOCUMENT_WRITE),
        "open_fields": len(documents.blockers(doc)),
        "fields": [
            {
                "path": f.path,
                "value": f.value,
                "extracted_value": f.extracted_value,
                "page": f.page,
                "source": f.source,
                "status": f.status,
                "message": f.message,
                "confirmed": f.confirmed,
                "corrections": [
                    {"from": c.old_value, "to": c.new_value, "who": users.get(c.user_id), "at": c.at}
                    for c in f.corrections
                ],
            }
            for f in doc.fields
        ],
        "materials": [
            {
                "code": r.material.code,
                "name": r.material.name,
                "uom": r.material.uom,
                "required": r.required,
                "available": r.available,
                "shortage": r.shortage,
            }
            for r in documents.implications(ctx, doc)
        ],
    }


@router.get("")
def list_documents(ctx: Ctx, page: Paged, status: DocStatus | None = None, doc_type: str = "") -> dict:
    query = (
        select(Document, User.full_name)
        .join(User, User.id == Document.uploaded_by)
        .where(Document.factory_id == ctx.factory_id)
        .order_by(Document.id.desc())
    )
    if status:
        query = query.where(Document.status == status)
    if doc_type:
        query = query.where(Document.doc_type == doc_type)
    return page.run(
        ctx.db,
        query,
        lambda d, who: {
            "id": d.id,
            "filename": d.filename,
            "doc_type": d.doc_type,
            "status": d.status,
            "method": d.extraction_method,
            "uploaded_at": d.uploaded_at,
            "uploaded_by": who,
        },
    )


@router.post("", status_code=201)
def upload(ctx: Ctx, file: UploadFile) -> dict:
    ctx.require(Perm.DOCUMENT_WRITE)
    limit = get_settings().max_upload_mb * 1024 * 1024
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise DomainError("file_too_large", f"The file is larger than {get_settings().max_upload_mb} MB")
    return view(ctx, documents.upload(ctx, file.filename or "upload", data))


@router.get("/{document_id}")
def get_document(ctx: Ctx, document_id: int) -> dict:
    return view(ctx, ctx.load(Document, document_id))


@router.get("/{document_id}/file")
def get_file(ctx: Ctx, document_id: int) -> FileResponse:
    doc = ctx.load(Document, document_id)
    path = documents.stored_path(doc)
    if not path.is_file():
        raise NotFound("The stored file")
    # Only these types are shown in the browser. Text is served as plain text, so markup in it cannot run.
    inline = doc.media_type in {"application/pdf", "image/png", "image/jpeg", "text/plain", "text/csv"}
    media_type = "text/plain; charset=utf-8" if doc.media_type.startswith("text/") else doc.media_type
    return FileResponse(
        path,
        media_type=media_type,
        filename=doc.filename,
        content_disposition_type="inline" if inline else "attachment",
        # The document page shows PDFs in a frame of its own origin; no other site may frame them.
        headers={
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
            "X-Frame-Options": "SAMEORIGIN",
            "Content-Security-Policy": "frame-ancestors 'self'",
        },
    )


@router.post("/{document_id}/fields")
def review_field(ctx: Ctx, document_id: int, body: FieldIn) -> dict:
    return view(
        ctx, documents.review_field(ctx, document_id, body.version, body.path, body.value, body.confirm)
    )


@router.post("/{document_id}/submit")
def submit(ctx: Ctx, document_id: int, body: VersionIn) -> dict:
    return view(ctx, documents.submit(ctx, document_id, body.version))


@router.post("/{document_id}/reject")
def reject(ctx: Ctx, document_id: int, body: RejectIn) -> dict:
    return view(ctx, documents.reject(ctx, document_id, body.version, body.reason))
