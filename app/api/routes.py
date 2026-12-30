"""The endpoints. They only translate between HTTP and the services."""

import secrets
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from fastapi.responses import FileResponse

from ..llm.answerer import image_url, video_url
from ..processing.extract import SUPPORTED
from ..processing.images import IMAGE_TYPES
from ..processing.videos import VIDEO_TYPES
from ..search.base import Filters
from ..services import Services
from .schemas import (
    AskRequest,
    AskResponse,
    DocumentInfo,
    DocumentText,
    DriveConfig,
    ImageResult,
    ImageSearch,
    PickedItem,
    PickedSync,
    RemovedFile,
    SyncJob,
)

router = APIRouter()


def services(request: Request) -> Services:
    return request.app.state.services


App = Annotated[Services, Depends(services)]


def may_see_restricted(app: App, x_access_key: Annotated[str, Header()] = "") -> bool:
    key = app.settings.restricted_access_key
    return bool(key) and secrets.compare_digest(key.encode(), x_access_key.encode())


Restricted = Annotated[bool, Depends(may_see_restricted)]


@router.get("/", include_in_schema=False)
def chat_page():
    return FileResponse(Path(__file__).parent / "index.html", headers={"Cache-Control": "no-cache"})


@router.post("/sync-drive", response_model=SyncJob, status_code=202)
def sync_drive(app: App, response: Response, wait: bool = False):
    """Starts a sync in the background. With `wait=true` it answers when the sync is done."""
    job = app.jobs.start()
    if wait:
        app.jobs.wait()
        response.status_code = 200 if job["status"] == "completed" else 502
    return job


@router.get("/sync-drive/latest", response_model=SyncJob | None)
def latest_sync(app: App):
    """The running sync, or the last one, with its numbers. Null before the first sync."""
    return app.jobs.latest() or app.state.get_json("last_sync")


@router.get("/sync-drive/{job_id}", response_model=SyncJob)
def sync_status(job_id: str, app: App):
    job = app.jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Unknown sync job")
    return job


@router.post("/ask", response_model=AskResponse)
def ask(body: AskRequest, app: App, restricted: Restricted):
    filters = Filters(allow_restricted=restricted, **body.filters.model_dump())
    return app.answerer.ask(body.query, filters, body.top_k or app.settings.top_k)


@router.post("/search-images", response_model=list[ImageResult])
def search_images(body: ImageSearch, app: App, restricted: Restricted):
    """Finds images by what they show or by the text in them. Best match first."""
    filters = Filters(allow_restricted=restricted, **body.filters.model_dump())
    about = app.state.images()
    return [
        {
            "file_id": h.data["doc_id"],
            "file_name": h.data["file_name"],
            "source": h.data["source"],
            "folder": h.data["folder"],
            "link": h.data["link"],
            "image_url": image_url(h.data["doc_id"]),
            "about": about[h.data["doc_id"]],
        }
        for h in app.retriever.search_images(body.query, filters, body.limit)
        if h.data["doc_id"] in about
    ]


@router.get("/images/{file_id}", response_class=FileResponse)
def image(file_id: str, app: App, restricted: Restricted):
    """A JPEG preview of a synced image, or a frame of a synced video."""
    file = app.state.files().get(file_id)
    path = (app.images.preview(file_id) or app.videos.poster(file_id)) if file else None
    if not path or (app.is_restricted(file["folder"]) and not restricted):
        raise HTTPException(404, "Unknown image")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, no-cache"})


@router.get("/videos/{file_id}", response_class=FileResponse)
def video(file_id: str, app: App, restricted: Restricted):
    """The synced video. Browsers ask for parts of it, so they can jump to any second."""
    file = app.state.files().get(file_id)
    path = app.videos.video(file_id) if file and file["mime"] in VIDEO_TYPES else None
    if not path or (app.is_restricted(file["folder"]) and not restricted):
        raise HTTPException(404, "Unknown video")
    # QuickTime files are nearly always playable as MP4, but browsers refuse the other name
    mime = "video/mp4" if file["mime"] in ("video/quicktime", "video/x-m4v") else file["mime"]
    return FileResponse(path, media_type=mime, headers={"Cache-Control": "private, no-cache"})


