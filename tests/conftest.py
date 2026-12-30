import os
import uuid

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.config import Settings
from app.connectors.drive import GoogleDrive
from app.search.base import Indexes
from app.search.opensearch import OpenSearchIndex
from app.search.vector_store import FaissIndex
from app.services import Services

from .fakes import ROOT, FakeChat, FakeClip, FakeDriveSession, FakeEmbedder, FakeTranscriber, FakeVision

BACKEND = os.getenv("TEST_BACKEND", "faiss")


@pytest.fixture
def drive():
    return FakeDriveSession()


@pytest.fixture
def index(tmp_path):
    if BACKEND == "faiss":
        yield Indexes(FaissIndex(str(tmp_path), "text"), FaissIndex(str(tmp_path), "images"))
        return
    url = os.getenv("OPENSEARCH_URL", "http://localhost:9200")
    name = f"test-{uuid.uuid4().hex[:8]}"
    both = [OpenSearchIndex(url, name, "text"), OpenSearchIndex(url, name, "images")]
    yield Indexes(*both)
    for index in both:
        index.client.indices.delete(index=index.name, ignore_unavailable=True)


@pytest.fixture
def services(tmp_path, drive, index):
    settings = Settings(
        _env_file=None, data_dir=str(tmp_path), restricted_access_key="hr-key", min_similarity=0.1,
        min_image_similarity=0.9,
    )
    connector = GoogleDrive(ROOT, session=drive, retry_wait=0)
    return Services(
        settings, connector, FakeEmbedder(), index, FakeChat(), FakeClip(), FakeVision(),
        FakeTranscriber(),
    )  # fmt: skip


@pytest.fixture
def client(services):
    app.state.services = services
    yield TestClient(app)
    del app.state.services
