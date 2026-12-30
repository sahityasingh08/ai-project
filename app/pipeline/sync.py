"""Makes the search index match the source folder, touching only what changed."""

import logging
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from ..connectors.base import Connector, ConnectorError, RemoteFile
from ..processing.chunker import build_document
from ..processing.extract import SUPPORTED, UnreadableFile, extract
from .state import State

log = logging.getLogger("nimbus.sync")
PIPELINE_VERSION = "1"  # raise this after changing extraction or chunking: re-indexes all files


class Syncer:
    def __init__(self, connector: Connector, state: State, embedder, index, settings):
        self.connector = connector
        self.state = state
        self.embedder = embedder
        self.index = index
        self.settings = settings
        self.archive = settings.folder_set(settings.archive_folders)
        self.restricted = settings.folder_set(settings.restricted_folders)

    def run(self) -> dict:
        files = self.connector.list_files()  # complete, or it raises and nothing is deleted

        setup = f"{PIPELINE_VERSION}|{self.embedder.model}|{self.index.name}"
        if self.index.ensure(self.embedder.dimension()):
            self.state.forget_files()  # the index is new and empty
        elif not self.state.files():
            self.index.clear()  # the index is older than our records: start clean
        elif self.state.get("setup") != setup:
            self.state.redo_files()  # new pipeline: process every file again
        self.state.set("setup", setup)

        known = self.state.files()
        result = Counter(added=0, updated=0, renamed=0, deleted=0, unchanged=0, skipped=0, failed=0)

        for file_id in known.keys() - {f.id for f in files}:
            self.index.delete(file_id)
            self.state.delete_file(file_id)
            self._changed()
            result["deleted"] += 1

        to_process = []
        for file in files:
            old = known.get(file.id)
            if old is None or old["fingerprint"] != file.fingerprint:
                to_process.append(file)
                continue
            if (old["name"], old["folder"]) != (file.name, file.folder):
                if old["status"] == "indexed":
                    self.index.update(file.id, self._location(file))
                self.state.move_file(file)
                self._changed()
                result["renamed"] += 1
            else:
                result["unchanged"] += 1

        # Download and parse in parallel; embed and store one file at a time
        with ThreadPoolExecutor(self.settings.sync_workers) as pool:
            for file, document, problem in pool.map(self._read, to_process):
                old = known.get(file.id)
                if problem:
                    result[self._save_problem(file, old, problem)] += 1
                else:
                    self._store(file, document)
                    result["updated" if old and old["status"] == "indexed" else "added"] += 1
        return dict(result)

    def _read(self, file: RemoteFile):
        """Runs in a worker thread. One bad file must never stop the sync."""
        try:
            if file.mime not in SUPPORTED:
                raise UnreadableFile(f"Unsupported file type: {file.mime}")
            if file.size > self.settings.max_file_mb * 1024 * 1024:
                raise UnreadableFile(f"Larger than {self.settings.max_file_mb} MB")
            blocks = extract(self.connector.download(file), file.mime)
            return file, build_document(blocks, file.name), None
        except (UnreadableFile, ConnectorError) as e:
            return file, None, e
        except Exception as e:
            log.exception("Unexpected problem in %s", file.id)
            return file, None, e

    def _save_problem(self, file, old, problem) -> str:
        if isinstance(problem, UnreadableFile):
            self.index.delete(file.id)  # an older readable version is no longer true
            self._changed()
            text = str(problem)
            status = "skipped" if text.startswith(("Unsupported", "File is empty")) else "failed"
            self.state.save_file(file, status, file.fingerprint, reason=text)
            return status
        # Temporary: keep serving the old version, and try again next time
        text = str(problem) if isinstance(problem, ConnectorError) else "Unexpected error, see log"
        if old and old["status"] == "indexed":
            self.index.update(file.id, self._location(file))
            self.state.save_file(file, "indexed", "", text, old["warnings"], old["chunks"])
            self._changed()
        else:
            self.state.save_file(file, "failed", "", text)
        return "failed"

    def _store(self, file: RemoteFile, document):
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
        self.index.replace(file.id, rows)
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
