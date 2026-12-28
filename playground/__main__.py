"""Launch the playground on this computer only."""
import uvicorn

if __name__ == "__main__":
    uvicorn.run("playground.app:app", host="127.0.0.1", port=8787, proxy_headers=False)
