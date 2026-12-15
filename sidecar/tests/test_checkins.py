"""Proactive check-ins: what changes in the calendar and inbox become notices, and only once."""

import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from checkins import CheckIns
from skills.skill_base import SkillResult
from tests.secret_doubles import PrivateHome

NOW = datetime(2026, 12, 14, 9, 0, tzinfo=timezone.utc)


def event(event_id, summary, minutes_from_now):
    return {"id": event_id, "summary": summary, "start": (NOW + timedelta(minutes=minutes_from_now)).isoformat()}


class FakeRegistry:
    def __init__(self):
        self.events, self.emails, self.fail = [], [], False

    async def execute_skill(self, name, **arguments):
        if self.fail:
            raise TimeoutError
        if name == "calendar.list_events":
            return SkillResult.success({"events": self.events})
        return SkillResult.success({"emails": self.emails})


class CheckInTests(PrivateHome, unittest.IsolatedAsyncioTestCase):
    async def test_moves_cancellations_reminders_and_mail(self):
        Path(self.home.name, ".tesseract").mkdir()
        registry = FakeRegistry()
        registry.events = [event("a", "Design review", 180), event("b", "Lunch", 240), {"id": "c", "summary": "Holiday", "start": "2026-12-15"}]
        checkins = CheckIns()
        await checkins.check(registry, NOW)
        self.assertEqual(checkins.since(0), [])  # the first look only learns the day

        registry.events = [event("a", "Design review", 240), event("d", "Standup", 8)]
        registry.emails = [{"id": "m1", "from": "Priya Shah <priya@example.com>", "subject": "Q3 plan"}]
        await checkins.check(registry, NOW)
        texts = [notice["text"] for notice in checkins.since(0)]
        self.assertIn("“Design review” moved from 12:00 to 13:00.".replace("12:00", checkins_clock(180)).replace("13:00", checkins_clock(240)), texts)
        self.assertTrue(any("Lunch" in t and "cancelled" in t for t in texts))
        self.assertIn("“Standup” starts in 8 minutes.", texts)
        self.assertIn("Priya Shah’s email “Q3 plan” has been waiting over a day.", texts)
        self.assertFalse(any("Holiday" in t for t in texts))

        last = checkins.since(0)[-1]["id"]
        await checkins.check(registry, NOW + timedelta(minutes=1))
        self.assertEqual(checkins.since(last), [])  # nothing said twice

        restarted = CheckIns()  # what was already said survives a restart
        registry.fail = True
        await restarted.check(registry, NOW)
        registry.fail = False
        await restarted.check(registry, NOW + timedelta(minutes=2))
        self.assertEqual(restarted.since(0), [])

    async def test_meetings_that_just_ended_are_not_cancellations(self):
        checkins = CheckIns()
        checkins.on_calendar([event("a", "Call", 5)], NOW)
        checkins.on_calendar([], NOW + timedelta(minutes=30))
        self.assertFalse(any("cancelled" in n["text"] for n in checkins.since(0)))

    async def test_notice_ids_keep_rising_after_a_restart(self):
        import asyncio

        before = CheckIns()
        before.on_mail([{"id": "m1", "subject": "Old"}])
        seen = before.since(0)[-1]["id"]  # what the app last saw before the sidecar restarted
        await asyncio.sleep(0.05)  # a restart takes far longer; Windows clocks tick every ~15 ms
        after = CheckIns()
        after.on_mail([{"id": "m2", "subject": "New"}])
        self.assertEqual([n["text"] for n in after.since(seen)], ["Someone’s email “New” has been waiting over a day."])

    async def test_the_google_check_runs_off_the_event_loop(self):
        import asyncio
        import threading

        from checkins import run_checkins

        threads = []
        loop = asyncio.create_task(run_checkins(None, lambda: True, lambda: threads.append(threading.current_thread())))
        await asyncio.sleep(0.1)
        loop.cancel()
        self.assertTrue(threads)
        self.assertIsNot(threads[0], threading.current_thread())  # a slow token refresh can't freeze chat or voice


def checkins_clock(minutes):
    return (NOW + timedelta(minutes=minutes)).astimezone().strftime("%H:%M")
