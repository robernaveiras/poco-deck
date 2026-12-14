from __future__ import annotations

import asyncio
import os
import time
from datetime import date, datetime, time as dt_time, timedelta
from typing import Any

import httpx
import recurring_ical_events
from dotenv import dotenv_values
from icalendar import Calendar

from backend.config import CALENDAR_ICS_URL, ENV_FILE

CACHE_TTL_S = 300.0  # 5 minutes


def parse_calendar_sources(env_map: dict[str, str | None]) -> list[tuple[str | None, str]]:
    """Extract (optional_label, url) pairs from CALENDAR_ICS_URL, CALENDAR_ICS_URLS, and CALENDAR_ICS_URL_*."""
    sources: list[tuple[str | None, str]] = []
    seen_urls: set[str] = set()

    def add_source(label: str | None, raw_url: str) -> None:
        url = raw_url.strip()
        if not url or url in seen_urls:
            return
        seen_urls.add(url)
        clean_label = label.strip() if label and label.strip() else None
        sources.append((clean_label, url))

    # 1. Single default CALENDAR_ICS_URL (may also contain comma-separated entries)
    single = (env_map.get("CALENDAR_ICS_URL") or "").strip()
    if single:
        for part in single.replace("\n", ",").split(","):
            entry = part.strip()
            if not entry:
                continue
            if "|" in entry and not entry.startswith("http"):
                lbl, u = entry.split("|", 1)
                add_source(lbl, u)
            else:
                add_source(None, entry)

    # 2. CALENDAR_ICS_URLS="Personal|https://...,Trabajo|https://..."
    multi = (env_map.get("CALENDAR_ICS_URLS") or "").strip()
    if multi:
        for part in multi.replace("\n", ",").split(","):
            entry = part.strip()
            if not entry:
                continue
            if "|" in entry and not entry.startswith("http"):
                lbl, u = entry.split("|", 1)
                add_source(lbl, u)
            else:
                add_source(None, entry)

    # 3. Named one-per-line entries: CALENDAR_ICS_URL_PERSONAL=..., CALENDAR_ICS_URL_TRABAJO=...
    for key in sorted(env_map.keys()):
        if not key.startswith("CALENDAR_ICS_URL_"):
            continue
        val = (env_map.get(key) or "").strip()
        if not val:
            continue
        suffix = key[len("CALENDAR_ICS_URL_") :].replace("_", " ").strip()
        label = suffix.title() if suffix and not suffix.isdigit() else None
        add_source(label, val)

    return sources


def parse_ics_events(
    ics_bytes: bytes,
    now_local: datetime | None = None,
    *,
    calendar_label: str | None = None,
    calendar_idx: int = 0,
) -> list[dict[str, Any]]:
    """Expand today's and tomorrow's events from an ICS feed in local time."""
    if now_local is None:
        now_local = datetime.now().astimezone()
    local_tz = now_local.tzinfo

    day_start = datetime.combine(now_local.date(), dt_time.min, tzinfo=local_tz)
    range_end = day_start + timedelta(days=2)

    cal = Calendar.from_ical(ics_bytes)
    cal_name = calendar_label or str(cal.get("X-WR-CALNAME") or "").strip()[:32] or None
    raw_events = recurring_ical_events.of(cal).between(day_start, range_end)

    parsed: list[dict[str, Any]] = []
    for ev in raw_events:
        dtstart_prop = ev.get("DTSTART")
        if dtstart_prop is None:
            continue
        start_val = dtstart_prop.dt
        dtend_prop = ev.get("DTEND")
        end_val = dtend_prop.dt if dtend_prop is not None else None

        all_day = isinstance(start_val, date) and not isinstance(start_val, datetime)
        if all_day:
            start_dt = datetime.combine(start_val, dt_time.min, tzinfo=local_tz)
            if isinstance(end_val, date) and not isinstance(end_val, datetime):
                end_dt = datetime.combine(end_val, dt_time.min, tzinfo=local_tz)
            else:
                end_dt = start_dt + timedelta(days=1)
        else:
            start_dt = start_val if start_val.tzinfo else start_val.replace(tzinfo=local_tz)
            start_dt = start_dt.astimezone(local_tz)
            if isinstance(end_val, datetime):
                end_dt = end_val if end_val.tzinfo else end_val.replace(tzinfo=local_tz)
                end_dt = end_dt.astimezone(local_tz)
            else:
                end_dt = start_dt + timedelta(hours=1)

        title = str(ev.get("SUMMARY") or "Sin título").strip()[:120]
        location = str(ev.get("LOCATION") or "").strip()[:80] or None
        uid = f"{calendar_idx}:{ev.get('UID', title)}:{int(start_dt.timestamp())}"

        parsed.append(
            {
                "uid": uid,
                "title": title,
                "location": location,
                "calendar": cal_name,
                "calendar_idx": calendar_idx,
                "all_day": all_day,
                "start_ts": start_dt.timestamp(),
                "end_ts": end_dt.timestamp(),
                "start_label": "Todo el día" if all_day else start_dt.strftime("%H:%M"),
                "end_label": "" if all_day else end_dt.strftime("%H:%M"),
                "date": start_dt.date().isoformat(),
                "is_today": start_dt.date() == now_local.date(),
            }
        )

    parsed.sort(key=lambda e: (not e["all_day"], e["start_ts"]))
    return parsed


