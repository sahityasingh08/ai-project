import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from opensearchpy.exceptions import OpenSearchException

from ..config import get_settings
from ..connectors.base import ConnectorError
from ..embedding.ollama import ModelError
from ..search.base import Filters
from ..services import Services
from .schemas import AskRequest, AskResponse, DocumentInfo, SyncJob


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not hasattr(app.state, "services"):  # tests put their own here
        app.state.services = Services(get_settings())
    yield


app = FastAPI(
    title="Drive RAG",
    description="Ask questions about the documents in a Google Drive folder.",
    lifespan=lifespan,
)


@app.exception_handler(ModelError)
@app.exception_handler(ConnectorError)
def dependency_down(request, error):
    return JSONResponse({"detail": str(error)}, status_code=503)


@app.exception_handler(OpenSearchException)
def search_down(request, error):
    return JSONResponse({"detail": "The search index is unavailable"}, status_code=503)


def services(request: Request) -> Services:
    return request.app.state.services


App = Annotated[Services, Depends(services)]


def may_see_restricted(app: App, x_access_key: Annotated[str, Header()] = "") -> bool:
    key = app.settings.restricted_access_key
    return bool(key) and secrets.compare_digest(key.encode(), x_access_key.encode())


Restricted = Annotated[bool, Depends(may_see_restricted)]


@app.get("/", include_in_schema=False)
def chat_page():
    return FileResponse(Path(__file__).parent / "index.html", headers={"Cache-Control": "no-cache"})


@app.post("/sync-drive", response_model=SyncJob, status_code=202)
def sync_drive(app: App, response: Response, wait: bool = False):
    """Starts a sync in the background. With `wait=true` it answers when the sync is done."""
    job = app.jobs.start()
    if wait:
        app.jobs.wait()
        response.status_code = 200 if job["status"] == "completed" else 502
    return job


@app.get("/sync-drive/{job_id}", response_model=SyncJob)
def sync_status(job_id: str, app: App):
    job = app.jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Unknown sync job")
    return job


@app.post("/ask", response_model=AskResponse)
def ask(body: AskRequest, app: App, restricted: Restricted):
    filters = Filters(allow_restricted=restricted, **body.filters.model_dump())
    return app.answerer.ask(body.query, filters, body.top_k or app.settings.top_k)


@app.get("/documents", response_model=list[DocumentInfo])
def documents(app: App, restricted: Restricted):
    """Every file from the last sync, with the reason if it could not be used."""
    return [
        {**f, "doc_id": f["id"], "file_name": f["name"]}
        for f in app.state.files().values()
        if restricted or not app.is_restricted(f["folder"])
    ]


@app.get("/health")
def health():
    return {"status": "ok"}
