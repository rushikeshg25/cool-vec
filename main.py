"""Main entry point for the Slate Vec DB FastAPI application."""
import asyncio
import errno
import os
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from vec_db.models import Dataset
from vec_db.storage.vec_db import CapacityError
from vec_db.database import db
from vec_db.embeddings import configured_embedder
from api.routers import binary, user, vec
from api.service_store import service_store, storage_settings

# Embedder setup
embedder = configured_embedder()

@asynccontextmanager
async def lifespan(application: FastAPI):
    """Check the metadata binding before opening the writer."""
    with service_store(db.engine, os.getenv("VEC_DB_PATH", "./data"),
                       embedder.identity, **storage_settings()) as store:
        application.state.vec_db = store
        application.state.probe = None
        yield
        if not store.closed:
            store.checkpoint()

app = FastAPI(title="Slate Vec DB", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Make vec_db and embedder available to routes via app.state
app.state.embedder = embedder

app.include_router(user.router)
app.include_router(binary.router)
app.include_router(vec.router)

READY_TIMEOUT = 1.0


def check_metadata():
    """Use a separate short-lived session outside the event loop."""
    try:
        with db.SessionFactory() as session:  # pylint: disable=not-callable
            return session.query(Dataset.dataset_id).scalar() == app.state.vec_db.wal.binding["id"]
    except (SQLAlchemyError, OSError):
        return False


@app.get("/ready")
async def ready():
    """Share one outstanding SQL probe, including after a caller times out."""
    store = app.state.vec_db
    if not store.closed and store.owner == os.getpid():
        probe = app.state.probe
        if probe is None or probe.done():
            probe = app.state.probe = asyncio.create_task(asyncio.to_thread(check_metadata))
        try:
            if await asyncio.wait_for(asyncio.shield(probe), READY_TIMEOUT) and not store.closed:
                return {"ready": True}
        except TimeoutError:
            pass
    return JSONResponse({"ready": False}, status_code=503)


@app.exception_handler(CapacityError)
async def full_store(_request, _error):
    """Capacity checks run before the WAL commit."""
    return JSONResponse(
        {"detail": "Vector capacity exhausted. Back up and restart with VEC_DB_GROW=true"},
        status_code=507)


@app.exception_handler(OSError)
@app.exception_handler(SQLAlchemyError)
async def storage_failure(_request, error):
    """A failed acknowledgement does not establish whether a write committed."""
    full = isinstance(error, OSError) and error.errno == errno.ENOSPC
    message = "Disk full" if full else "Storage unavailable"
    return JSONResponse({"detail": message + ". Write outcome uncertain"},
                        status_code=507 if full else 503)
