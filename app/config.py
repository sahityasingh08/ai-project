"""All settings. Each one can be set in .env or as an environment variable."""

from functools import cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Where documents come from: "gdrive", or "local" to try the app without Google
    source: str = "gdrive"
    google_service_account_file: str = "credentials/service-account.json"
    gdrive_folder_id: str = ""
    local_folder: str = ""

    data_dir: str = "data"
    max_file_mb: int = 25
    max_video_mb: int = 500
    sync_workers: int = 4

    # The Google Picker. These three are public values: every browser that opens the page gets them.
    google_client_id: str = ""
    google_api_key: str = ""
    google_app_id: str = ""  # the project number; taken from the client ID when empty

    # Text embeddings: "sentence-transformers" or "ollama"
    embed_provider: str = "sentence-transformers"
    embed_model: str = "BAAI/bge-small-en-v1.5"
    # Image embeddings: a CLIP model, which also embeds the question
    image_embed_model: str = "sentence-transformers/clip-ViT-B-32"

    # Speech in videos: tiny, base, small, medium or large-v3. Bigger is slower and more exact.
    whisper_model: str = "small"
    # Pictures taken from each video for the vision model, at most one every 15 seconds
    video_frames: int = 8

    ollama_url: str = "http://localhost:11434"
    chat_model: str = "qwen2.5:7b"
    vision_model: str = "qwen3-vl:4b-instruct"

    # "faiss" (files in DATA_DIR) or "opensearch"
    search_backend: str = "faiss"
    opensearch_url: str = "http://localhost:9200"
    index_name: str = "drive-chunks"

    top_k: int = 5
    # Below these the question is off-topic: skip the LLM. They depend on the embedding models.
    min_similarity: float = 0.55
    min_image_similarity: float = 0.27

    # Folder names (comma separated) with special meaning
    archive_folders: str = "Archive"
    restricted_folders: str = "Restricted"
    # Requests with this value in X-Access-Key may use restricted files. Empty = nobody may.
    restricted_access_key: str = ""

    @property
    def app_id(self) -> str:
        return self.google_app_id or self.google_client_id.split("-")[0]

    def folder_set(self, value: str) -> set[str]:
        return {name.strip().lower() for name in value.split(",") if name.strip()}


@cache
def get_settings() -> Settings:
    return Settings()
