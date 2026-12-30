"""File bytes -> a list of Blocks (headings, paragraphs, table rows), whatever the file type."""

import io
import json
import re
import shutil
import subprocess
import threading
from collections import Counter
from dataclasses import dataclass

import docx
import pymupdf
from docx.table import Table

PDF = "application/pdf"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
GOOGLE_DOC = "application/vnd.google-apps.document"
TEXT = "text/plain"
MARKDOWN = "text/markdown"
JSON = "application/json"
SUPPORTED = {PDF, DOCX, GOOGLE_DOC, TEXT, MARKDOWN, JSON}

pymupdf.TOOLS.mupdf_display_errors(False)
PDF_LOCK = threading.Lock()  # PyMuPDF is not thread-safe


class UnreadableFile(Exception):
    """The file itself is the problem, so trying again will not help."""


@dataclass
class Block:
    kind: str  # "title", "heading", "text" or "row"
    text: str
    page: int | None = None


def extract(data: bytes, mime: str) -> list[Block]:
    if not data.strip():
        raise UnreadableFile("File is empty")
    if mime == PDF:
        with PDF_LOCK:
            blocks = _pdf(data)
    elif mime == DOCX:
        blocks = _docx(data)
    elif mime in (GOOGLE_DOC, MARKDOWN):  # Google Docs are exported as Markdown
        blocks = _markdown(decode(data))
    elif mime == TEXT:
        blocks = _text(decode(data))
    elif mime == JSON:
        blocks = _json(decode(data))
    else:
        raise UnreadableFile(f"Unsupported file type: {mime}")
    blocks = [Block(b.kind, clean(b.text), b.page) for b in blocks]
    blocks = [b for b in blocks if b.text]
    if not blocks:
        raise UnreadableFile("No readable text found")
    return blocks


def clean(text: str) -> str:
    text = re.sub(r"[\u200b\u200c\u200d\ufeff\u00ad]", "", text)  # invisible characters
    text = text.replace("\u00a0", " ")
    return re.sub(r"\s+", " ", text).strip()


