"""Proactive check-ins: Tesseract speaks up when your day changes, without being asked.

Every few minutes, while Google is connected, it reads (never changes) your calendar and inbox
and leaves short notices for the app to show: a meeting that moved or was cancelled, one about
to start, and important mail that has waited more than a day. No model is called, so this costs
nothing and sends nothing anywhere.
"""

import asyncio
import json
import logging
import os
import time
from datetime import datetime, timedelta
from email.utils import parseaddr

from settings_store import write_json_atomic

logger = logging.getLogger(__name__)

INTERVAL_SECONDS = 300
REMIND_MINUTES = 10
KEEP_NOTICES = 50
WAITING_MAIL_QUERY = "in:inbox is:unread is:important older_than:1d newer_than:4d"
READ_TIMEOUT = 20


def state_path() -> str:
    return os.path.join(os.path.expanduser("~"), ".tesseract", "checkins.json")


def _when(start: str) -> datetime | None:
    """A timed event's start; all-day events (a bare date) get no reminder."""
    if not start or "T" not in start:
        return None
    try:
        return datetime.fromisoformat(start.replace("Z", "+00:00")).astimezone()
    except ValueError:
        return None


def _clock(moment: datetime) -> str:
    return moment.strftime("%H:%M")


def _sender(raw: str) -> str:
    name, address = parseaddr(raw or "")
    return name or address or "Someone"


class CheckIns:
    def __init__(self):
        self.notices: list[dict] = []
        self._next_id = time.time_ns() // 1_000_000  # milliseconds: ids keep rising across restarts, so the app misses none
        state = self._load()
        self.events: dict | None = state.get("events")  # None until the first look, so nothing "moved" at startup
        self.reminded: list[str] = state.get("reminded", [])
        self.mail_seen: list[str] = state.get("mail_seen", [])

    def _load(self) -> dict:
        try:
            with open(state_path(), encoding="utf-8") as file:
                loaded = json.load(file)
            return loaded if isinstance(loaded, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self) -> None:
        try:
            write_json_atomic(state_path(), {"events": self.events, "reminded": self.reminded[-200:],
                                             "mail_seen": self.mail_seen[-200:]})
        except OSError:
            logger.warning("Could not save the check-in state")

    def _notify(self, kind: str, text: str) -> None:
        self.notices.append({"id": self._next_id, "kind": kind, "text": text, "at": time.time()})
        self._next_id += 1
        del self.notices[:-KEEP_NOTICES]

    def since(self, after: int) -> list[dict]:
        return [notice for notice in self.notices if notice["id"] > after]

    def on_calendar(self, events: list[dict], now: datetime) -> None:
        current = {e["id"]: {"summary": e.get("summary") or "(No title)", "start": e.get("start", "")}
                   for e in events if e.get("id")}
        if self.events is not None:
            for event_id, before in self.events.items():
                start = _when(before["start"])
                if start is None or start <= now:
                    continue  # all-day, or already over: leaving the window isn't news
                after = current.get(event_id)
                if after is None:
                    self._notify("calendar", f"“{before['summary']}” at {_clock(start)} was cancelled.")
                elif after["start"] != before["start"] and _when(after["start"]):
                    moved = _when(after["start"])
                    day = "" if moved.date() == start.date() else f" on {moved.strftime('%A')}"
                    self._notify("calendar", f"“{after['summary']}” moved from {_clock(start)} to {_clock(moved)}{day}.")
        for event_id, event in current.items():
            start = _when(event["start"])
            key = f"{event_id}@{event['start']}"
            if start and timedelta(0) < start - now <= timedelta(minutes=REMIND_MINUTES) and key not in self.reminded:
                minutes = max(1, round((start - now).total_seconds() / 60))
                self._notify("reminder", f"“{event['summary']}” starts in {minutes} minute{'s' if minutes != 1 else ''}.")
                self.reminded.append(key)
        self.events = current

    def on_mail(self, emails: list[dict]) -> None:
        for email in emails:
            if not email.get("id") or email["id"] in self.mail_seen:
                continue
            self.mail_seen.append(email["id"])
            subject = email.get("subject") or "(no subject)"
            self._notify("mail", f"{_sender(email.get('from', ''))}’s email “{subject}” has been waiting over a day.")

    async def check(self, registry, now: datetime | None = None) -> None:
        """One look at the calendar and inbox; a failed read just skips that part."""
        now = now or datetime.now().astimezone()

        async def read(skill: str, **arguments) -> dict | None:
            try:
                result = await asyncio.wait_for(registry.execute_skill(skill, **arguments), READ_TIMEOUT)
            except Exception:
                logger.warning("Check-in could not read %s", skill)
                return None
            return result.data if result.success else None

        calendar, mail = await asyncio.gather(
            read("calendar.list_events", time_min=now.isoformat(), time_max=(now + timedelta(days=2)).isoformat(), max_results=50),
            read("gmail.read_inbox", query=WAITING_MAIL_QUERY, max_results=5),
        )
        if calendar is not None:
            self.on_calendar(calendar.get("events", []), now)
        if mail is not None:
            self.on_mail(mail.get("emails", []))
        self._save()


_checkins: CheckIns | None = None


def get_checkins() -> CheckIns:
    global _checkins
    if _checkins is None:
        _checkins = CheckIns()
    return _checkins


async def run_checkins(registry, enabled, connected) -> None:
    """The background loop; `enabled` and `connected` are read each round so Settings apply without a restart."""
    while True:
        try:
            if enabled() and await asyncio.to_thread(connected):  # may refresh the Google token over the network
                await get_checkins().check(registry)
        except Exception:
            logger.exception("Check-in failed")
        await asyncio.sleep(INTERVAL_SECONDS)
