"""All settings. Each one can be set in .env or as an environment variable."""

from functools import cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Where documents come from: "gdrive", or "local" to try the app without Google
    source: str = "gdrive"
    google_service_account_file: str = "secrets/service-account.json"
    gdrive_folder_id: str = ""
    local_folder: str = ""

    data_dir: str = "data"
    max_file_mb: int = 25
    sync_workers: int = 4

    ollama_url: str = "http://localhost:11434"
    embed_model: str = "nomic-embed-text"
    chat_model: str = "qwen2.5:7b"

    # "opensearch", or "local" (NumPy, no Docker needed)
    search_backend: str = "opensearch"
    opensearch_url: str = "http://localhost:9200"
    index_name: str = "drive-chunks"

    top_k: int = 5
    min_similarity: float = 0.5  # below this the question is off-topic: skip the LLM

    # Folder names (comma separated) with special meaning
    archive_folders: str = "Archive"
    restricted_folders: str = "Restricted"
    # Requests with this value in X-Access-Key may use restricted files. Empty = nobody may.
    restricted_access_key: str = ""

    def folder_set(self, value: str) -> set[str]:
        return {name.strip().lower() for name in value.split(",") if name.strip()}


@cache
def get_settings() -> Settings:
    return Settings()
