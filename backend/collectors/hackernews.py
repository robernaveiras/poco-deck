from __future__ import annotations

import asyncio
import time
from typing import Any
from urllib.parse import urlparse

import httpx

CACHE_TTL_S = 600.0  # 10 minutes
HN_API = "https://hacker-news.firebaseio.com/v0"
FEEDS = ("top", "best", "show")


def _extract_domain(url: str | None) -> str:
    if not url:
        return "news.ycombinator.com"
    host = (urlparse(url).hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    return host or "news.ycombinator.com"


def _is_safe_http_url(url: str) -> bool:
    p = urlparse(url)
    return p.scheme in ("https", "http") and bool(p.netloc)


class HackerNewsCollector:
    """Fetches Hacker News top/best/show feeds (10-minute cache) with strict URL allowlist."""

    def __init__(self, limit: int = 15) -> None:
        self.limit = limit
        self._client = httpx.AsyncClient(timeout=6.0)
        self._last_fetch = 0.0
        self._safe_urls: dict[int, str] = {}
        self._cached: dict[str, Any] = {
            "available": False,
            "feeds": {"top": [], "best": [], "show": []},
            "updated_at": None,
            "error": None,
        }

    async def close(self) -> None:
        await self._client.aclose()

    def get_safe_url(self, item_id: int) -> str | None:
        """Only allow opening verified URLs present in the cached HN feed."""
        url = self._safe_urls.get(item_id)
        if url and _is_safe_http_url(url):
            return url
        return None

    async def _fetch_item(self, item_id: int) -> dict[str, Any] | None:
        try:
            r = await self._client.get(f"{HN_API}/item/{item_id}.json")
            if r.status_code != 200:
                return None
            raw = r.json()
            if not isinstance(raw, dict) or raw.get("deleted") or raw.get("dead"):
                return None
            title = str(raw.get("title") or "").strip()
            if not title:
                return None
            hn_url = f"https://news.ycombinator.com/item?id={item_id}"
            raw_url = raw.get("url")
            url = str(raw_url).strip() if isinstance(raw_url, str) and _is_safe_http_url(raw_url.strip()) else hn_url
            return {
                "id": int(item_id),
                "title": title[:160],
                "url": url,
                "hn_url": hn_url,
                "domain": _extract_domain(url),
                "score": int(raw.get("score") or 0),
                "comments": int(raw.get("descendants") or 0),
                "by": str(raw.get("by") or ""),
                "time": int(raw.get("time") or 0),
            }
        except Exception:
            return None

    async def _fetch_feed(self, feed_name: str, item_cache: dict[int, dict[str, Any] | None]) -> list[dict[str, Any]]:
        r = await self._client.get(f"{HN_API}/{feed_name}stories.json")
        if r.status_code != 200:
            return []
        ids = r.json()
        if not isinstance(ids, list):
            return []
        target_ids = [int(i) for i in ids[: self.limit] if isinstance(i, int)]
        missing = [i for i in target_ids if i not in item_cache]
        if missing:
            fetched = await asyncio.gather(*(self._fetch_item(i) for i in missing))
            for iid, data in zip(missing, fetched, strict=True):
                item_cache[iid] = data
        return [item_cache[i] for i in target_ids if item_cache.get(i) is not None]  # type: ignore[misc]

    async def collect(self, *, force: bool = False) -> dict[str, Any]:
        now = time.time()
        if not force and self._cached.get("available") and (now - self._last_fetch) < CACHE_TTL_S:
            return self._cached
        if not force and self._last_fetch > 0 and (now - self._last_fetch) < 60.0:
            return self._cached

        self._last_fetch = now
        try:
            item_cache: dict[int, dict[str, Any] | None] = {}
            feeds_out: dict[str, list[dict[str, Any]]] = {}
            for name in FEEDS:
                feeds_out[name] = await self._fetch_feed(name, item_cache)

            safe_map: dict[int, str] = {}
            for items in feeds_out.values():
                for it in items:
                    safe_map[it["id"]] = it["url"]
            self._safe_urls = safe_map

            self._cached = {
                "available": any(feeds_out.values()),
                "feeds": feeds_out,
                "updated_at": now,
                "error": None,
            }
        except Exception as exc:
            self._cached["error"] = type(exc).__name__

        return self._cached
