import os
import uuid

import pytest
from fastapi.testclient import TestClient

from app.api.main import app
from app.config import Settings
from app.connectors.gdrive import GoogleDrive
from app.search.local import LocalIndex
from app.search.opensearch import OpenSearchIndex
from app.services import Services

from .fakes import ROOT, FakeChat, FakeDriveSession, FakeEmbedder

BACKEND = os.getenv("TEST_BACKEND", "local")


@pytest.fixture
def drive():
    return FakeDriveSession()


@pytest.fixture
def index(tmp_path):
    if BACKEND == "local":
        yield LocalIndex(str(tmp_path))
        return
    url = os.getenv("OPENSEARCH_URL", "http://localhost:9200")
    index = OpenSearchIndex(url, f"test-{uuid.uuid4().hex[:8]}", "fake")
    yield index
    index.client.indices.delete(index=index.name, ignore_unavailable=True)


@pytest.fixture
def services(tmp_path, drive, index):
    settings = Settings(
        _env_file=None, data_dir=str(tmp_path), restricted_access_key="hr-key", min_similarity=0.1
    )
    connector = GoogleDrive(ROOT, session=drive, retry_wait=0)
    return Services(settings, connector, FakeEmbedder(), index, FakeChat())


@pytest.fixture
def client(services):
    app.state.services = services
    yield TestClient(app)
    del app.state.services
