"""Makes the search index match the source folder, touching only what changed."""

import logging
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import replace

from ..connectors.base import Connector, ConnectorError, RemoteFile
from ..embedding.embedder import ModelError
from ..processing.document_processor import build_document
from ..processing.extract import SUPPORTED, UnreadableFile, extract
from ..processing.images import IMAGE_TYPES, image_blocks, read_image
from ..processing.videos import VIDEO_TYPES, VideoReader
from .images import ImageFiles
from .state import State
from .videos import VideoFiles

log = logging.getLogger("ai-project.sync")
PIPELINE_VERSION = "3"  # raise this after changing extraction or chunking: re-indexes all files


PROGRESS = (
    "files_found", "unchanged", "documents_downloaded", "images_downloaded", "videos_downloaded",
    "documents_processed", "images_processed", "videos_processed", "chunks_created", "embeddings_generated", "failures",
)  # fmt: skip


class Syncer:
    def __init__(self, connector: Connector, state: State, embedder, index, settings,
                 clip, reader, images: ImageFiles,
                 video_reader: VideoReader, videos: VideoFiles, origin="folder", progress=None):  # fmt: skip
        self.connector = connector
        self.clip, self.reader, self.images = clip, reader, images
        self.video_reader, self.videos = video_reader, videos
        self.origin = origin
        self.progress = progress if progress is not None else {}
        self.progress.update(dict.fromkeys(PROGRESS, 0))
        self._counting = threading.Lock()
        self.state = state
        self.embedder = embedder
        self.index = index
        self.settings = settings
        self.archive = settings.folder_set(settings.archive_folders)
        self.restricted = settings.folder_set(settings.restricted_folders)

    def run(self) -> dict:
        files = self.connector.list_files()  # complete, or it raises and nothing is deleted
        removed = self.state.removed()
        files = [f for f in files if f.id not in removed]
        self._count("files_found", len(files))

        setup = f"{PIPELINE_VERSION}|{self.embedder.model}|{self.clip.model}|{self.index.name}"
        if self.index.ensure(self.embedder.dimension(), self.clip.dimension()):
            self.state.forget_files()  # the index is new and empty
        elif not self.state.files():
            self.index.clear()  # the index is older than our records: start clean
        elif self.state.get("setup") != setup:
            self.state.redo_files()  # new pipeline: process every file again
        self.state.set("setup", setup)

        known = self.state.files()
        result = Counter(added=0, updated=0, renamed=0, deleted=0, unchanged=0, skipped=0, failed=0)

        origins = self.state.origins()
        for file_id in known.keys() - {f.id for f in files}:
            if self.origin not in origins.get(file_id, ()):
                continue  # it came from the other kind of sync
            self.state.drop_origin(file_id, self.origin)
            if origins[file_id] == {self.origin}:
                self.forget(file_id)
                result["deleted"] += 1

        to_process = []
        for file in files:
            old = known.get(file.id)
            self.state.add_origin(file.id, self.origin)
            if old and self.origin == "picker" and "folder" in origins.get(file.id, ()):
                # both syncs know this file: the shared folder decides where it is
                file = replace(file, folder=old["folder"])
            # a file type that an older version of the app could not read
            now_readable = old and old["reason"].startswith("Unsupported") and _kind(file.mime)
            if old is None or old["fingerprint"] != file.fingerprint or now_readable:
                to_process.append(file)
                continue
            self._count("unchanged")
            if (old["name"], old["folder"]) != (file.name, file.folder):
                if old["status"] == "indexed":
                    self.index.update(file.id, self._location(file))
                self.state.move_file(file)
                self._changed()
                result["renamed"] += 1
            else:
                result["unchanged"] += 1

        # Download and parse in parallel; embed and store one file at a time, as soon as it is read.
        # Videos start last, so that nothing waits for them.
        to_process.sort(key=lambda f: ("documents", "", "images", "videos").index(_kind(f.mime)))
        with ThreadPoolExecutor(self.settings.sync_workers) as pool:
            for reading in as_completed([pool.submit(self._read, f) for f in to_process]):
                file, document, vector, problem = reading.result()
                old = known.get(file.id)
                if problem:
                    result[self._save_problem(file, old, problem)] += 1
                else:
                    self._store(file, document, vector)
                    result["updated" if old and old["status"] == "indexed" else "added"] += 1
        return dict(result)

    def _read(self, file: RemoteFile):
        """Runs in a worker thread. One bad file must never stop the sync."""
        try:
            kind = _kind(file.mime)
            if not kind:
                raise UnreadableFile(f"Unsupported file type: {file.mime}")
            limit = self.settings.max_video_mb if kind == "videos" else self.settings.max_file_mb
            if file.size > limit * 1024 * 1024:
                raise UnreadableFile(f"Larger than {limit} MB")
            if kind == "videos":
                document = self._read_video(file)
                self._count("videos_processed")
                return file, document, None, None
            data = self.connector.download(file)
            self._count(f"{kind}_downloaded")
            if kind == "images":
                document, vector = self._read_image(file, data)
            else:
                document, vector = build_document(extract(data, file.mime), file.name), None
            self._count(f"{kind}_processed")
            return file, document, vector, None
        except (UnreadableFile, ConnectorError, ModelError) as e:
            return file, None, None, e
        except Exception as e:
            log.exception("Unexpected problem in %s", file.id)
            return file, None, None, e

    def _read_image(self, file: RemoteFile, data: bytes):
        """A picture is found in two ways: by the text about it, and by its CLIP vector."""
        picture = read_image(data)
        about = self.reader.describe(picture)
        vector = self.clip.embed_image(picture.pixels)
        document = build_document(image_blocks(file.name, about), file.name)
        # A policy code in a diagram does not make the diagram a version of that policy
        document.doc_code = document.version = document.effective_date = ""
        self.images.save(file.id, data, picture)
        size = {"width": picture.width, "height": picture.height}
        self.state.save_image(file.id, {**about, **size, **picture.facts})
        return document, vector

    def _read_video(self, file: RemoteFile):
        with self.video_reader.one_at_a_time:  # from the download on: it is held in memory
            path = self.videos.stage(file.id, self.connector.download(file))
            self._count("videos_downloaded")
            try:
                document, about, poster = self.video_reader.read(path, file.name)
                self.videos.keep(file.id, poster)
            finally:
                self.videos.discard(file.id)
        self.state.save_video(file.id, about)
        return document

    def _count(self, name: str, amount=1):
        with self._counting:
            self.progress[name] += amount

    def forget(self, file_id: str):
        self.index.delete(file_id)
        self.images.delete(file_id)
        self.videos.delete(file_id)
        self.state.delete_file(file_id)
        self._changed()

    def _save_problem(self, file, old, problem) -> str:
        self._count("failures")
        if isinstance(problem, UnreadableFile):
            self.images.delete(file.id)
            self.state.delete_image(file.id)
            self.videos.delete(file.id)
            self.state.delete_video(file.id)
            self.index.delete(file.id)  # an older readable version is no longer true
            self._changed()
            text = str(problem)
            status = "skipped" if text.startswith(("Unsupported", "File is empty")) else "failed"
            self.state.save_file(file, status, file.fingerprint, reason=text)
            return status
        # Temporary: keep serving the old version, and try again next time
        known = isinstance(problem, (ConnectorError, ModelError))
        text = str(problem) if known else "Unexpected error, see log"
        if old and old["status"] == "indexed":
            self.index.update(file.id, self._location(file))
            self.state.save_file(file, "indexed", "", text, old["warnings"], old["chunks"])
            self._changed()
        else:
            self.state.save_file(file, "failed", "", text)
        return "failed"

    def _store(self, file: RemoteFile, document, image_vector=None):
        vectors = self.embedder.embed_documents([c.text for c in document.chunks])
        rows = [
            {
                "doc_id": file.id,
                "source": "gdrive" if self.settings.source == "gdrive" else "local",
                "chunk_no": i,
                "chunk_text": chunk.text,
                "section": chunk.section,
                "page": chunk.page,
                "mime": file.mime,
                "doc_code": document.doc_code,
                "version": document.version,
                "effective_date": document.effective_date,
                "embedding": vector.tolist(),
                **self._location(file),
            }
            for i, (chunk, vector) in enumerate(zip(document.chunks, vectors))
        ]
        image_rows = []
        if image_vector is not None:
            whole = "\n".join(chunk.text for chunk in document.chunks)
            image_rows = [{**rows[0], "chunk_text": whole, "embedding": image_vector.tolist()}]
        self.index.replace(file.id, rows, image_rows)
        self._count("chunks_created", len(rows))
        self._count("embeddings_generated", len(rows) + len(image_rows))
        # Saved last: after a crash the file is simply done again
        self.state.save_file(
            file, "indexed", file.fingerprint, warnings=document.warnings, chunks=len(rows)
        )
        self._changed()

    def _location(self, file: RemoteFile) -> dict:
        """The fields that depend on the file's name and folder, not on its content."""
        parts = [p for p in file.folder.split("/") if p]
        lower = {p.lower() for p in parts}
        return {
            "file_name": file.name,
            "folder": file.folder,
            # "a/b" is found by the filters "a" and "a/b"
            "folders": ["/".join(parts[: i + 1]).lower() for i in range(len(parts))],
            "link": file.link,
            "archived": bool(lower & self.archive),
            "restricted": bool(lower & self.restricted),
        }

    def _changed(self):
        """Makes every cached answer out of date."""
        self.state.set("index_version", int(self.state.get("index_version", "0")) + 1)


def _kind(mime: str) -> str:
    kinds = {"documents": SUPPORTED, "images": IMAGE_TYPES, "videos": VIDEO_TYPES}
    return next((kind for kind, types in kinds.items() if mime in types), "")
