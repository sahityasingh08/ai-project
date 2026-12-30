"""Builds the parts from the settings and connects them."""

from .config import Settings
from .connectors.drive import GoogleDrive, PickedDrive
from .connectors.local import LocalFolder
from .embedding.ollama import OllamaEmbedder
from .embedding.sentence import ClipEmbedder, SentenceEmbedder
from .llm.answerer import Answerer
from .llm.ollama import OllamaChat
from .pipeline.images import ImageFiles
from .pipeline.jobs import SyncJobs
from .pipeline.state import State
from .pipeline.sync import Syncer
from .pipeline.videos import VideoFiles
from .processing.images import ImageReader
from .processing.videos import Transcriber, VideoReader
from .search.base import Indexes
from .search.opensearch import OpenSearchIndex
from .search.retriever import Retriever
from .search.vector_store import FaissIndex


class Services:
    def __init__(self, settings: Settings, connector=None, embedder=None, indexes=None, chat=None,
                 clip=None, vision=None, transcriber=None):  # fmt: skip
        self.settings = s = settings
        self.state = State(s.data_dir)
        self.images = ImageFiles(s.data_dir)
        self.embedder = embedder or self._embedder()
        self.clip = clip or ClipEmbedder(s.image_embed_model)
        self.indexes = indexes or Indexes(
            self._index("chunks", s.embed_model), self._index("images", s.image_embed_model)
        )
        vision = vision or OllamaChat(s.ollama_url, s.vision_model)
        self.reader = ImageReader(vision, self.state)
        self.videos = VideoFiles(s.data_dir)
        self.video_reader = VideoReader(
            transcriber or Transcriber(s.whisper_model), self.reader, self.state, s.video_frames
        )
        self._connector = connector
        self.jobs = SyncJobs(self.sync, lambda job: self.state.set_json("last_sync", job))
        self.retriever = Retriever(
            self.embedder, self.clip, self.indexes, s.min_similarity, s.min_image_similarity
        )
        self.answerer = Answerer(
            self.retriever,
            chat or OllamaChat(s.ollama_url, s.chat_model),
            vision,
            self.images,
            self.state,
        )

    def _embedder(self):
        s = self.settings
        if s.embed_provider == "ollama":
            return OllamaEmbedder(s.ollama_url, s.embed_model, self.state)
        return SentenceEmbedder(s.embed_model, self.state)

    def _index(self, kind: str, model: str):
        # Vectors of different models cannot be mixed, so each model gets its own index
        s = self.settings
        if s.search_backend == "opensearch":
            return OpenSearchIndex(s.opensearch_url, f"{s.index_name}-{kind}", model)
        return FaissIndex(s.data_dir, f"{kind}-{model}")

    def connector(self):
        """Made when a sync starts, so /ask works even without a Google key."""
        if self._connector:
            return self._connector
        s = self.settings
        if s.source == "local":
            return LocalFolder(s.local_folder)
        return GoogleDrive(s.gdrive_folder_id, s.google_service_account_file)

    def sync(self, progress=None) -> dict:
        return self._sync(self.connector(), "folder", progress)

    def picked_drive(self, ids: list[str], token: str):
        return PickedDrive(ids, token)

    def sync_picked(self, ids: list[str], token: str, progress=None) -> dict:
        """Makes the index match exactly what is picked; the shared folder is left alone."""
        drive = self.picked_drive(ids, token)
        for file_id in ids:
            self.state.drop_removed(file_id)  # picked by hand again: it is wanted after all
        result = self._sync(drive, "picker", progress)
        self.state.set_json("picked", drive.picked)
        return result

    def remove(self, file: dict):
        """Takes a file out of the app, and keeps later syncs from bringing it back.
        Nothing changes in Google Drive."""
        picked = self.state.get_json("picked", [])
        kept = [item for item in picked if item["id"] != file["id"]]
        if len(kept) == len(picked) or "folder" in self.state.origins().get(file["id"], ()):
            self.state.add_removed(file)  # it is in a folder, so a sync would find it again
        self.state.set_json("picked", kept)
        self._syncer(None, "folder", None).forget(file["id"])

    def _sync(self, connector, origin, progress):
        return self._syncer(connector, origin, progress).run()

    def _syncer(self, connector, origin, progress):
        return Syncer(
            connector, self.state, self.embedder, self.indexes, self.settings,
            self.clip, self.reader, self.images, self.video_reader, self.videos, origin, progress,
        )  # fmt: skip

    def is_restricted(self, folder: str) -> bool:
        return self._inside(folder, self.settings.restricted_folders)

    def is_archived(self, folder: str) -> bool:
        return self._inside(folder, self.settings.archive_folders)

    def _inside(self, folder: str, names: str) -> bool:
        return bool({part.lower() for part in folder.split("/")} & self.settings.folder_set(names))
