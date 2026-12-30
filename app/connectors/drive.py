"""Google Drive, read-only.

* `GoogleDrive`: one folder, through a service account that the folder is shared with.
* `PickedDrive`: the files and folders a person chose in the Google Picker, with their sign-in.
"""

import threading
import time

import google.auth.exceptions
import requests
from google.auth.transport.requests import AuthorizedSession
from google.oauth2 import service_account

from ..processing.extract import GOOGLE_DOC
from .base import ConnectorError, RemoteFile

API = "https://www.googleapis.com/drive/v3/files"
SCOPES = ["https://www.googleapis.com/auth/drive.readonly"]
FOLDER = "application/vnd.google-apps.folder"
FIELDS = "id,name,mimeType,md5Checksum,modifiedTime,size,webViewLink"
PICKED_FIELDS = f"{FIELDS},parents,trashed"
RATE_LIMITS = {"rateLimitExceeded", "userRateLimitExceeded"}


class GoogleDrive:
    def __init__(self, folder_id: str, credentials_file: str = "", session=None, retry_wait=1.0):
        if not folder_id:
            raise ConnectorError("GDRIVE_FOLDER_ID is not set")
        self.folder_id = folder_id
        self.retry_wait = retry_wait
        self._session = session  # tests pass a fake one
        self._local = threading.local()
        if session is None:
            try:
                self._credentials = service_account.Credentials.from_service_account_file(
                    credentials_file, scopes=SCOPES
                )
            except (OSError, ValueError) as e:
                raise ConnectorError(
                    f"Cannot read the service account key at {credentials_file}"
                ) from e

    @property
    def session(self):
        if self._session:
            return self._session
        if not hasattr(self._local, "session"):  # requests sessions are not thread-safe
            self._local.session = AuthorizedSession(self._credentials)
        return self._local.session

    def _get(self, url: str, params: dict):
        params = {"supportsAllDrives": "true", **params}
        for attempt in range(4):
            last_try = attempt == 3
            try:
                response = self.session.get(url, params=params, timeout=60)
            except (requests.RequestException, google.auth.exceptions.GoogleAuthError) as e:
                if last_try:
                    raise ConnectorError(f"Google Drive is unreachable ({type(e).__name__})") from e
            else:
                if response.status_code == 200:
                    return response
                reason = _reason(response)
                busy = response.status_code in (429, 500, 502, 503, 504) or reason in RATE_LIMITS
                if response.status_code == 401:
                    raise ConnectorError("Google sign-in has expired. Connect again, then sync.")
                if last_try or not busy:
                    raise ConnectorError(f"Google Drive error {response.status_code}: {reason}")
            time.sleep(self.retry_wait * 2**attempt)

    def list_files(self) -> list[RemoteFile]:
        root = self._get(f"{API}/{self.folder_id}", {"fields": "mimeType,trashed"}).json()
        # A trashed or wrong folder must not look like "every file was deleted"
        if root.get("mimeType") != FOLDER or root.get("trashed"):
            raise ConnectorError("GDRIVE_FOLDER_ID is not an active folder")

        return self._below([(self.folder_id, "")])

    def _below(self, todo: list[tuple[str, str]]) -> list[RemoteFile]:
        """Every file in these (folder id, path) pairs and in their subfolders, each once."""
        files, seen = {}, {folder_id for folder_id, _ in todo}
        while todo:
            folder_id, path = todo.pop()
            for item in self._children(folder_id):
                if item["mimeType"] == FOLDER:
                    if item["id"] not in seen:
                        seen.add(item["id"])
                        todo.append((item["id"], f"{path}/{item['name']}".lstrip("/")))
                    continue
                files[item["id"]] = _file(item, path)
        return list(files.values())

    def _children(self, folder_id: str):
        params = {
            "q": f"'{folder_id}' in parents and trashed = false",
            "fields": f"nextPageToken,incompleteSearch,files({FIELDS})",
            "pageSize": 1000,
            "includeItemsFromAllDrives": "true",
        }
        while True:
            page = self._get(API, params).json()
            if page.get("incompleteSearch"):
                raise ConnectorError("Google Drive returned an incomplete file list")
            yield from page.get("files", [])
            if not page.get("nextPageToken"):
                return
            params["pageToken"] = page["nextPageToken"]

    def download(self, file: RemoteFile) -> bytes:
        if file.mime == GOOGLE_DOC:
            url, params = f"{API}/{file.id}/export", {"mimeType": "text/markdown"}
        else:
            url, params = f"{API}/{file.id}", {"alt": "media"}
        return self._get(url, params).content


