"""Minimal Upstash Redis REST client (pipeline endpoint only) over httpx."""
import os
from typing import Any, List, Optional

import httpx


class UpstashRest:
    def __init__(self, url: str, token: str, client: Optional[httpx.Client] = None):
        self.url = url.rstrip("/")
        self._client = client or httpx.Client(
            headers={"Authorization": f"Bearer {token}"}, timeout=5
        )

    def pipeline(self, commands: List[List[Any]]) -> List[Any]:
        response = self._client.post(f"{self.url}/pipeline", json=commands)
        response.raise_for_status()
        results = response.json()
        for item in results:
            if "error" in item:
                raise RuntimeError("Upstash command failed")
        return [item.get("result") for item in results]


def upstash_from_env() -> Optional[UpstashRest]:
    url = os.getenv("UPSTASH_REDIS_REST_URL")
    token = os.getenv("UPSTASH_REDIS_REST_TOKEN")
    if url and token:
        return UpstashRest(url, token)
    return None