class CalendarCollector:
    """Fetches one or multiple private Google Calendar ICS feeds (hot-reloaded from .env)."""

    def __init__(self, ics_url: str | None = None) -> None:
        self._explicit_url = ics_url
        self._client = httpx.AsyncClient(timeout=8.0, follow_redirects=True)
        self._env_mtime: float | None = None
        self._env_sources: list[tuple[str | None, str]] = []
        self._last_fetch = 0.0
        self._events: list[dict[str, Any]] = []
        self._error: str | None = None
        self._updated_at: float | None = None
        self._calendar_count = 0

    async def close(self) -> None:
        await self._client.aclose()

    def _current_sources(self) -> list[tuple[str | None, str]]:
        if self._explicit_url is not None:
            return parse_calendar_sources({"CALENDAR_ICS_URL": self._explicit_url})

        try:
            st = ENV_FILE.stat()
            if self._env_mtime != st.st_mtime:
                vals = dict(dotenv_values(ENV_FILE))
                new_sources = parse_calendar_sources(vals)
                if new_sources != self._env_sources:
                    self._last_fetch = 0.0  # Immediate fetch when .env URLs change
                self._env_sources = new_sources
                self._env_mtime = st.st_mtime
        except OSError:
            pass

        if self._env_sources:
            return self._env_sources

        # Fallback to process environment
        env_subset = {
            k: v
            for k, v in os.environ.items()
            if k in ("CALENDAR_ICS_URL", "CALENDAR_ICS_URLS") or k.startswith("CALENDAR_ICS_URL_")
        }
        if not env_subset and CALENDAR_ICS_URL.strip():
            env_subset["CALENDAR_ICS_URL"] = CALENDAR_ICS_URL
        return parse_calendar_sources(env_subset)

    def _build_snapshot(self, configured: bool) -> dict[str, Any]:
        now = time.time()
        now_local = datetime.now().astimezone()
        today_iso = now_local.date().isoformat()
        tomorrow_iso = (now_local.date() + timedelta(days=1)).isoformat()

        today_events: list[dict[str, Any]] = []
        tomorrow_events: list[dict[str, Any]] = []
        next_event: dict[str, Any] | None = None

        for ev in self._events:
            item = dict(ev)
            item["ongoing"] = (not item["all_day"]) and item["start_ts"] <= now < item["end_ts"]
            item["passed"] = (not item["all_day"]) and item["end_ts"] <= now
            item["minutes_until"] = round((item["start_ts"] - now) / 60.0, 1)

            if item["date"] == today_iso:
                today_events.append(item)
            elif item["date"] == tomorrow_iso:
                tomorrow_events.append(item)

            if next_event is None and not item["all_day"] and item["end_ts"] > now:
                next_event = item

        return {
            "configured": configured,
            "available": configured and self._updated_at is not None,
            "calendar_count": self._calendar_count,
            "events_today": today_events[:12],
            "events_tomorrow": tomorrow_events[:6],
            "next_event": next_event,
            "updated_at": self._updated_at,
            "error": self._error,
        }

    async def _fetch_one(self, idx: int, label: str | None, url: str) -> tuple[list[dict[str, Any]], str | None]:
        try:
            r = await self._client.get(url)
            if r.status_code != 200:
                return [], f"{label or f'Cal {idx + 1}'}: HTTP {r.status_code}"
            events = await asyncio.to_thread(
                parse_ics_events,
                r.content,
                calendar_label=label,
                calendar_idx=idx,
            )
            return events, None
        except Exception as exc:
            return [], f"{label or f'Cal {idx + 1}'}: {type(exc).__name__}"

    async def collect(self, *, force: bool = False) -> dict[str, Any]:
        sources = self._current_sources()
        self._calendar_count = len(sources)
        if not sources:
            self._events = []
            self._error = None
            return self._build_snapshot(configured=False)

        now = time.time()
        if not force and self._updated_at is not None and (now - self._last_fetch) < CACHE_TTL_S:
            return self._build_snapshot(configured=True)
        if not force and self._last_fetch > 0 and (now - self._last_fetch) < 60.0:
            return self._build_snapshot(configured=True)

        self._last_fetch = now
        results = await asyncio.gather(
            *(self._fetch_one(idx, label, url) for idx, (label, url) in enumerate(sources))
        )

        merged: list[dict[str, Any]] = []
        errors: list[str] = []
        successes = 0
        for evs, err in results:
            if err is None:
                successes += 1
                merged.extend(evs)
            else:
                errors.append(err)

        merged.sort(key=lambda e: (not e["all_day"], e["start_ts"]))
        if successes > 0:
            self._events = merged
            self._updated_at = now
        self._error = " · ".join(errors) if errors else None

        return self._build_snapshot(configured=True)