def decode(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")  # old Windows and Latin-1 files


def table_rows(rows: list[list[str]], page=None) -> list[Block]:
    """Repeat the column names in every row, so that each row makes sense alone."""
    rows = [[clean(cell or "") for cell in row] for row in rows]
    header, body = rows[0], rows[1:]
    if not body:
        return [Block("text", " | ".join(c for c in header if c), page)]
    out = []
    for row in body:
        pairs = [f"{h}: {c}" if h else c for h, c in zip(header, row) if c]
        out.append(Block("row", "; ".join(pairs), page))
    return out


# ---------- PDF ----------


def _pdf(data: bytes) -> list[Block]:
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as e:
        raise UnreadableFile("PDF is damaged") from e
    if doc.needs_pass:
        raise UnreadableFile("PDF is password protected")
    if doc.page_count == 0:
        raise UnreadableFile("PDF is damaged")

    lines_by_page = [_pdf_lines(page) for page in doc]
    sizes = Counter()
    for lines in lines_by_page:
        for line in lines:
            sizes[line["size"]] += len(line["text"])
    body = sizes.most_common(1)[0][0] if sizes else 0
    biggest = max(sizes, default=0)

    blocks, header = [], None
    for number, (page, lines) in enumerate(zip(doc, lines_by_page), start=1):
        if sum(len(line["text"]) for line in lines) < 20 and page.get_images():
            blocks += [Block("text", para, number) for para in _ocr(page)]
            continue

        tables = page.find_tables().tables
        items = []  # (top edge, blocks)
        for i, table in enumerate(tables):
            rows = table.extract()
            continues = i == 0 and header and len(rows[0]) == len(header) and rows[0] != header
            # a table that runs on from the last page without repeating its column names
            if continues and any(re.search(r"\d", c or "") for c in rows[0]):
                rows.insert(0, header)
            header = rows[0]
            items.append((table.bbox[1], table_rows(rows, number)))

        for line in lines:
            if _is_margin(line, page.rect.height, body):
                continue
            x, y = (line["box"][0] + line["box"][2]) / 2, (line["box"][1] + line["box"][3]) / 2
            if any(t.bbox[0] <= x <= t.bbox[2] and t.bbox[1] <= y <= t.bbox[3] for t in tables):
                continue
            kind = "text"
            if line["size"] >= body * 1.15 and len(line["text"]) < 120:
                kind = "title" if line["size"] == biggest and number == 1 else "heading"
            items.append((line["box"][1], [Block(kind, line["text"], number)]))
        if not tables:  # keep the file's own order, which is right for two-column pages
            blocks += [b for _, group in items for b in group]
        else:
            blocks += [b for _, group in sorted(items, key=lambda i: i[0]) for b in group]
    return blocks


def _pdf_lines(page) -> list[dict]:
    lines = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            text = "".join(span["text"] for span in line["spans"]).strip()
            if text:
                size = round(max(span["size"] for span in line["spans"]), 1)
                lines.append({"text": text, "size": size, "box": line["bbox"]})
    return lines


def _is_margin(line, page_height, body_size) -> bool:
    """Running headers, footers and page numbers: small text at the page edge."""
    top, bottom = line["box"][1], line["box"][3]
    at_edge = bottom < page_height * 0.06 or top > page_height * 0.94
    return at_edge and (line["size"] < body_size or line["text"].isdigit())


def _ocr(page) -> list[str]:
    if not shutil.which("tesseract"):
        raise UnreadableFile("Scanned PDF, and Tesseract (OCR) is not installed")
    image = page.get_pixmap(dpi=200).tobytes("png")
    result = subprocess.run(
        ["tesseract", "stdin", "stdout"], input=image, capture_output=True, timeout=120
    )
    if result.returncode:
        raise UnreadableFile("OCR failed")
    return result.stdout.decode("utf-8", errors="replace").splitlines()


# ---------- Word, Markdown and text ----------


def _docx(data: bytes) -> list[Block]:
    try:
        document = docx.Document(io.BytesIO(data))
    except Exception as e:
        raise UnreadableFile("Word file is damaged") from e
    blocks = []
    for item in document.iter_inner_content():
        if isinstance(item, Table):
            blocks += table_rows([[cell.text for cell in row.cells] for row in item.rows])
            continue
        style = (item.style.name if item.style else "").lower()
        kind = "title" if style == "title" else "heading" if style.startswith("heading") else "text"
        blocks.append(Block(kind, item.text))
    return blocks


def _markdown(text: str) -> list[Block]:
    text = re.sub(r"^\[[^\]]+\]:\s*<?data:.*$", "", text, flags=re.M)  # embedded images
    blocks, table, levels = [], [], []

    def end_table():
        if table:
            blocks.extend(table_rows(list(table)))
            table.clear()

    for line in text.splitlines():
        line = line.strip()
        if line.startswith("|") and line.endswith("|"):
            cells = [_plain(c) for c in re.split(r"(?<!\\)\|", line[1:-1])]
            if not all(re.fullmatch(r"\s*:?-+:?\s*", c) for c in cells):
                table.append(cells)
            continue
        end_table()
        heading = re.match(r"(#{1,6})\s+(.*)", line)
        if heading and _plain(heading[2]).strip():
            levels.append(len(heading[1]))
            blocks.append(Block("heading", _plain(heading[2])))
        else:
            blocks.append(Block("text", _plain(line)))
    end_table()
    # Google exports both titles and top headings as "#". The first one is the title if
    # it is alone on its level or if another heading follows it directly.
    filled = [b for b in blocks if b.text.strip()]
    if filled and filled[0].kind == "heading":
        followed_by_heading = len(filled) > 1 and filled[1].kind == "heading"
        if levels.count(levels[0]) == 1 or followed_by_heading:
            filled[0].kind = "title"
    return blocks


def _plain(text: str) -> str:
    text = re.sub(r"!\[[^\]]*\](\([^)]*\)|\[[^\]]*\])", "", text)  # images
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)  # links keep their words
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    return re.sub(r"\\([\\`*_{}\[\]()#+\-.!|<>~=&])", r"\1", text)


def _text(text: str) -> list[Block]:
    return [Block("text", line) for line in text.splitlines()]


SECRET = re.compile(r"passw|secret|token|api.?key|credential|private.?key", re.I)


def _json(text: str) -> list[Block]:
    """One line for each value, with the names that lead to it. Values that look secret are left out."""
    try:
        data = json.loads(text)
    except ValueError as e:
        raise UnreadableFile("JSON file is damaged") from e
    blocks = []

    def walk(value, path):
        if isinstance(value, dict):
            for key, inner in value.items():
                if not SECRET.search(key):
                    walk(inner, [*path, key])
        elif isinstance(value, list):
            for i, inner in enumerate(value, start=1):
                name = inner.get("name") if isinstance(inner, dict) else None
                if len(path) == 1 and isinstance(name, str):  # such as one step of a workflow
                    blocks.append(Block("heading", f"{path[0]}: {name}"))
                    walk(inner, [])
                else:
                    walk(inner, path if len(value) == 1 else [*path, str(i)])
        elif value not in (None, ""):
            blocks.append(Block("text", f"{' > '.join(path)}: {value}" if path else str(value)))

    try:
        walk(data, [])
    except RecursionError as e:
        raise UnreadableFile("JSON file is nested too deeply") from e
    return blocks