@router.get("/drive/config", response_model=DriveConfig)
def drive_config(app: App):
    s = app.settings
    return {
        "picker_ready": bool(s.google_client_id and s.google_api_key),
        "client_id": s.google_client_id,
        "api_key": s.google_api_key,
        "app_id": s.app_id,
        "folder_sync": bool(s.local_folder if s.source == "local" else s.gdrive_folder_id),
        "mime_types": sorted(SUPPORTED | IMAGE_TYPES | VIDEO_TYPES),
    }


@router.get("/drive/selection", response_model=list[PickedItem])
def drive_selection(app: App):
    """The files and folders of the last picker sync."""
    return app.state.get_json("picked", [])


@router.post("/drive/sync", response_model=SyncJob, status_code=202)
def sync_picked(body: PickedSync, app: App, x_drive_token: Annotated[str, Header()] = ""):
    """Syncs exactly these files and folders, with the Google sign-in of the person who chose
    them. Files that were chosen before and are not in the list any more are removed."""
    if body.file_ids and not x_drive_token:
        raise HTTPException(401, "Connect Google Drive first")
    return app.jobs.start(lambda progress: app.sync_picked(body.file_ids, x_drive_token, progress))


@router.get("/documents", response_model=list[DocumentInfo])
def documents(app: App, restricted: Restricted):
    """Every synced file, with the reason if it could not be used."""
    images, videos = app.state.images(), app.state.videos()
    begins = app.indexes.text.beginnings()
    return [
        {
            **f,
            "begins": begins.get(f["id"], "")[:420],
            "archived": app.is_archived(f["folder"]),
            "doc_id": f["id"],
            "file_name": f["name"],
            "image": images.get(f["id"]),
            "image_url": image_url(f["id"])
            if f["id"] in images or (f["id"] in videos and app.videos.poster(f["id"]))
            else "",
            "video": videos.get(f["id"]),
            "video_url": video_url(f["id"]) if f["id"] in videos else "",
        }
        for f in app.state.files().values()
        if restricted or not app.is_restricted(f["folder"])
    ]


@router.get("/documents/removed", response_model=list[RemovedFile])
def removed_documents(app: App, restricted: Restricted):
    """The files that were taken out by hand and can be put back."""
    return [f for f in app.state.removed().values() if restricted or not app.is_restricted(f["folder"])]


@router.get("/documents/text", response_model=list[DocumentText])
def document_texts(app: App, restricted: Restricted, include_archived: bool = False):
    """The text of every file that can be used, for tools such as n8n that make their own chunks."""
    files = {}
    filters = Filters(allow_restricted=restricted, include_archived=include_archived)
    for h in app.retriever.everything(filters):
        file = files.setdefault(h.data["doc_id"], {**h.data, "texts": []})
        file["texts"].append(h.data["chunk_text"])
    return [{**f, "text": "\n\n".join(f["texts"])} for f in files.values()]


@router.delete("/documents/{file_id}", status_code=204)
def remove_document(file_id: str, app: App, restricted: Restricted):
    """Takes a file out of the app. It stays in Google Drive, and syncs leave it out from now on."""
    file = app.state.files().get(file_id)
    if not file or (app.is_restricted(file["folder"]) and not restricted):
        raise HTTPException(404, "Unknown file")
    _no_sync_running(app)
    app.remove(file)


@router.post("/documents/{file_id}/restore", status_code=204)
def restore_document(file_id: str, app: App, restricted: Restricted):
    """Lets the next sync bring a removed file back."""
    file = app.state.removed().get(file_id)
    if not file or (app.is_restricted(file["folder"]) and not restricted):
        raise HTTPException(404, "Unknown file")
    _no_sync_running(app)
    app.state.drop_removed(file_id)


def _no_sync_running(app: Services):
    if (app.jobs.latest() or {}).get("status") == "running":
        raise HTTPException(409, "A sync is running. Try again when it is done.")


@router.get("/health")
def health():
    return {"status": "ok"}
