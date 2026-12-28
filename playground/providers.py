"""Explicit server-side embedding options. No URL or credentials from the browser."""
from http.client import HTTPConnection, HTTPSConnection
import json
import os

from .corpus import encode


def options():
    """Enable providers only when configured by the local operator."""
    modes = ["Offline"]
    if os.getenv("ORBIT_API_KEY"):
        modes.append("OpenAI")
    if os.getenv("ORBIT_PROXY_PORT") and os.getenv("ORBIT_PROXY_MODEL"):
        modes.append("Local proxy")
    return modes


def provider(mode):
    """Send one bounded batch. http.client never follows redirects or env proxies."""
    if mode not in options():
        raise ValueError("Provider unavailable")
    if mode == "Offline":
        return encode

    def embed(texts):
        if mode == "Local proxy":
            port = int(os.environ["ORBIT_PROXY_PORT"])
            if not 0 < port < 65536:
                raise ValueError("Invalid port")
            client = HTTPConnection("127.0.0.1", port, timeout=15)
            key = os.getenv("ORBIT_PROXY_KEY")
            model = os.environ["ORBIT_PROXY_MODEL"]
        else:
            client = HTTPSConnection("api.openai.com", timeout=15)
            key = os.environ["ORBIT_API_KEY"]
            model = "text-embedding-3-small"
        headers = {"Content-Type": "application/json"}
        if key:
            headers["Authorization"] = f"Bearer {key}"
        try:
            body = json.dumps({"model": model, "input": texts, "encoding_format": "float"})
            client.request("POST", "/v1/embeddings", body, headers)
            response = client.getresponse()
            if response.status != 200:
                raise ValueError("Embedding request failed")
            rows = json.loads(response.read(12_000_000))["data"]
            ordered = sorted(rows, key=lambda item: item["index"])
            if [row["index"] for row in ordered] != list(range(len(texts))):
                raise ValueError("Incomplete response")
            return [row["embedding"] for row in ordered]
        finally:
            client.close()
    return embed
