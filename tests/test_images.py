"""Images and picked files, through the API, with fake models."""

import io

import httpx
import pytest
from PIL import Image

from app.connectors.drive import FOLDER, PickedDrive
from app.llm.ollama import OllamaChat
from app.processing.extract import UnreadableFile
from app.processing.images import read_image
from app.search.base import Filters
from app.search.vector_store import FaissIndex

from .fakes import picture
from .test_sync_and_ask import HR, ask, sync

TEXT = b"Refund rules\nThe refund window is 14 days."


@pytest.fixture
def picks(services, drive):
    services.picked_drive = lambda ids, token: PickedDrive(ids, token, session=drive, retry_wait=0)


def sync_picked(client, *ids):
    response = client.post(
        "/drive/sync", json={"file_ids": list(ids)}, headers={"X-Drive-Token": "token"}
    )
    assert response.status_code == 202, response.text
    client.app.state.services.jobs.wait()
    return client.get(f"/sync-drive/{response.json()['job_id']}").json()


def find(client, query, headers=None, **filters):
    body = {"query": query, "filters": filters}
    return [i["file_name"] for i in client.post("/search-images", json=body, headers=headers).json()]


def test_image_is_described_stored_and_served(client, drive):
    drive.file("i", "flow.png", picture("red"), "image/png")
    assert sync(client)["added"] == 1
    doc = client.get("/documents").json()[0]
    about = doc["image"]
    assert (about["width"], about["height"], about["format"]) == (80, 60, "PNG")
    assert about["description"] == "A red approval diagram." and "Step red" in about["ocr_text"]
    preview = client.get(doc["image_url"])
    assert preview.headers["content-type"] == "image/jpeg"
    assert Image.open(io.BytesIO(preview.content)).size == (80, 60)


def test_images_are_found_by_look_and_by_text(client, drive):
    for color in ("red", "green", "blue"):
        drive.file(color, f"{color}.png", picture(color), "image/png")
    sync(client)
    assert find(client, "something red")[0] == "red.png"
    assert find(client, "finance pays")  # only in the description
    assert find(client, "xylophone zebra") == []


def test_question_about_an_image_sends_the_picture(client, drive, services):
    drive.file("i", "flow.png", picture("green"), "image/png")
    drive.file("t", "refund.txt", TEXT)
    sync(client)
    result = ask(client, "Which image is green?")
    assert services.answerer.vision.seen == [["green"]]
    assert result["sources"] == ["flow.png"]
    assert result["citations"][0]["type"] == "image"
    assert client.get(result["citations"][0]["image_url"]).status_code == 200
    # text questions keep using the text model
    assert ask(client, "refund window days")["sources"] == ["refund.txt"]
    assert len(services.answerer.vision.seen) == 1


def test_question_about_a_document_and_an_image_shows_both(client, drive, services):
    drive.file("i", "flow.png", picture("green"), "image/png")
    drive.file("t", "refund.txt", TEXT)
    sync(client)
    services.answerer.vision.reply = {
        "found": True, "answer": "The refund window is 14 days. It is green.", "used_sources": [1, 2],
    }  # fmt: skip
    result = ask(client, "Compare the refund window with the green diagram")
    assert {c["type"] for c in result["citations"]} == {"document", "image"}
    assert "14 days" in services.answerer.vision.prompts[-1]


def test_file_type_filter(client, drive):
    drive.file("i", "flow.png", picture("green"), "image/png")
    drive.file("t", "finance.txt", b"Finance\nThe finance manager pays.")
    sync(client)
    assert ask(client, "finance pays", file_type="document")["sources"] == ["finance.txt"]
    assert ask(client, "finance pays", file_type="image")["sources"] == ["flow.png"]


def test_restricted_images_stay_hidden(client, drive):
    drive.file("i", "pay.png", picture("red"), "image/png", parent=drive.folder("Restricted"))
    sync(client)
    assert find(client, "red image") == [] and find(client, "red image", HR) == ["pay.png"]
    assert not ask(client, "red image")["found"]
    assert client.get("/images/i").status_code == 404
    assert client.get("/images/i", headers=HR).status_code == 200


def test_unchanged_images_are_not_downloaded_or_described_again(client, drive, services):
    drive.file("i", "flow.png", picture("red"), "image/png")
    sync(client)
    sync(client)
    assert drive.downloads == ["i"] and services.reader.vision.described == 1
    drive.file("copy", "copy.png", picture("red"), "image/png")
    sync(client)
    assert services.reader.vision.described == 1  # same picture, known description


def test_deleted_and_broken_images_leave_nothing_behind(client, drive, services):
    drive.file("i", "flow.png", picture("red"), "image/png")
    drive.file("bad", "bad.png", b"not a picture", "image/png")
    assert sync(client)["failed"] == 1
    drive.file("i", "flow.png", b"now broken", "image/png")
    sync(client)
    assert find(client, "red") == [] and client.get("/images/i").status_code == 404
    drive.file("i", "flow.png", picture("red"), "image/png")
    sync(client)
    del drive.items["i"]
    sync(client)
    assert find(client, "red") == [] and list(services.images.folder.iterdir()) == []


