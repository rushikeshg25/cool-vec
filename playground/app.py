"""Local interactive demo independent of service settings and credentials."""
from http.client import HTTPException as ProviderError
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .corpus import WORLDS
from .providers import options, provider
from .search import Request as Search, explore

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])


@app.get("/worlds")
def worlds():
    """Only advertise labels, never endpoint or key configuration."""
    return {"modes": options(), "worlds": [
        {"name": name, "group": group, "text": text} for name, group, text in WORLDS]}


@app.post("/explore")
def search(request: Request, payload: Search, mode: str = "Offline"):
    """Reject cross-origin requests before running any provider."""
    if (request.headers.get("x-orbit") != "1" or
            request.headers.get("origin", str(request.base_url).rstrip("/"))
            != str(request.base_url).rstrip("/")):
        raise HTTPException(403)
    try:
        return explore(payload, provider(mode))
    except (ValueError, OSError, KeyError, TypeError, ProviderError, OverflowError):
        raise HTTPException(422, "Check the text and embedding settings.") from None


app.mount("/", StaticFiles(directory=Path(__file__).parent / "static", html=True))
