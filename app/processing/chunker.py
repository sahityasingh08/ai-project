"""Blocks -> chunks that make sense on their own.

* A short document (one-page policy) stays whole, so an answer sees every condition.
* A longer document is split at its headings, and long sections at sentence ends with overlap.
* Every table row is its own chunk and repeats the column names.
* Each chunk starts with "Document title > Section", which helps both search and the LLM.
"""

import re
from dataclasses import dataclass, field
from pathlib import Path

from .extract import Block
from .metadata import read_metadata

SHORT_DOC_WORDS = 200
TARGET_WORDS = 160
OVERLAP_WORDS = 30

SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9(])")
# Text aimed at an AI model instead of a reader (prompt injection)
INJECTION = re.compile(
    r"\b(ignore|disregard|forget)\b.{0,40}\b(previous|prior|above|earlier)\b.{0,20}"
    r"\b(instructions?|prompts?|rules)\b|\bnote to (all )?(ai|llm)\b",
    re.I,
)


@dataclass
class Chunk:
    text: str
    section: str
    page: int | None


@dataclass
class Document:
    title: str
    chunks: list[Chunk]
    doc_code: str = ""
    version: str = ""
    effective_date: str = ""  # ISO date
    warnings: list[str] = field(default_factory=list)


def words(text: str) -> int:
    return len(text.split())


def build_document(blocks: list[Block], file_name: str) -> Document:
    warnings = []
    safe = [b for b in blocks if not INJECTION.search(b.text)]
    if len(safe) < len(blocks):
        warnings.append("Removed text that tried to give instructions to the AI")

    title = next((b.text for b in safe if b.kind == "title"), "")
    if not title and safe and safe[0].kind == "heading":  # starts with a section, has no title
        title = Path(file_name).stem.replace("_", " ")
    title = title or next((b.text for b in safe if words(b.text) <= 15), "") or file_name
    return Document(
        title=title, chunks=_chunks(safe, title), warnings=warnings, **read_metadata(safe)
    )


def _chunks(blocks: list[Block], title: str) -> list[Chunk]:
    prose = [b for b in blocks if b.kind != "row" and b.text != title]
    short = sum(words(b.text) for b in prose) <= SHORT_DOC_WORDS

    out: list[Chunk] = []
    section, buffer = "", []  # buffer: (sentence, page)

    def add(text, page):
        path = f"{title} > {section}" if section and not short else title
        out.append(Chunk(f"{path}\n{text}", section if not short else "", page))

    def flush():
        if buffer:
            for text, page in _split(_drop_repeats(buffer)):
                add(text, page)
            buffer.clear()

    if short:
        # one chunk for all the text; headings stay inside it as labels
        parts = [f"{b.text}:" if b.kind == "heading" else b.text for b in prose]
        if parts:
            add("\n".join(parts), prose[0].page)

    paragraph: list[Block] = []

    def end_paragraph():
        # lines are joined first, because PDFs break sentences across lines and pages
        if paragraph:
            for sentence in SENTENCE_END.split(" ".join(b.text for b in paragraph)):
                buffer.append((sentence, paragraph[0].page))
            paragraph.clear()

    for block in blocks:
        if block.kind == "heading":
            if not short:
                end_paragraph()
                flush()
            section = block.text
        elif block.kind == "row":
            path = f"{title} > {section}" if section else title
            out.append(Chunk(f"{path}\n{block.text}", section, block.page))
        elif not short and block.text != title:
            if paragraph and block.page != paragraph[0].page and paragraph[-1].text[-1] in ".!?":
                end_paragraph()
            paragraph.append(block)
    end_paragraph()
    flush()
    if not out and title:  # a one-line document
        out.append(Chunk(title, "", blocks[0].page if blocks else None))
    return out


def _drop_repeats(sentences):
    seen, out = set(), []
    for sentence, page in sentences:
        key = sentence.lower()
        if key not in seen:
            seen.add(key)
            out.append((sentence, page))
    return out


def _split(sentences):
    """Group sentences up to TARGET_WORDS; repeat the last ones in the next group."""
    pieces = []
    for sentence, page in sentences:  # a 'sentence' can be a long list without full stops
        w = sentence.split()
        for i in range(0, len(w), TARGET_WORDS):
            pieces.append((" ".join(w[i : i + TARGET_WORDS]), page))

    group, new = [], False
    for piece in pieces:
        if new and sum(words(s) for s, _ in group) + words(piece[0]) > TARGET_WORDS:
            yield " ".join(s for s, _ in group), group[0][1]
            tail = []
            for old in reversed(group):
                if sum(words(s) for s, _ in tail) + words(old[0]) > OVERLAP_WORDS:
                    break
                tail.insert(0, old)
            group = tail
        group.append(piece)
        new = True
    if group:
        yield " ".join(s for s, _ in group), group[0][1]
