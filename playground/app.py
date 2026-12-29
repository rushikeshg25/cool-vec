"""Local interactive demo independent of service settings and credentials."""
from http.client import HTTPException as ProviderError
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .corpus import WORLDS
from .flavors import Comparison, Taste, compare, rank, winners
from .providers import options, provider
from .search import Request as Search, explore

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])


@app.get("/worlds")
def worlds():
    """Only advertise labels, never endpoint or key configuration."""
    return {"modes": options(), "worlds": [
        {"name": name, "group": group, "text": text} for name, group, text in WORLDS]}


def same_origin(request: Request):
    """Reject cross-origin requests before running a search."""
    if (request.headers.get("x-orbit") != "1" or
            request.headers.get("origin", str(request.base_url).rstrip("/"))
            != str(request.base_url).rstrip("/")):
        raise HTTPException(403)


@app.post("/flavors", dependencies=[Depends(same_origin)])
def matches(payload: Taste):
    """Rank the menu from the four visible preferences."""
    return rank(payload)


@app.post("/winners", dependencies=[Depends(same_origin)])
def scorecard(payload: Taste):
    """Compare the winning dishes for one query."""
    return winners(payload)


@app.post("/compare", dependencies=[Depends(same_origin)])
def comparison(payload: Comparison):
    """Run the exact scan and HNSW for one scoring rule."""
    return compare(payload)


@app.post("/explore", dependencies=[Depends(same_origin)])
def search(payload: Search, mode: str = "Offline"):
    """Run the original text playground with the selected provider."""
    try:
        return explore(payload, provider(mode))
    except (ValueError, OSError, KeyError, TypeError, ProviderError, OverflowError):
        raise HTTPException(422, "Check the text and embedding settings.") from None


app.mount("/", StaticFiles(directory=Path(__file__).parent / "static", html=True))
