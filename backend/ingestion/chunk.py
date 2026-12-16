"""Page-aware chunking.

Rules:
  * A chunk never spans pages, so every chunk has one exact page to cite.
  * Each table is its own chunk (never split), prefixed with its heading/unit line so numbers keep their unit.
  * Side-by-side statements are chunked per statement column, so a title never pairs with the wrong year.
  * Prose is packed paragraph by paragraph up to ~600 tokens with ~80 tokens of overlap.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from backend.ingestion.parse import ParsedDocument

TARGET_TOKENS = 600
OVERLAP_TOKENS = 80
MAX_TABLE_TOKENS = 1500


def approx_tokens(text: str) -> int:
    """~4 characters per token for English financial prose. Good enough for sizing chunks."""
    return max(1, len(text) // 4)


@dataclass
class Chunk:
    chunk_index: int
    page_no: int
    section: str | None
    is_table: bool
    content: str

    @property
    def content_hash(self) -> str:
        return hashlib.sha256(f"{self.page_no}|{self.content}".encode()).hexdigest()[:32]

    @property
    def token_count(self) -> int:
        return approx_tokens(self.content)


_HEADING_RE = re.compile(r"^[A-Z][A-Za-z0-9&,'()\-/ ]{3,90}$")


def _section_from(text: str) -> str | None:
    """The first heading-like line on a page (short, title-ish, no trailing full stop)."""
    for line in text.splitlines()[:4]:
        line = line.strip()
        if _HEADING_RE.match(line) and not line.endswith(".") and len(line.split()) <= 14:
            return line
    return None


def _split_paragraphs(text: str) -> list[str]:
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    out: list[str] = []
    for p in paras:
        if approx_tokens(p) <= TARGET_TOKENS:
            out.append(p)
            continue
        # very long paragraph: split on sentences
        sentences = re.split(r"(?<=[.!?])\s+", p)
        buf = ""
        for s in sentences:
            if buf and approx_tokens(buf + " " + s) > TARGET_TOKENS:
                out.append(buf)
                buf = s
            else:
                buf = f"{buf} {s}".strip()
        if buf:
            out.append(buf)
    return out


def _pack(paragraphs: list[str]) -> list[str]:
    chunks: list[str] = []
    current: list[str] = []
    for para in paragraphs:
        if current and approx_tokens("\n\n".join([*current, para])) > TARGET_TOKENS:
            chunks.append("\n\n".join(current))
            tail = current[-1]
            overlap = tail[-OVERLAP_TOKENS * 4 :] if approx_tokens(tail) > OVERLAP_TOKENS else tail
            current = [overlap, para] if overlap != para else [para]
        else:
            current.append(para)
    if current:
        chunks.append("\n\n".join(current))
    return chunks


STATEMENT_HEADER_LINES = 6  # title, scope/date, unit, column headings: repeated in every part


def _statement_parts(column: str) -> list[str]:
    """A financial statement as one chunk, or split by lines with its header lines repeated in each part."""
    lines = [ln for ln in column.splitlines() if ln.strip()]
    text = "\n".join(lines)
    if len(text.strip()) < 20:
        return []
    if approx_tokens(text) <= MAX_TABLE_TOKENS:
        return [text]
    header, body = lines[:STATEMENT_HEADER_LINES], lines[STATEMENT_HEADER_LINES:]
    step = max(10, len(body) * MAX_TABLE_TOKENS // approx_tokens(text))
    return ["\n".join([*header, *body[i : i + step]]) for i in range(0, len(body), step)]


def chunk_document(doc: ParsedDocument) -> list[Chunk]:
    chunks: list[Chunk] = []
    section: str | None = None
    for page in doc.pages:
        section = _section_from(page.text) or section
        if page.columns:
            # Two statements side by side: table detection splits such a page arbitrarily (e.g. the current
            # year's column becomes a "table" and the prior year's stays in the prose), and a chunk then pairs a
            # statement's title with the wrong year's figures. Chunk each statement's own column instead.
            for column in page.columns:
                for text in _statement_parts(column):
                    chunks.append(Chunk(len(chunks), page.page_no, section, True, text))
            continue
        titles = "\n".join(t.title for t in page.tables)
        for text in _pack(_split_paragraphs(page.prose)):
            if len(text.strip()) < 20:
                continue
            # Heading-only prose ("Balance Sheet (Rs. in crore)") is already the title of the table chunk.
            if titles and all(line.strip() in titles for line in text.splitlines() if line.strip()):
                continue
            chunks.append(Chunk(len(chunks), page.page_no, section, False, text))
        for table in page.tables:
            body = table.to_markdown()
            title = table.title.strip()
            content = f"{title}\n\n{body}" if title else body
            if approx_tokens(content) > MAX_TABLE_TOKENS:
                # Split very long tables by rows, repeating the header so each part is self-describing.
                header, rows = table.rows[0], table.rows[1:]
                step = max(5, len(rows) * MAX_TABLE_TOKENS // approx_tokens(content))
                for i in range(0, len(rows), step):
                    part = type(table)(page_no=table.page_no, rows=[header, *rows[i : i + step]], title=title)
                    chunks.append(
                        Chunk(
                            len(chunks),
                            page.page_no,
                            section,
                            True,
                            f"{title}\n\n{part.to_markdown()}".strip(),
                        )
                    )
            else:
                chunks.append(Chunk(len(chunks), page.page_no, section, True, content))
    return chunks