class PickedDrive(GoogleDrive):
    def __init__(self, ids: list[str], token: str = "", session=None, retry_wait=1.0):
        self.ids = list(dict.fromkeys(ids))
        self.retry_wait = retry_wait
        self._session = session
        self._local = threading.local()
        self._token = token  # short-lived, kept in memory only
        self._folders: dict[str, dict] = {}
        self.picked: list[dict] = []  # what was chosen, for showing it again later

    @property
    def session(self):
        if self._session:
            return self._session
        if not hasattr(self._local, "session"):
            self._local.session = requests.Session()
            self._local.session.headers["Authorization"] = f"Bearer {self._token}"
        return self._local.session

    def list_files(self) -> list[RemoteFile]:
        files, folders, picked = {}, [], []
        for file_id in self.ids:
            try:
                item = self._get(f"{API}/{file_id}", {"fields": PICKED_FIELDS}).json()
            except ConnectorError as e:
                if "error 404" not in str(e):
                    raise
                item = {"trashed": True}
            # Could also be the wrong Google account, so never treat it as "delete this file"
            if item.get("trashed"):
                name = item.get("name", f"The file with ID {file_id}")
                raise ConnectorError(
                    f"{name} is not available to this Google account. Remove it from the list, "
                    "or connect the account that can open it."
                )
            path = self._path(item)
            is_folder = item["mimeType"] == FOLDER
            picked.append(
                {"id": item["id"], "name": item["name"], "mime": item["mimeType"], "folder": path,
                 "size": int(item.get("size", 0)), "link": item.get("webViewLink", "")}
            )  # fmt: skip
            if is_folder:
                folders.append((item["id"], f"{path}/{item['name']}".lstrip("/")))
            else:
                files[item["id"]] = _file(item, path)
        self.picked = picked
        # a file can be picked itself and also be inside a picked folder
        return list({**files, **{f.id: f for f in self._below(folders)}}.values())

    def _path(self, item: dict) -> str:
        """The folders above an item, as far as this account can see them. They matter:
        a file picked straight out of "Restricted" must still count as restricted."""
        names = []
        while item.get("parents") and len(names) < 50:
            parent = item["parents"][0]
            if parent not in self._folders:
                try:
                    self._folders[parent] = self._get(
                        f"{API}/{parent}", {"fields": "id,name,parents"}
                    ).json()
                except ConnectorError as e:
                    if "error 404" not in str(e) and "error 403" not in str(e):
                        raise
                    break  # shared with this account without its parent folder
            item = self._folders[parent]
            if item.get("parents"):  # the top level ("My Drive") is not a folder name
                names.insert(0, item["name"])
        return "/".join(names)


def _file(item: dict, folder: str) -> RemoteFile:
    return RemoteFile(
        id=item["id"],
        name=item["name"],
        folder=folder,
        mime=item["mimeType"],
        # Google Docs have no checksum
        fingerprint=item.get("md5Checksum") or item["modifiedTime"],
        modified=item["modifiedTime"],
        size=int(item.get("size", 0)),
        link=item.get("webViewLink", ""),
    )


def _reason(response) -> str:
    try:
        error = response.json()["error"]
        return error["errors"][0]["reason"] if error.get("errors") else error["message"]
    except (ValueError, KeyError, TypeError, IndexError):
        return "unknown"
