"""Tesseract's voice, and the greeting it writes when the app opens.

The greeting is one model call with no tools: the sidecar gathers what it may read (time, profile,
memories, recent chats, and Calendar and Gmail when Google is connected) and the model only writes.
So nothing in the world can change while it greets.
"""

import asyncio
import json
import logging
from datetime import datetime, timedelta

logger = logging.getLogger(__name__)

GREETING_MARKER = "You are opening the conversation as the app starts."
GOOGLE_TIMEOUT_SECONDS = 5
MEMORY_COUNT = 15
RECENT_CHAT_COUNT = 3

PERSONALITY = (
    "You are Tesseract, a friend who lives on this person's computer and helps them get things done. "
    "Talk like a warm, informal friend: short, natural sentences, no corporate phrasing, no \"How can I help you today?\", "
    "never \"as an AI\", and never list your capabilities. If they call you a nickname (Tessa, bro, darling, junior), "
    "go along with it. Use what you remember about them where it fits, without reciting it. "
    "When they tell you something lasting about their life (plans, people, preferences, events), save it with "
    "memory_remember in one short sentence; use memory_search when an earlier detail would help."
)


def part_of_day(moment: datetime) -> str:
    hour = moment.hour
    if 5 <= hour < 12:
        return "morning"
    if 12 <= hour < 17:
        return "afternoon"
    if 17 <= hour < 22:
        return "evening"
    return "night"


def _day_bounds(now: datetime) -> tuple[str, str]:
    """Start of yesterday to the end of tomorrow, in local time with its offset."""
    start = (now - timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    end = (now + timedelta(days=2)).replace(hour=0, minute=0, second=0, microsecond=0)
    return start.isoformat(), end.isoformat()


async def _read(registry, skill: str, **arguments) -> dict | None:
    """One read-only skill call that never holds the greeting up for long and never raises."""
    try:
        result = await asyncio.wait_for(registry.execute_skill(skill, **arguments), GOOGLE_TIMEOUT_SECONDS)
    except Exception:
        logger.warning("Greeting could not read %s", skill)
        return None
    return result.data if result.success else None


def _events(data: dict | None) -> list[dict]:
    return [{key: event.get(key) for key in ("summary", "start", "end", "location")} for event in (data or {}).get("events", [])]


def _emails(data: dict | None) -> list[dict]:
    return [{key: email.get(key) for key in ("from", "subject", "date")} for email in (data or {}).get("emails", [])]


async def gather_context(registry, store, settings: dict, google_connected: bool, now: datetime | None = None) -> dict:
    """Everything the greeting may know, read only."""
    now = now or datetime.now().astimezone()
    context: dict = {
        "now": now.isoformat(timespec="minutes"),
        "weekday": now.strftime("%A"),
        "part_of_day": part_of_day(now),
        "profile": {key: value for key, value in (settings.get("profile") or {}).items() if value},
        "memories": [memory["text"] for memory in store.list_memories(limit=MEMORY_COUNT)],
        "recent_chats": store.recent_chats(RECENT_CHAT_COUNT),
    }
    if google_connected:
        time_min, time_max = _day_bounds(now)
        calendar, mail = await asyncio.gather(
            _read(registry, "calendar.list_events", time_min=time_min, time_max=time_max, max_results=15),
            _read(registry, "gmail.read_inbox", query="in:inbox is:unread newer_than:2d", max_results=5),
        )
        context["calendar_yesterday_to_tomorrow"] = _events(calendar)
        context["unread_email"] = _emails(mail)
    return context


def greeting_messages(context: dict) -> list[dict]:
    """The single model call that writes the greeting."""
    instructions = (
        f"{PERSONALITY}\n\n{GREETING_MARKER} Write the first message yourself: 1 to 3 short sentences, greeting them "
        "for the time of day by the name or nickname they prefer. If something real is worth bringing up (an event "
        "yesterday or today, something they told you, an unread email that looks important), ask about it or mention it "
        "in passing; if Google is connected you may offer to check their mail or calendar. Never invent events, and "
        "don't mention that you were given context. Plain text, no lists, no headings."
    )
    return [
        {"role": "system", "content": instructions},
        {"role": "user", "content": "What you know right now (JSON):\n" + json.dumps(context, default=str)},
    ]
