import os
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from vec_db import init_db, VecDB, GeminiEmbeddingProvider, SimpleWordEmbedder
from api.routers import user, vec

# Embedder setup
api_key = os.getenv("GOOGLE_API_KEY")
embedder = GeminiEmbeddingProvider() if api_key else SimpleWordEmbedder(dimension=3072)

# Vector DB instance
vec_db = VecDB(
    db_path=os.getenv("VEC_DB_PATH", "./data"),
    dim=3072 if api_key else 3072,
    capacity=100_000,
)

@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield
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
