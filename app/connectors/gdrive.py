"""Google Drive, read-only, through a service account that the folder is shared with."""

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
                if last_try or not busy:
                    raise ConnectorError(f"Google Drive error {response.status_code}: {reason}")
            time.sleep(self.retry_wait * 2**attempt)

    def list_files(self) -> list[RemoteFile]:
        root = self._get(f"{API}/{self.folder_id}", {"fields": "mimeType,trashed"}).json()
        # A trashed or wrong folder must not look like "every file was deleted"
        if root.get("mimeType") != FOLDER or root.get("trashed"):
            raise ConnectorError("GDRIVE_FOLDER_ID is not an active folder")

        files, seen = {}, {self.folder_id}
        todo = [(self.folder_id, "")]
        while todo:
            folder_id, path = todo.pop()
            for item in self._children(folder_id):
                if item["mimeType"] == FOLDER:
                    if item["id"] not in seen:
                        seen.add(item["id"])
                        todo.append((item["id"], f"{path}/{item['name']}".lstrip("/")))
                    continue
                files[item["id"]] = RemoteFile(
                    id=item["id"],
                    name=item["name"],
                    folder=path,
                    mime=item["mimeType"],
                    # Google Docs have no checksum
                    fingerprint=item.get("md5Checksum") or item["modifiedTime"],
                    modified=item["modifiedTime"],
                    size=int(item.get("size", 0)),
                    link=item.get("webViewLink", ""),
                )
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


def _reason(response) -> str:
    try:
        error = response.json()["error"]
        return error["errors"][0]["reason"] if error.get("errors") else error["message"]
    except (ValueError, KeyError, TypeError, IndexError):
        return "unknown"
