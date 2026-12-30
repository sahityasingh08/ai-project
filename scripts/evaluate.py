"""Asks the Nimbus sample questions on a running server and checks the answers.

python scripts/evaluate.py before            # after the first sync
python scripts/evaluate.py after             # after the steps in sample/sync_changes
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
    parser.add_argument("stage", choices=["before", "after"])
    parser.add_argument("--url", default="http://localhost:8000")
    parser.add_argument("--markdown", action="store_true")
    args = parser.parse_args()

    questions = {**(BEFORE if args.stage == "before" else AFTER), **COMMON}
    passed, rows = 0, []
    for question, expected in questions.items():
        start = time.perf_counter()
        response = httpx.post(f"{args.url}/ask", json={"query": question}, timeout=300)
        response.raise_for_status()
        result = response.json()
        ok = check(result, expected)
        passed += ok
        sources = ", ".join(result["sources"]) or "-"
        print(f"{'PASS' if ok else 'FAIL'} {time.perf_counter() - start:5.1f}s  {question}")
        print(f"      {result['answer']}  [{sources}]")
        rows.append(f"| {question} | {result['answer']} | {sources} |")
    print(f"\n{passed} of {len(questions)} correct")
    if args.markdown:
        print("\n| Question | Answer | Sources |\n|---|---|---|\n" + "\n".join(rows))
    raise SystemExit(passed != len(questions))


if __name__ == "__main__":
    main()
