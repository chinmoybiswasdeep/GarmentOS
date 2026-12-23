"""Turn an uploaded file into plain lines and tables, each with a location a person can find again.

Uploads are untrusted. The type comes from the file's own bytes, never its name, and sizes are capped
before anything is expanded.
"""

from __future__ import annotations

import csv
import io
import zipfile
from dataclasses import dataclass, field
from functools import lru_cache

import pdfplumber
from openpyxl import load_workbook
from PIL import Image

from ..errors import DomainError

MAX_ROWS = 5_000
MAX_UNZIPPED = 60 * 1024 * 1024
MAX_PIXELS = 40_000_000


@dataclass
class Line:
    text: str
    page: int | None
    where: str


@dataclass
class TableRow:
    cells: list[str]
    page: int | None
    where: str


@dataclass
class Content:
    media_type: str
    method: str  # pdf-text, spreadsheet, csv, text or ocr
    lines: list[Line] = field(default_factory=list)
    rows: list[TableRow] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(line.text for line in self.lines)


class Unreadable(DomainError):
    def __init__(self, message: str) -> None:
        super().__init__("unreadable_file", message)


def sniff(data: bytes, filename: str) -> str:
    if data.startswith(b"%PDF-"):
        return "application/pdf"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                if (
                    "xl/workbook.xml" in z.namelist()
                    and sum(i.file_size for i in z.infolist()) <= MAX_UNZIPPED
                ):
                    return "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        except zipfile.BadZipFile:
            pass
        raise Unreadable("Only XLSX workbooks of a normal size are accepted, not other archives")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise Unreadable("Use a PDF, CSV, XLSX, PNG, JPEG or UTF-8 text file") from None
    if "\x00" in text:
        raise Unreadable("Use a PDF, CSV, XLSX, PNG, JPEG or UTF-8 text file")
    return "text/csv" if filename.lower().endswith(".csv") else "text/plain"


def read(data: bytes, media_type: str, max_pages: int) -> Content:
    try:
        if media_type == "application/pdf":
            return _pdf(data, max_pages)
        if media_type.startswith("image/"):
            return _image(data, media_type)
        if media_type == "text/csv":
            rows = [
                row
                for _, row in zip(
                    range(MAX_ROWS), csv.reader(io.StringIO(data.decode("utf-8-sig"))), strict=False
                )
            ]
            return _grid(rows, media_type, "csv")
        if media_type == "text/plain":
            return _text(data.decode("utf-8-sig"), media_type)
        book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        sheet = book.worksheets[0]
        rows = [
            ["" if v is None else str(v) for v in row]
            for row in sheet.iter_rows(max_row=MAX_ROWS, values_only=True)
        ]
        return _grid(rows, media_type, "spreadsheet")
    except DomainError:
        raise
    except Exception as exc:
        # Parsers raise many library-specific errors on damaged files, and all of them mean the same thing here.
        raise Unreadable(f"The file could not be read ({type(exc).__name__})") from exc


def _grid(rows: list[list[str]], media_type: str, method: str) -> Content:
    content = Content(media_type, method)
    for n, raw in enumerate(rows, start=1):
        cells = [c.strip() for c in raw]
        while cells and not cells[-1]:
            cells.pop()
        if not cells:
            continue
        content.lines.append(
            Line(": ".join(cells) if len(cells) == 2 else "  ".join(cells), None, f"row {n}")
        )
        if len(cells) > 2:
            content.rows.append(TableRow(cells, None, f"row {n}"))
    return content


def _text(text: str, media_type: str) -> Content:
    content = Content(media_type, "text")
    for n, line in enumerate(text.splitlines()[:MAX_ROWS], start=1):
        if not line.strip():
            continue
        content.lines.append(Line(line.strip(), None, f"line {n}"))
        for separator in ("|", "\t"):
            if line.count(separator) >= 2:
                content.rows.append(TableRow([c.strip() for c in line.split(separator)], None, f"line {n}"))
                break
    return content


def _pdf(data: bytes, max_pages: int) -> Content:
    content = Content("application/pdf", "pdf-text")
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        if len(pdf.pages) > max_pages:
            raise Unreadable(f"The PDF has {len(pdf.pages)} pages; the limit is {max_pages}")
        for number, page in enumerate(pdf.pages, start=1):
            text = page.extract_text() or ""
            if not text.strip() and page.images:
                scanned = _ocr(page.to_image(resolution=200).original.convert("RGB"), number)
                content.method = "ocr"
                content.lines += scanned.lines
                content.rows += scanned.rows
                continue
            content.lines += [
                Line(t.strip(), number, f"line {n}") for n, t in enumerate(text.splitlines(), 1) if t.strip()
            ]
            for t, table in enumerate(page.extract_tables(), start=1):
                content.rows += [
                    TableRow(
                        [(c or "").replace("\n", " ").strip() for c in row], number, f"table {t}, row {n}"
                    )
                    for n, row in enumerate(table, start=1)
                ]
    return content


def _image(data: bytes, media_type: str) -> Content:
    with Image.open(io.BytesIO(data)) as image:
        if image.width * image.height > MAX_PIXELS:
            raise Unreadable("The image is too large; use at most 40 megapixels")
        content = _ocr(image.convert("RGB"), 1)
    content.media_type = media_type
    return content


@lru_cache(maxsize=1)
def _engine():
    try:
        from rapidocr_onnxruntime import RapidOCR
    except ImportError:
        raise Unreadable("This is a scanned document and OCR is not installed on the server") from None
    return RapidOCR()


def _ocr(image: Image.Image, page: int) -> Content:
    """Rebuild rows from word boxes: boxes whose centres are at the same height belong to one row."""
    import numpy as np

    found, _ = _engine()(np.asarray(image))
    boxes = []
    for corners, text, _score in found or []:
        ys, xs = [p[1] for p in corners], [p[0] for p in corners]
        boxes.append((sum(ys) / 4, min(xs), max(ys) - min(ys), text.strip()))
    rows: list[list[tuple]] = []
    for box in sorted(boxes):
        if rows and abs(rows[-1][0][0] - box[0]) < 0.6 * min(rows[-1][0][2], box[2]):
            rows[-1].append(box)
        else:
            rows.append([box])
    content = Content("image/png", "ocr")
    for n, row in enumerate(rows, start=1):
        cells = [b[3] for b in sorted(row, key=lambda b: b[1])]
        content.lines.append(Line(" ".join(cells), page, f"row {n}"))
        if len(cells) > 2:
            content.rows.append(TableRow(cells, page, f"row {n}"))
    return content
