"""PDF -> pages with text and tables.

Two parsers share one output type:
  * `PdfPlumberParser` - fast, pure Python; separates table regions from prose; default and what CI uses.
  * `DoclingParser`    - layout-model based (better on complex/scanned layouts); optional `docling` dependency group.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

log = logging.getLogger(__name__)


@dataclass
class ParsedTable:
    page_no: int
    rows: list[list[str]]
    title: str = ""  # heading text right above the table, incl. a unit line like "(Rs. in crore)"

    def to_markdown(self) -> str:
        if not self.rows:
            return ""
        width = max(len(r) for r in self.rows)
        norm = [
            [(c or "").replace("\n", " ").strip() for c in r] + [""] * (width - len(r)) for r in self.rows
        ]
        lines = ["| " + " | ".join(norm[0]) + " |", "|" + "---|" * width]
        lines += ["| " + " | ".join(r) + " |" for r in norm[1:]]
        return "\n".join(lines)


@dataclass
class ParsedPage:
    page_no: int  # 1-based, as printed by PDF viewers
    text: str  # full page text (prose + tables) - used by the verifier and viewer
    prose: str  # text outside tables - chunked as prose
    tables: list[ParsedTable] = field(default_factory=list)


@dataclass
class ParsedDocument:
    path: Path
    pages: list[ParsedPage]
    parser: str


class Parser(Protocol):
    name: str

    def parse(self, path: Path) -> ParsedDocument: ...


def _clean(text: str) -> str:
    text = text.replace(" ", " ").replace("\x00", "")
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


class PdfPlumberParser:
    name = "pdfplumber"

    def parse(self, path: Path) -> ParsedDocument:
        import pdfplumber

        pages: list[ParsedPage] = []
        with pdfplumber.open(path) as pdf:
            for index, page in enumerate(pdf.pages, start=1):
                full = _clean(page.extract_text() or "")
                found = page.find_tables()
                bboxes = [t.bbox for t in found]

                def outside(obj: dict[str, Any], boxes: list[Any] = bboxes) -> bool:
                    cx = (obj["x0"] + obj["x1"]) / 2
                    cy = (obj["top"] + obj["bottom"]) / 2
                    return not any(x0 <= cx <= x1 and top <= cy <= bottom for x0, top, x1, bottom in boxes)

                prose = _clean(page.filter(outside).extract_text() or "") if bboxes else full
                tables: list[ParsedTable] = []
                for table in found:
                    rows = [
                        [c or "" for c in row]
                        for row in table.extract()
                        if any((c or "").strip() for c in row)
                    ]
                    if len(rows) < 2:
                        continue
                    above = page.crop((0, max(0, table.bbox[1] - 70), page.width, table.bbox[1]))
                    title = _clean(above.extract_text() or "")
                    tables.append(ParsedTable(page_no=index, rows=rows, title=title))
                pages.append(ParsedPage(page_no=index, text=full, prose=prose, tables=tables))
        return ParsedDocument(path=path, pages=pages, parser=self.name)


class DoclingParser:
    """Docling (https://github.com/docling-project/docling). Install with `uv sync --group docling`."""

    name = "docling"

    def parse(self, path: Path) -> ParsedDocument:
        from docling.document_converter import DocumentConverter

        doc = DocumentConverter().convert(str(path)).document
        texts: dict[int, list[str]] = {}
        tables: dict[int, list[ParsedTable]] = {}
        last_heading: dict[int, str] = {}
        for item, _level in doc.iterate_items():
            prov = getattr(item, "prov", None)
            if not prov:
                continue
            page_no = int(prov[0].page_no)
            label = str(getattr(item, "label", ""))
            if label.endswith("table"):
                df = item.export_to_dataframe(doc)
                rows = [
                    [str(c) for c in df.columns],
                    *[[str(v) for v in r] for r in df.itertuples(index=False)],
                ]
                tables.setdefault(page_no, []).append(
                    ParsedTable(page_no=page_no, rows=rows, title=last_heading.get(page_no, ""))
                )
                texts.setdefault(page_no, []).append(item.export_to_markdown(doc))
            else:
                text = getattr(item, "text", "") or ""
                if text:
                    texts.setdefault(page_no, []).append(text)
                    if "header" in label or len(text) < 120:
                        last_heading[page_no] = (last_heading.get(page_no, "") + "\n" + text)[-300:]
        num_pages = doc.num_pages() if callable(getattr(doc, "num_pages", None)) else max(texts or {0: []})
        pages = []
        for page_no in range(1, int(num_pages) + 1):
            page_tables = tables.get(page_no, [])
            full = _clean("\n".join(texts.get(page_no, [])))
            table_md = {t.to_markdown() for t in page_tables}
            prose = _clean("\n".join(t for t in texts.get(page_no, []) if t not in table_md))
            pages.append(ParsedPage(page_no=page_no, text=full, prose=prose, tables=page_tables))
        return ParsedDocument(path=path, pages=pages, parser=self.name)


def get_parser(name: str = "auto") -> Parser:
    if name == "pdfplumber":
        return PdfPlumberParser()
    if name == "docling":
        return DoclingParser()
    if name == "auto":
        try:
            import docling  # noqa: F401

            return DoclingParser()
        except ImportError:
            log.info("docling not installed; using pdfplumber")
            return PdfPlumberParser()
    raise ValueError(f"unknown parser {name!r}")
