"""The FastAPI application. Start it with: uvicorn app.main:app"""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from opensearchpy.exceptions import OpenSearchException

from .api.routes import router
from .config import get_settings
from .connectors.base import ConnectorError
from .embedding.embedder import ModelError
from .pipeline.jobs import Busy
from .services import Services


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not hasattr(app.state, "services"):  # tests put their own here
        app.state.services = Services(get_settings())
    yield


app = FastAPI(
    title="Drive RAG",
    description="Ask questions about the documents and images in Google Drive.",
    lifespan=lifespan,
)
app.include_router(router)
app.mount(
    "/assets", StaticFiles(directory=Path(__file__).parent / "api" / "assets"), name="assets"
)


@app.exception_handler(ModelError)
@app.exception_handler(ConnectorError)
def dependency_down(request, error):
    return JSONResponse({"detail": str(error)}, status_code=503)


@app.exception_handler(OpenSearchException)
def search_down(request, error):
    return JSONResponse({"detail": "The search index is unavailable"}, status_code=503)


@app.exception_handler(Busy)
def sync_running(request, error):
    return JSONResponse({"detail": str(error)}, status_code=409)
