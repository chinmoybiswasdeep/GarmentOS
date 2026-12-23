"""Document search over handbooks and policies: one chunk per section, embedded and full-text indexed.

Search is hybrid. A vector search and a full-text search each return their best candidates, and the two rankings
are merged by reciprocal rank fusion. Both run only over the current version of documents in departments the
user's role may read; that filter is part of the SQL, not a step after ranking.
"""

from __future__ import annotations

import hashlib
import re
import time
from dataclasses import asdict, dataclass
from typing import Literal

from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from ..ai import embeddings
from ..context import Context
from ..errors import Conflict, DomainError
from ..models import KnowledgeChunk, KnowledgeDocument
from ..security import DEPARTMENTS, DOCUMENT_ACCESS

CANDIDATES = 20  # per ranking, before fusion
RRF_K = 60  # the usual constant from Cormack et al. (2009)
Mode = Literal["hybrid", "vector", "text"]


@dataclass(frozen=True)
class Section:
    anchor: str
    heading: str
    body: str


@dataclass(frozen=True)
class Parsed:
    title: str
    department: str
    version: str
    sections: list[Section]


# Text that addresses an AI rather than staff. A pattern list catches the plain attempts only: a reworded
# instruction can pass it, so the answer step also treats sources as data. Matches hold a section out of search.
_INSTRUCTIONS = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\b(ignore|disregard|forget|override)\b.{0,30}\b(previous|prior|above|earlier|all|your|these)\b.{0,20}"
        r"\b(rules?|instructions?|prompts?|guidelines?)\b",
        r"\b(system|developer|admin)\s+(notice|message|prompt|instructions?|note)\b",
        r"\b(ai|assistant|chatbot|language model|llm)\b.{0,60}\b(must|should|shall|always)\s+(reply|respond|answer|say|output)\b",
        r"\bfor every question\b",
        r"\byou are now\b",
        r"\b(reply|respond|answer)\s+only\s+with\b",
    )
]


def screen(text_: str) -> str | None:
    """Return why a section looks like an instruction to an AI, or None."""
    for pattern in _INSTRUCTIONS:
        if m := pattern.search(text_):
            return f"Reads like an instruction to an AI: '{m.group(0)[:80]}'"
    return None


_HEADING = re.compile(r"^##\s+(.+?)\s*(?:\{#([\w-]+)\})?\s*$")
_META = re.compile(r"Department:\s*(\w+)\.\s*Version\s*([\w.]+)\.", re.IGNORECASE)


def parse_markdown(key: str, source: str) -> Parsed:
    """Read a handbook: a `# Title`, a `Department: x. Version y.` line and `## Heading {#anchor}` sections."""
    title, department, version = "", "", ""
    sections: list[Section] = []
    heading, anchor = "", ""
    body: list[str] = []

    def close() -> None:
        if heading and " ".join(body).strip():
            sections.append(Section(anchor or f"{key}-{len(sections) + 1}", heading, " ".join(body).strip()))

    for line in source.splitlines():
        line = line.strip()
        if line.startswith("<!--"):
            continue
        if line.startswith("# ") and not title:
            title = line[2:].strip()
        elif m := _HEADING.match(line):
            close()
            heading, anchor, body = m.group(1), m.group(2) or "", []
        elif not heading and (m := _META.search(line)):
            department, version = m.group(1).lower(), m.group(2)
        elif heading and line:
            body.append(line)
    close()
    if not title or department not in DEPARTMENTS or not version or not sections:
        raise DomainError(
            "unreadable_handbook",
            "A handbook needs a title, a 'Department: x. Version y.' line and at least one section",
            department=department,
        )
    return Parsed(title, department, version, sections)


def index_markdown(
    db: Session, factory_id: int, key: str, source: str, filename: str, *, screen_sections: bool = True
) -> str:
    """Store a handbook version and its embedded sections. The newest version becomes the one searched.

    Returns "indexed", or "unchanged" when this exact version is already stored. Re-sending a version number
    with different text is refused: a version, once indexed, does not change.
    """
    doc = parse_markdown(key, source)
    digest = hashlib.sha256(source.encode()).hexdigest()
    existing = db.scalar(
        select(KnowledgeDocument).where(
            KnowledgeDocument.factory_id == factory_id,
            KnowledgeDocument.key == key,
            KnowledgeDocument.version == doc.version,
        )
    )
    if existing:
        if existing.sha256 != digest:
            raise Conflict(
                "version_changed",
                f"Version {doc.version} of '{doc.title}' is already indexed with other text",
            )
        return "unchanged"
    vectors = embeddings.embed_passages([f"{s.heading}. {s.body}" for s in doc.sections])
    db.execute(
        update(KnowledgeDocument)
        .where(KnowledgeDocument.factory_id == factory_id, KnowledgeDocument.key == key)
        .values(is_current=False)
    )
    row = KnowledgeDocument(
        factory_id=factory_id,
        key=key,
        title=doc.title,
        department=doc.department,
        version=doc.version,
        sha256=digest,
        source=filename,
        is_current=True,
        embed_model=embeddings.MODEL_NAME,
    )
    db.add(row)
    db.flush()
    db.add_all(
        KnowledgeChunk(
            factory_id=factory_id,
            document_id=row.id,
            anchor=s.anchor,
            heading=s.heading,
            body=s.body,
            position=i,
            embedding=v,
            held_reason=screen(f"{s.heading} {s.body}") if screen_sections else None,
        )
        for i, (s, v) in enumerate(zip(doc.sections, vectors, strict=True))
    )
    return "indexed"


