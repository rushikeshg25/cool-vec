"""Main entry point for the Cool Vec FastAPI application."""
import os
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from vec_db.database import db
from vec_db.embeddings import configured_embedder
from api.routers import user, vec
from api.service_store import service_store

# Embedder setup
embedder = configured_embedder()

@asynccontextmanager
async def lifespan(application: FastAPI):
    """Check the metadata binding before opening the writer."""
    with service_store(db.engine, os.getenv("VEC_DB_PATH", "./data"),
                       embedder.identity) as store:
        application.state.vec_db = store
        yield
        if not store.closed:
            store.checkpoint()

app = FastAPI(title="Cool Vec", lifespan=lifespan)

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
app.include_router(vec.router)
