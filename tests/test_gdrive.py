import pytest

from app.connectors.base import ConnectorError
from app.connectors.gdrive import GOOGLE_DOC, GoogleDrive

from .fakes import ROOT, Reply


def connect(drive, folder=ROOT):
    return GoogleDrive(folder, session=drive, retry_wait=0)


def test_reads_all_pages_and_subfolders(drive):
    sub = drive.folder("Policies")
    deep = drive.folder("2026", sub)
    for i in range(5):
        drive.file(f"f{i}", f"{i}.txt", b"x", parent=sub)
    drive.file("deep", "deep.txt", b"y", parent=deep)
    files = {f.id: f for f in connect(drive).list_files()}
    assert len(files) == 6
    assert files["deep"].path == "Policies/2026/deep.txt"


def test_google_docs_are_exported_and_others_downloaded(drive):
    drive.file("doc", "Leave", b"# Leave", GOOGLE_DOC)
    drive.file("txt", "a.txt", b"plain")
    connector = connect(drive)
    data = {f.id: connector.download(f) for f in connector.list_files()}
    assert data == {"doc": b"# Leave", "txt": b"plain"}


def test_retries_when_google_is_busy(drive):
    limit = {"error": {"errors": [{"reason": "userRateLimitExceeded"}]}}
    drive.failures = [Reply(503, {}), Reply(429, {}), Reply(403, limit)]
    assert connect(drive).list_files() == []


def test_wrong_or_trashed_folder_is_an_error_not_an_empty_drive(drive):
    with pytest.raises(ConnectorError, match="notFound"):
        connect(drive, "nope").list_files()
    drive.items[ROOT]["trashed"] = True
    with pytest.raises(ConnectorError, match="active folder"):
        connect(drive).list_files()


def test_missing_key_file_has_a_clear_error():
    with pytest.raises(ConnectorError, match="service account key"):
        GoogleDrive("x", "missing.json")
