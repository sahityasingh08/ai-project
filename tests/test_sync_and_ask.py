"""Drive -> index -> answer through the API, with fake models."""

import threading

import pytest

from app.connectors.base import ConnectorError
from app.llm.answerer import supporting
from app.search.base import Hit

from .fakes import Reply

HR = {"X-Access-Key": "hr-key"}


def sync(client):
    response = client.post("/sync-drive?wait=true")
    assert response.status_code == 200, response.text
    return response.json()["result"]


def ask(client, query, headers=None, **filters):
    response = client.post("/ask", json={"query": query, "filters": filters}, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def refund(days, version="1.0", date="1 January 2024"):
    text = f"Refund Policy\nPolicy code POL-REF-002. Version {version}. Effective {date}.\n"
    return (text + f"Refund window is {days} days.").encode()


def test_sync_then_ask(client, drive):
    drive.file("r", "refund.txt", refund(14))
    assert sync(client)["added"] == 1
    result = ask(client, "What is the refund window?")
    assert "14 days" in result["answer"] and result["sources"] == ["refund.txt"]
    assert result["citations"][0]["doc_id"] == "r"


def test_only_changes_are_processed(client, drive):
    drive.file("a", "refund.txt", refund(14))
    drive.file("b", "leave.txt", b"Leave rules\nInterns get 6 earned leaves.")
    sync(client)
    drive.downloads.clear()
    result = sync(client)
    assert result["unchanged"] == 2 and drive.downloads == []

    drive.file("a", "refund.txt", refund(10))  # edit
    drive.items["b"]["name"] = "leave-2026.txt"  # rename
    result = sync(client)
    assert (result["updated"], result["renamed"]) == (1, 1) and drive.downloads == ["a"]
    assert "10 days" in ask(client, "refund window")["answer"]
    assert ask(client, "earned leaves interns")["sources"] == ["leave-2026.txt"]

    del drive.items["b"]  # delete
    assert sync(client)["deleted"] == 1
    assert "leave-2026.txt" not in ask(client, "earned leaves interns")["sources"]


def test_shorter_new_version_leaves_no_old_chunks(client, drive):
    long = "Rules\n" + " ".join(f"Rule {i} is about topic{i} only." for i in range(120))
    drive.file("a", "rules.txt", long.encode())
    sync(client)
    drive.file("a", "rules.txt", b"Rules\nThere is a single rule now.")
    sync(client)
    ask(client, "topic119 rule")
    assert "topic119 only" not in client.app.state.services.answerer.chat.prompts[-1]


def test_restricted_files_need_the_key(client, drive):
    folder = drive.folder("Restricted")
    drive.file("s", "pay.txt", b"Salaries\nThe chief executive salary is 12 million.", parent=folder)
    drive.file("p", "public.txt", b"Office\nThe chief executive opens the office.")
    sync(client)
    question = "chief executive salary"
    assert "million" in ask(client, question, HR)["answer"]
    # asked second, so this also proves that the cache does not leak
    assert "million" not in str(ask(client, question))
    assert "million" not in client.app.state.services.answerer.chat.prompts[-1]
    assert "million" not in str(ask(client, question, {"X-Access-Key": "guess"}))
    assert "million" not in str(ask(client, question, folder="Restricted"))
    assert "pay.txt" not in client.get("/documents").text
    assert "pay.txt" in client.get("/documents", headers=HR).text


def test_moving_a_file_into_restricted_hides_it(client, drive):
    drive.file("s", "pay.txt", b"Salaries\nThe chief executive salary is 12 million.")
    sync(client)
    assert ask(client, "executive salary")["found"]
    drive.items["s"]["parent"] = drive.folder("Restricted")
    assert sync(client)["renamed"] == 1
    assert not ask(client, "executive salary")["found"]


def test_archive_is_only_used_on_request(client, drive):
    drive.file("old", "refund-2024.txt", refund(30), parent=drive.folder("Archive"))
    sync(client)
    assert not ask(client, "refund window")["found"]
    assert "30 days" in ask(client, "refund window", include_archived=True)["answer"]


def test_current_version_wins(client, drive):
    drive.file("1", "old.txt", refund(30))
    drive.file("2", "now.txt", refund(14, "2.0", "1 April 2026"))
    drive.file("3", "future.txt", refund(99, "3.0", "1 January 2999"))
    sync(client)
    ask(client, "refund window days")
    prompt = client.app.state.services.answerer.chat.prompts[-1]
    assert "14 days" in prompt and "30 days" not in prompt and "99 days" not in prompt


def test_copies_are_shown_to_the_model_once(client, drive):
    drive.file("1", "sop.txt", b"Laptop rules\nReport a lost laptop within 2 hours.")
    drive.file("2", "copy.txt", b"Laptop rules\nReport a lost laptop within 2 hours.")
    sync(client)
    ask(client, "lost laptop")
    assert client.app.state.services.answerer.chat.prompts[-1].count("within 2 hours") == 1


def test_folder_filter_includes_subfolders(client, drive):
    top = drive.folder("Policies")
    drive.file("1", "in.txt", b"Travel\nHotel limit is 100.", parent=drive.folder("Travel", top))
    drive.file("2", "out.txt", b"Travel\nHotel limit is 200.")
    sync(client)
    assert ask(client, "hotel limit", folder="policies")["sources"] == ["in.txt"]
    assert ask(client, "hotel limit", file_names=["out.txt"])["sources"] == ["out.txt"]


def test_one_bad_file_does_not_stop_the_rest(client, drive):
    drive.file("bad", "bad.pdf", b"%PDF-1.4 broken", "application/pdf")
    drive.file("png", "sheet.xlsx", b"x", "application/vnd.ms-excel")
    drive.file("ok", "ok.txt", b"Office\nThe office opens at nine.")
    result = sync(client)
    assert (result["added"], result["failed"], result["skipped"]) == (1, 1, 1)
    reasons = {d["file_name"]: d["reason"] for d in client.get("/documents").json()}
    assert reasons["bad.pdf"] == "PDF is damaged"
    assert sync(client)["unchanged"] == 3  # not tried again until the file changes


def test_failed_download_keeps_the_old_version_and_tries_again(client, drive):
    drive.file("a", "refund.txt", refund(14))
    sync(client)
    drive.file("a", "refund.txt", refund(10))
    drive.broken_downloads.add("a")
    assert sync(client)["failed"] == 1
    assert "14 days" in ask(client, "refund window")["answer"]
    drive.broken_downloads.clear()
    assert sync(client)["updated"] == 1
    assert "10 days" in ask(client, "refund window")["answer"]


def test_drive_outage_deletes_nothing(client, drive):
    drive.file("a", "refund.txt", refund(14))
    sync(client)
    drive.failures = [Reply(500, {})] * 4
    response = client.post("/sync-drive?wait=true")
    assert response.status_code == 502 and response.json()["status"] == "failed"
    assert ask(client, "refund window")["found"]


def test_rebuilds_when_the_records_or_the_index_are_lost(client, drive, services):
    drive.file("a", "refund.txt", refund(14))
    drive.file("b", "leave.txt", b"Leave rules\nInterns get 6 earned leaves.")
    sync(client)
    services.state.forget_files()
    del drive.items["b"]
    assert sync(client)["added"] == 1
    assert not ask(client, "earned leaves interns")["sources"] == ["leave.txt"]


def test_pipeline_change_reindexes_and_still_deletes(client, drive, services):
    drive.file("a", "refund.txt", refund(14))
    drive.file("b", "leave.txt", b"Leave rules\nInterns get 6 earned leaves.")
    sync(client)
    services.state.set("setup", "older")
    del drive.items["b"]
    result = sync(client)
    assert (result["updated"], result["deleted"]) == (1, 1)


def test_answers_are_cached_until_something_changes(client, drive):
    drive.file("a", "refund.txt", refund(14))
    sync(client)
    assert ask(client, "Refund window?")["cached"] is False
    assert ask(client, "  refund   WINDOW?")["cached"] is True
    sync(client)
    assert ask(client, "Refund window?")["cached"] is True
    drive.file("a", "refund.txt", refund(10))
    sync(client)
    assert ask(client, "Refund window?")["cached"] is False


@pytest.mark.parametrize(
    "reply",
    [
        {"found": False, "answer": "Maybe 5?", "used_sources": [1]},
        {"found": True, "answer": "It is 5.", "used_sources": []},
        {"found": True, "answer": "It is 5.", "used_sources": [42]},
    ],
)
def test_answers_without_a_real_source_are_refused(client, drive, services, reply):
    drive.file("a", "refund.txt", refund(14))
    sync(client)
    services.answerer.chat.reply = reply
    result = ask(client, "refund window")
    assert result["found"] is False and result["sources"] == []


def test_off_topic_questions_never_reach_the_model(client, drive, services):
    drive.file("a", "refund.txt", refund(14))
    sync(client)
    assert not ask(client, "xylophone zebra")["found"]
    assert services.answerer.chat.prompts == []


def test_ask_before_the_first_sync(client):
    assert ask(client, "anything at all")["found"] is False


def test_background_sync_runs_once_at_a_time(client, services):
    go = threading.Event()
    services.jobs._run_sync = lambda progress: go.wait(5) and {"added": 1}
    first = client.post("/sync-drive")
    second = client.post("/sync-drive")
    assert first.status_code == 202 and first.json()["job_id"] == second.json()["job_id"]
    go.set()
    services.jobs.wait()
    job = client.get(f"/sync-drive/{first.json()['job_id']}").json()
    assert job["status"] == "completed" and job["result"] == {"added": 1}
    assert client.get("/sync-drive/nope").status_code == 404


def test_sync_reports_setup_problems(client, services):
    def broken(progress):
        raise ConnectorError("GDRIVE_FOLDER_ID is not set")

    services.jobs._run_sync = broken
    response = client.post("/sync-drive?wait=true")
    assert response.status_code == 502 and response.json()["error"] == "GDRIVE_FOLDER_ID is not set"


@pytest.mark.parametrize(
    "body", [{}, {"query": " "}, {"query": "hi", "top_k": 99}, {"query": "hi", "filter": {}}]
)
def test_bad_requests(client, body):
    assert client.post("/ask", json=body).status_code == 422


def test_chat_page(client):
    response = client.get("/")
    assert response.status_code == 200 and "Ask your Drive" in response.text
    for name in ("logo", "pdf", "doc", "word", "text", "picture", "folder"):
        assert client.get(f"/assets/{name}.svg").headers["content-type"].startswith("image/svg")


def test_only_sources_that_support_the_answer_are_listed():
    rows = [
        "Limits\nGrade: G7, Tier 1; Hotel (INR): 6650",
        "Limits\nGrade: G7, Tier 2; Hotel (INR): 6,400",
        "Gifts\nDeclare gifts within 5 days.",
    ]
    hits = [Hit(str(i), {"chunk_text": text}) for i, text in enumerate(rows)]
    assert [h.id for h in supporting("The hotel limit for G7 in Tier 2 is INR 6400.", hits)] == ["1"]
    both = supporting("The Tier 2 hotel limit is 6400. Gifts must be declared within 5 days.", hits)
    assert {h.id for h in both} == {"1", "2"}
