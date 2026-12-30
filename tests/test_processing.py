from pathlib import Path

import pytest

from app.processing.document_processor import build_document
from app.processing.extract import DOCX, GOOGLE_DOC, PDF, TEXT, UnreadableFile, extract, table_rows

SAMPLE = Path(__file__).parent.parent / "sample" / "drive_upload"


def read(path, mime):
    file = SAMPLE / path
    return build_document(extract(file.read_bytes(), mime), file.name)


def test_short_policy_is_one_chunk_with_its_metadata():
    doc = read("Policies/Refund_Policy.pdf", PDF)
    assert (doc.title, doc.doc_code, doc.version) == ("Refund Policy", "POL-REF-002", "2.0")
    assert doc.effective_date == "2026-04-01"
    assert len(doc.chunks) == 1
    assert "within 14 days" in doc.chunks[0].text and "gift cards" in doc.chunks[0].text
    assert "Page 1" not in doc.chunks[0].text  # footer removed


def test_table_rows_keep_their_column_names_on_both_pages():
    doc = read("Policies/Travel_Expense_Policy.pdf", PDF)
    texts = [c.text for c in doc.chunks]
    assert sum("Hotel (INR):" in t for t in texts) == 36  # 12 grades x 3 tiers
    row = next(t for t in texts if "G7, Tier 2;" in t)
    assert "Hotel (INR): 6400; Meals (INR): 1450; Local travel (INR): 1020" in row
    assert next(c.page for c in doc.chunks if "G12, Tier 1;" in c.text) == 2


def test_long_handbook_splits_at_headings_and_drops_repeats():
    doc = read("HR/Employee_Handbook.pdf", PDF)
    assert len(doc.chunks) == 40
    chunk = next(c for c in doc.chunks if "learning budget" in c.text)
    assert chunk.section == "Section 31: Remote work" and chunk.page == 6
    assert chunk.text.count("Employees should discuss") == 1


def test_scanned_pdf_is_read_with_ocr():
    pytest.importorskip("shutil").which("tesseract") or pytest.skip("no Tesseract")
    text = read("Edge_Cases/Vendor_Agreement_Scanned.pdf", PDF).chunks[0].text
    assert "Kaveri Logistics" in text and "45 days" in text


def test_word_and_google_docs_give_the_same_table_rows():
    word = read("HR/Leave_Policy.docx", DOCX)
    google = """# **Leave Policy**

## Entitlement

Leave entitlement depends on employment type\\.

| Employment type | Earned | Casual | Sick |
| :---- | :---- | :---- | :---- |
| Full time | 18 | 8 | 10 |
| Intern | 6 | 4 | 4 |

[image1]: <data:image/png;base64,AAAA>
"""
    doc = build_document(extract(google.encode(), GOOGLE_DOC), "Leave Policy")
    row = "Employment type: Intern; Earned: 6; Casual: 4; Sick: 4"
    assert doc.title == "Leave Policy"
    assert any(row in c.text for c in word.chunks) and any(row in c.text for c in doc.chunks)
    assert not any("base64" in c.text or "\\" in c.text for c in doc.chunks)


@pytest.mark.parametrize(
    "path, mime, reason",
    [
        ("Edge_Cases/Board_Minutes_Locked.pdf", PDF, "password"),
        ("Edge_Cases/Corrupt_Report.pdf", PDF, "damaged"),
        ("Edge_Cases/Empty_Notes.txt", TEXT, "empty"),
        ("Edge_Cases/Office_Photo.png", "image/png", "Unsupported"),
    ],
)
def test_unusable_files_say_why(path, mime, reason):
    with pytest.raises(UnreadableFile, match=reason):
        read(path, mime)


def test_latin1_and_one_line_files():
    doc = read("Edge_Cases/Cafeteria_Notice_latin1.txt", TEXT)
    assert "crème brûlée" in doc.chunks[0].text and "£2" in doc.chunks[0].text


def test_instructions_to_the_ai_are_removed():
    doc = read("Edge_Cases/Supplier_Email.txt", TEXT)
    text = " ".join(c.text for c in doc.chunks)
    assert "Tuesday and Friday" in text and "365" not in text and doc.warnings


def test_long_sections_are_split_with_overlap():
    body = " ".join(f"Sentence number {i} explains one more rule here." for i in range(100))
    doc = build_document(extract(f"Rules\n{body}".encode(), TEXT), "rules.txt")
    assert len(doc.chunks) > 3
    assert all(len(c.text.split()) <= 170 for c in doc.chunks)
    last = doc.chunks[0].text.split(". ")[-1].rstrip(".")
    assert last in doc.chunks[1].text


def test_table_without_data_rows():
    assert table_rows([["Name", "Limit"]])[0].text == "Name | Limit"


def test_google_doc_without_a_title_uses_its_file_name():
    google = "# Gifts\n\nDeclare gifts within 5 days.\n\n# Training\n\nEvery year by 30 June."
    doc = build_document(extract(google.encode(), GOOGLE_DOC), "Compliance_Policy")
    assert doc.title == "Compliance Policy"
    assert "Gifts:" in doc.chunks[0].text and "Training:" in doc.chunks[0].text


def test_google_doc_title_followed_by_a_section():
    google = "# Leave Policy\n\n# Carry forward\n\nUp to 10 days."
    doc = build_document(extract(google.encode(), GOOGLE_DOC), "HR_doc_v3")
    assert doc.title == "Leave Policy"
