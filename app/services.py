"""Builds the parts from the settings and connects them."""

from .config import Settings
from .connectors.gdrive import GoogleDrive
from .connectors.local import LocalFolder
from .embedding.ollama import OllamaEmbedder
from .llm.answerer import Answerer
from .llm.ollama import OllamaChat
from .pipeline.jobs import SyncJobs
from .pipeline.state import State
from .pipeline.sync import Syncer
from .search.local import LocalIndex
from .search.opensearch import OpenSearchIndex
from .search.retriever import Retriever


class Services:
    def __init__(self, settings: Settings, connector=None, embedder=None, index=None, chat=None):
        self.settings = s = settings
        self.state = State(s.data_dir)
        self.embedder = embedder or OllamaEmbedder(s.ollama_url, s.embed_model, self.state)
        self.index = index or self._index()
        self._connector = connector
        self.jobs = SyncJobs(self.sync)
        self.answerer = Answerer(
            Retriever(self.embedder, self.index, s.min_similarity),
            chat or OllamaChat(s.ollama_url, s.chat_model),
            self.state,
        )

    def _index(self):
        s = self.settings
        if s.search_backend == "local":
            return LocalIndex(s.data_dir)
        return OpenSearchIndex(s.opensearch_url, s.index_name, s.embed_model)

    def connector(self):
        """Made when a sync starts, so /ask works even without a Google key."""
        if self._connector:
            return self._connector
        s = self.settings
        if s.source == "local":
            return LocalFolder(s.local_folder)
        return GoogleDrive(s.gdrive_folder_id, s.google_service_account_file)

    def sync(self) -> dict:
        return Syncer(self.connector(), self.state, self.embedder, self.index, self.settings).run()

    def is_restricted(self, folder: str) -> bool:
        names = self.settings.folder_set(self.settings.restricted_folders)
        return bool({part.lower() for part in folder.split("/")} & names)
