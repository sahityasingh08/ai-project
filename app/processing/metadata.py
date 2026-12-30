"""Reads the policy code, version and effective date that a document states about itself."""

import re
from datetime import datetime

CODE = r"[A-Z]{2,5}-[A-Z]{2,5}-\d{2,4}"


def read_metadata(blocks) -> dict:
    top = [b.text for b in blocks[:8]]  # the document's own details, not codes it mentions later
    text = "\n".join(top)
    code = re.search(rf"\bpolicy code:?\s+({CODE})", text, re.I) or re.match(rf"({CODE})\b", text)
    version = re.search(r"\bversion:?\s+(\d+(?:\.\d+)*)", text, re.I)
    date = re.search(r"\beffective(?: from| date)?:?\s+(\d{1,2} [A-Z][a-z]+ \d{4})", text, re.I)
    effective = ""
    if date:
        try:
            effective = datetime.strptime(date[1], "%d %B %Y").date().isoformat()
        except ValueError:
            pass
    return {
        "doc_code": code[1].upper() if code else "",
        "version": version[1] if version else "",
        "effective_date": effective,
    }