def test_picked_files_and_nested_folders(client, drive, services, picks):
    top = drive.folder("Project")
    drive.file("deep", "deep.png", picture("blue"), "image/png", parent=drive.folder("Art", top))
    drive.file("t", "refund.txt", TEXT, parent=top)
    drive.file("other", "other.txt", b"Other\nNobody picked this.")
    job = sync_picked(client, top, "t")  # the file is also inside the folder
    assert job["status"] == "completed", job
    assert job["result"]["added"] == 2
    progress = job["progress"]
    assert progress["files_found"] == 2 and progress["failures"] == 0
    assert progress["documents_downloaded"] == progress["images_processed"] == 1
    assert progress["embeddings_generated"] == progress["chunks_created"] + 1
    files = {d["doc_id"]: d["folder"] for d in client.get("/documents").json()}
    assert files == {"deep": "Project/Art", "t": "Project"}
    selection = client.get("/drive/selection").json()
    assert [(i["id"], i["mime"] == FOLDER) for i in selection] == [(top, True), ("t", False)]


def test_removing_a_picked_file_removes_it_from_the_answers(client, drive, picks):
    drive.file("t", "refund.txt", TEXT)
    drive.file("i", "flow.png", picture("red"), "image/png")
    sync_picked(client, "t", "i")
    assert sync_picked(client, "i")["result"]["deleted"] == 1
    assert not ask(client, "refund window days")["found"]
    assert sync_picked(client)["result"]["deleted"] == 1
    assert client.get("/documents").json() == []


def test_folder_sync_and_picker_do_not_delete_each_others_files(client, drive, picks):
    drive.items["mine"] = {"id": "mine", "name": "Mine", "mimeType": FOLDER, "parent": None}
    drive.file("own", "own.txt", b"Own\nThe garden opens at noon.", parent="mine")
    drive.file("both", "refund.txt", TEXT, parent=drive.folder("Policies"))
    sync_picked(client, "own", "both")
    assert sync(client)["deleted"] == 0
    assert sync_picked(client, "both")["result"] | {"unchanged": 0} == {
        "added": 0, "updated": 0, "renamed": 0, "deleted": 1, "unchanged": 0, "skipped": 0, "failed": 0,
    }  # fmt: skip
    assert sync_picked(client)["result"]["deleted"] == 0  # the shared folder still has it
    assert ask(client, "refund window days")["found"]


def test_file_picked_out_of_a_restricted_folder_stays_restricted(client, drive, picks):
    inner = drive.folder("Pay", drive.folder("Restricted"))
    drive.file("s", "pay.txt", b"Salaries\nThe chief salary is 12 million.", parent=inner)
    sync_picked(client, "s")
    assert not ask(client, "chief salary")["found"]
    assert ask(client, "chief salary", HR)["found"]


def test_picked_file_that_is_not_available_deletes_nothing(client, drive, picks):
    drive.file("t", "refund.txt", TEXT)
    sync_picked(client, "t")
    data = drive.items.pop("t")
    job = sync_picked(client, "t")
    assert job["status"] == "failed" and "not available" in job["error"]
    assert ask(client, "refund window days")["found"]
    drive.items["t"] = data
    assert sync_picked(client, "t")["result"]["unchanged"] == 1


def test_picker_requests_are_checked(client, services):
    assert client.post("/drive/sync", json={"file_ids": ["a"]}).status_code == 401
    bad = {"file_ids": ["a' or name contains '"]}
    assert client.post("/drive/sync", json=bad, headers={"X-Drive-Token": "t"}).status_code == 422
    config = client.get("/drive/config").json()
    assert config["picker_ready"] is False and "image/webp" in config["mime_types"]


def test_reads_common_formats_and_turns_photos_upright():
    for kind in ("PNG", "JPEG", "WEBP", "GIF", "BMP", "TIFF", "HEIF"):
        assert read_image(picture("blue", kind=kind)).facts["format"] == kind
    exif = Image.Exif()
    exif[274] = 6  # the camera was held sideways
    exif[306] = "2026:05:01 10:00:00"
    out = io.BytesIO()
    Image.new("RGB", (80, 60)).save(out, "JPEG", exif=exif)
    photo = read_image(out.getvalue())
    assert (photo.width, photo.height) == (60, 80)
    assert photo.facts["taken"] == "2026-05-01 10:00:00"
    with pytest.raises(UnreadableFile, match="damaged"):
        read_image(b"\x89PNG broken")


def test_vectors_survive_a_restart(tmp_path):
    row = {
        "doc_id": "a", "chunk_no": 0, "chunk_text": "hello", "embedding": [1.0, 0.0], "folders": [],
        "file_name": "a", "mime": "text/plain", "restricted": False, "archived": False,
    }  # fmt: skip
    index = FaissIndex(str(tmp_path))
    index.ensure(2)
    index.replace("a", [row])
    index.replace("b", [{**row, "doc_id": "b", "embedding": [0.0, 1.0]}])
    index.delete("a")
    again = FaissIndex(str(tmp_path))
    assert again.ensure(2) is False
    from app.search.base import Filters

    hits = again.by_vector([0.0, 1.0], Filters(), 5)
    assert [h.data["doc_id"] for h in hits] == ["b"] and hits[0].similarity == 1
    assert len(list(tmp_path.glob("*.faiss"))) == 1


def test_a_dropped_request_is_sent_again(monkeypatch):
    replies = [500, 200]

    def post(url, json, timeout):
        body = {"message": {"content": '{"ok": true}'}}
        return httpx.Response(replies.pop(0), json=body, request=httpx.Request("POST", url))

    monkeypatch.setattr("app.llm.ollama.httpx.post", post)
    monkeypatch.setattr("app.llm.ollama.time.sleep", lambda s: None)
    assert OllamaChat("http://x", "m").ask_json("", "", {}) == {"ok": True} and not replies