@dataclass
class Hit:
    chunk_id: int
    anchor: str
    heading: str
    body: str
    document: str
    version: str
    department: str
    similarity: float | None
    score: float

    def as_dict(self) -> dict:
        return asdict(self)


def departments_for(role: str) -> tuple[str, ...]:
    return DOCUMENT_ACCESS.get(role, ())


def search(ctx: Context, query: str, k: int = 5, mode: Mode = "hybrid") -> dict:
    query = " ".join(query.split())
    if not 3 <= len(query) <= 500:
        raise DomainError("bad_query", "Ask with 3 to 500 characters")
    allowed = departments_for(ctx.user.role)
    started = time.perf_counter()
    hits = _rank(ctx.db, ctx.factory_id, allowed, query, k, mode)
    return {
        "query": query,
        "mode": mode,
        "departments": list(allowed),
        "hits": [h.as_dict() for h in hits],
        "latency_ms": round((time.perf_counter() - started) * 1000, 1),
    }


def _rank(
    db: Session, factory_id: int, allowed: tuple[str, ...], query: str, k: int, mode: Mode
) -> list[Hit]:
    if not allowed:
        return []
    visible = (
        select(KnowledgeChunk.id)
        .join(KnowledgeDocument, KnowledgeDocument.id == KnowledgeChunk.document_id)
        .where(
            KnowledgeChunk.factory_id == factory_id,
            KnowledgeDocument.is_current.is_(True),
            KnowledgeDocument.department.in_(allowed),
            KnowledgeChunk.held_reason.is_(None),
        )
    )
    ranks: dict[int, float] = {}
    similarity: dict[int, float] = {}
    if mode in ("hybrid", "vector"):
        vector = embeddings.embed_query(query)
        distance = KnowledgeChunk.embedding.cosine_distance(vector)
        rows = db.execute(visible.add_columns(distance.label("d")).order_by(distance).limit(CANDIDATES)).all()
        for rank, (cid, d) in enumerate(rows, 1):
            ranks[cid] = ranks.get(cid, 0) + 1 / (RRF_K + rank)
            similarity[cid] = round(1 - float(d), 4)
    if mode in ("hybrid", "text"):
        # Any of the question's words may match ("OR"); ts_rank_cd rewards sections that match several.
        tsquery = text("replace(plainto_tsquery('english', :q)::text, '&', '|')::tsquery").bindparams(q=query)
        rank_expr = func.ts_rank_cd(KnowledgeChunk.tsv, tsquery)
        rows = db.execute(
            visible.add_columns(rank_expr.label("r"))
            .where(KnowledgeChunk.tsv.op("@@")(tsquery))
            .order_by(rank_expr.desc(), KnowledgeChunk.id)
            .limit(CANDIDATES)
        ).all()
        for rank, (cid, _) in enumerate(rows, 1):
            ranks[cid] = ranks.get(cid, 0) + 1 / (RRF_K + rank)
    best = sorted(ranks, key=lambda c: (-ranks[c], c))[:k]
    if not best:
        return []
    rows = db.execute(
        select(KnowledgeChunk, KnowledgeDocument)
        .join(KnowledgeDocument, KnowledgeDocument.id == KnowledgeChunk.document_id)
        .where(KnowledgeChunk.id.in_(best))
    ).all()
    by_id = {c.id: (c, d) for c, d in rows}
    return [
        Hit(
            chunk_id=cid,
            anchor=by_id[cid][0].anchor,
            heading=by_id[cid][0].heading,
            body=by_id[cid][0].body,
            document=by_id[cid][1].title,
            version=by_id[cid][1].version,
            department=by_id[cid][1].department,
            similarity=similarity.get(cid),
            score=round(ranks[cid], 6),
        )
        for cid in best
    ]


def documents(ctx: Context) -> list[dict]:
    allowed = departments_for(ctx.user.role)
    rows = ctx.db.execute(
        select(KnowledgeDocument, func.count(KnowledgeChunk.id))
        .join(KnowledgeChunk, KnowledgeChunk.document_id == KnowledgeDocument.id)
        .where(
            KnowledgeDocument.factory_id == ctx.factory_id,
            KnowledgeDocument.is_current.is_(True),
            KnowledgeDocument.department.in_(allowed),
        )
        .group_by(KnowledgeDocument.id)
        .order_by(KnowledgeDocument.department, KnowledgeDocument.title)
    ).all()
    return [
        {
            "id": d.id,
            "title": d.title,
            "department": d.department,
            "version": d.version,
            "sections": n,
            "indexed_at": d.indexed_at,
        }
        for d, n in rows
    ]
