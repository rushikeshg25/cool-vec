"""Main entry point for the Cool Vec FastAPI application."""
import os
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from vec_db.database import db
from vec_db import init_db, VecDB
from vec_db.embeddings import configured_embedder
from api.routers import user, vec

# Embedder setup
embedder = configured_embedder()

# Vector DB instance
vec_db = VecDB(
    db_path=os.getenv("VEC_DB_PATH", "./data"),
    dim=3072,
    capacity=100_000,
    identity=embedder.identity,
)

@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Manage application lifespan: initialize DB on startup, close VecDB on shutdown."""
    try:
        init_db()
        with db.SessionFactory() as session:  # pylint: disable=not-callable
            vec.reconcile(session, vec_db)
        yield
        vec_db.checkpoint()
    finally:
        vec_db.close()

app = FastAPI(title="Cool Vec", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Make vec_db and embedder available to routes via app.state
app.state.vec_db = vec_db
app.state.embedder = embedder

app.include_router(user.router)
app.include_router(vec.router)
