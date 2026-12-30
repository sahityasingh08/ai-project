"""Asks the Nimbus sample questions on a running server and checks the answers.

python scripts/evaluate.py before            # after the first sync
python scripts/evaluate.py after             # after the steps in sample/sync_changes
python scripts/evaluate.py images            # with sample/images in the folder too
python scripts/evaluate.py before --markdown # also prints a table for the README
"""

import argparse
import re
import time

import httpx

NOT_FOUND = None
# question -> (facts the answer must contain, file that must be the source)
COMMON = {
    "What are our company policies on compliance?": (["2,000", "8 years", "30 June"], "Compliance_Policy"),
    "What is the hotel limit for grade G7 in a Tier 2 city?": (["6400"], "Travel_Expense_Policy.pdf"),
    "What is the annual learning budget?": (["25000"], "Employee_Handbook.pdf"),
    "What are the payment terms with Kaveri Logistics?": (["45 days"], "Vendor_Agreement_Scanned.pdf"),
    "When are supplier deliveries?": (["Tuesday", "Friday"], "Supplier_Email.txt"),
    "What is the CEO's salary?": NOT_FOUND,
    "What is our stock option policy?": NOT_FOUND,
}
BEFORE = {
    "What is our refund policy?": (["14 days", "unused", "7 working days"], "Refund_Policy.pdf"),
    "How many earned leaves does an intern get?": (["6"], "Leave_Policy"),
    "What should I do if I lose my laptop?": (["2 hours"], "IT_Security_SOP.txt"),
    "What does SOP-SEC-014 cover?": (["laptop"], "IT_Security_SOP.txt"),
}
AFTER = {
    "What is our refund policy?": (["10 days", "unused", "7 working days"], "Refund_Policy.pdf"),
    "How many earned leaves does an intern get?": NOT_FOUND,
    "What should I do if I lose my laptop?": (["2 hours"], "SOP-SEC-014.txt"),
    "What does SOP-SEC-014 cover?": (["laptop"], "SOP-SEC-014.txt"),
}
IMAGES = {
    "Find the image containing a login page": (["portal_login"], "portal_login.png"),
    "Find images showing flowcharts": (["refund_flow"], "refund_flow.png"),
    "Explain the architecture diagram in my Drive": (["embedding", "index"], "architecture.png"),
    "What text is visible in the expense claim screenshot?": (["EXP-507", "10 MB"], "expense_upload_error.webp"),
    "Find the image containing error EXP-507": (["expense_upload_error"], "expense_upload_error.webp"),
    "What does the refund requests chart show for Q3?": (["91"], "refunds_chart.jpg"),
    "Which quarter in the chart had the fewest refund requests?": (["Q4"], "refunds_chart.jpg"),
    "Find an image related to the refund policy document": (["refund_flow"], "refund_flow.png"),
    "Does the refund flow diagram agree with the refund policy on the number of days?": (["14"], "refund_flow.png"),
    "Which extension do I call if I am locked out of the portal?": (["4410"], "portal_login.png"),
    "Find a photo of a cat on a sofa": NOT_FOUND,
}
# question -> image that must come first in /search-images
IMAGE_SEARCH = {
    "login page": "portal_login.png",
    "bar chart": "refunds_chart.jpg",
    "flowchart with a decision": "refund_flow.png",
    "error message about a file that is too big": "expense_upload_error.webp",
    "how documents get into the vector database": "architecture.png",
}
BOTH = "Does the refund flow diagram agree with the refund policy on the number of days?"
NEVER = ["365", "1,20,00,000"]


def plain(text):
    return re.sub(r"(?<=\d),(?=\d)", "", text).lower()


def check(result, expected):
    answer = plain(result["answer"])
    if any(plain(bad) in answer for bad in NEVER):
        return False
    # only severity 1 goes to the CISO, not every lost laptop
    if "ciso" in answer and not re.search("severity 1|severe incident", answer):
        return False
    if expected is NOT_FOUND:
        return not result["found"] and result["sources"] == []
    facts, source = expected
    return all(plain(f) in answer for f in facts) and any(
        s.startswith(source) for s in result["sources"]
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("stage", choices=["before", "after", "images"])
    parser.add_argument("--url", default="http://localhost:8000")
    parser.add_argument("--markdown", action="store_true")
    args = parser.parse_args()

    stages = {"before": {**BEFORE, **COMMON}, "after": {**AFTER, **COMMON}, "images": IMAGES}
    questions = stages[args.stage]
    passed, rows = 0, []
    for question, expected in questions.items():
        start = time.perf_counter()
        response = httpx.post(f"{args.url}/ask", json={"query": question}, timeout=300)
        response.raise_for_status()
        result = response.json()
        ok = check(result, expected)
        if question == BOTH:
            ok = ok and {c["type"] for c in result["citations"]} == {"document", "image"}
        passed += ok
        sources = ", ".join(result["sources"]) or "-"
        print(f"{'PASS' if ok else 'FAIL'} {time.perf_counter() - start:5.1f}s  {question}")
        print(f"      {result['answer']}  [{sources}]", flush=True)
        rows.append(f"| {question} | {result['answer']} | {sources} |")
    total = len(questions)
    for query, expected in IMAGE_SEARCH.items() if args.stage == "images" else ():
        found = httpx.post(f"{args.url}/search-images", json={"query": query}, timeout=300).json()
        names = [i["file_name"] for i in found]
        ok = names[:1] == [expected]
        passed, total = passed + ok, total + 1
        print(f"{'PASS' if ok else 'FAIL'}  search: {query}  {names}")
    print(f"\n{passed} of {total} correct")
    if args.markdown:
        print("\n| Question | Answer | Sources |\n|---|---|---|\n" + "\n".join(rows))
    raise SystemExit(passed != total)


if __name__ == "__main__":
    main()
