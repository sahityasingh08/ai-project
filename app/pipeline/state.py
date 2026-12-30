"""SQLite: what was synced, so the next sync only handles changes, plus the embedding cache."""

import json
import sqlite3
import threading
from pathlib import Path

import numpy as np

SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
    id TEXT PRIMARY KEY, name TEXT, folder TEXT, mime TEXT, modified TEXT, link TEXT,
    fingerprint TEXT,           -- empty = try this file again on the next sync
    status TEXT,                -- indexed, skipped or failed
    reason TEXT, warnings TEXT, chunks INTEGER
);
-- "folder" (the shared folder) or "picker" (chosen by hand). A file can have both, and is only
-- removed when the last one lets go of it.
CREATE TABLE IF NOT EXISTS origins (file_id TEXT, origin TEXT, PRIMARY KEY (file_id, origin));
INSERT INTO origins SELECT id, 'folder' FROM files WHERE id NOT IN (SELECT file_id FROM origins);
-- Taken out by hand on the page. A sync leaves these files out until they are put back.
CREATE TABLE IF NOT EXISTS removed (id TEXT PRIMARY KEY, name TEXT, folder TEXT, mime TEXT);
CREATE TABLE IF NOT EXISTS images (id TEXT PRIMARY KEY, about TEXT);
CREATE TABLE IF NOT EXISTS videos (id TEXT PRIMARY KEY, about TEXT);
CREATE TABLE IF NOT EXISTS embeddings (key TEXT PRIMARY KEY, vector BLOB);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""


class State:
    def __init__(self, data_dir: str):
        Path(data_dir).mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(Path(data_dir) / "state.db", check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        with self._lock, self._db:
            self._db.executescript(SCHEMA)

    def _run(self, sql, args=()):
        with self._lock, self._db:
            return self._db.execute(sql, args).fetchall()

    # files
    def files(self) -> dict[str, dict]:
        rows = self._run("SELECT * FROM files ORDER BY folder, name")
        return {r["id"]: {**dict(r), "warnings": json.loads(r["warnings"])} for r in rows}

    def save_file(self, file, status, fingerprint, reason="", warnings=(), chunks=0):
        self._run(
            "INSERT OR REPLACE INTO files VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (file.id, file.name, file.folder, file.mime, file.modified, file.link,
             fingerprint, status, reason, json.dumps(list(warnings)), chunks),
        )  # fmt: skip

    def move_file(self, file):
        self._run(
            "UPDATE files SET name=?, folder=?, modified=?, link=? WHERE id=?",
            (file.name, file.folder, file.modified, file.link, file.id),
        )

    def delete_file(self, file_id):
        for table in ("files", "origins", "images", "videos"):
            column = "file_id" if table == "origins" else "id"
            self._run(f"DELETE FROM {table} WHERE {column}=?", (file_id,))

    def forget_files(self):
        for table in ("files", "origins", "images", "videos"):
            self._run(f"DELETE FROM {table}")

    def origins(self) -> dict[str, set[str]]:
        found = {}
        for r in self._run("SELECT * FROM origins"):
            found.setdefault(r["file_id"], set()).add(r["origin"])
        return found

    def add_origin(self, file_id, origin):
        self._run("INSERT OR IGNORE INTO origins VALUES (?,?)", (file_id, origin))

    def drop_origin(self, file_id, origin):
        self._run("DELETE FROM origins WHERE file_id=? AND origin=?", (file_id, origin))

    def removed(self) -> dict[str, dict]:
        return {r["id"]: dict(r) for r in self._run("SELECT * FROM removed ORDER BY name")}

    def add_removed(self, file: dict):
        row = (file["id"], file["name"], file["folder"], file["mime"])
        self._run("INSERT OR REPLACE INTO removed VALUES (?,?,?,?)", row)

    def drop_removed(self, file_id):
        self._run("DELETE FROM removed WHERE id=?", (file_id,))

    # what is known about each image
    def images(self) -> dict[str, dict]:
        return {r["id"]: json.loads(r["about"]) for r in self._run("SELECT * FROM images")}

    def save_image(self, file_id, about: dict):
        self._run("INSERT OR REPLACE INTO images VALUES (?,?)", (file_id, json.dumps(about)))

    def delete_image(self, file_id):
        self._run("DELETE FROM images WHERE id=?", (file_id,))

    # what is known about each video
    def videos(self) -> dict[str, dict]:
        return {r["id"]: json.loads(r["about"]) for r in self._run("SELECT * FROM videos")}

    def save_video(self, file_id, about: dict):
        self._run("INSERT OR REPLACE INTO videos VALUES (?,?)", (file_id, json.dumps(about)))

    def delete_video(self, file_id):
        self._run("DELETE FROM videos WHERE id=?", (file_id,))

    def redo_files(self):
        self._run("UPDATE files SET fingerprint=''")

    # embedding cache
    def get_vectors(self, keys: list[str]) -> dict[str, np.ndarray]:
        found = {}
        for i in range(0, len(keys), 500):
            part = keys[i : i + 500]
            marks = ",".join("?" * len(part))
            for r in self._run(f"SELECT * FROM embeddings WHERE key IN ({marks})", part):
                found[r["key"]] = np.frombuffer(r["vector"], dtype="float32")
        return found

    def save_vectors(self, vectors: dict[str, np.ndarray]):
        with self._lock, self._db:
            self._db.executemany(
                "INSERT OR REPLACE INTO embeddings VALUES (?,?)",
                [(k, v.astype("float32").tobytes()) for k, v in vectors.items()],
            )

    # small values
    def get(self, key, default=""):
        rows = self._run("SELECT value FROM meta WHERE key=?", (key,))
        return rows[0]["value"] if rows else default

    def set(self, key, value):
        self._run("INSERT OR REPLACE INTO meta VALUES (?,?)", (key, str(value)))

    def get_json(self, key, default=None):
        value = self.get(key)
        return json.loads(value) if value else default

    def set_json(self, key, value):
        self.set(key, json.dumps(value))
