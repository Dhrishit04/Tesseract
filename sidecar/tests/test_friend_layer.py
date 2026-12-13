"""Phase 4: long-term memory, the friend personality and the launch greeting."""

import asyncio
import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

import chat_store
import server
from chat_store import ChatStore
from llm.greeting import GREETING_MARKER, gather_context, greeting_messages, part_of_day
from llm.openrouter import OpenRouterClient
from skills.memory import MemoryRememberSkill, MemorySearchSkill
from skills.registry import SkillRegistry
from skills.skill_base import SkillResult
from tests.test_chat_endpoints import delta, read_events, sse


def tool_call(name: str, arguments: dict) -> dict:
    return delta(tool_calls=[{"index": 0, "id": "c1", "type": "function",
                              "function": {"name": name, "arguments": json.dumps(arguments)}}])


class MemoryStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = ChatStore(os.path.join(self.tmp.name, "t.db"))

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_add_search_edit_delete_and_clear(self):
        first = self.store.add_memory("  Has an   interview at Acme on Friday ")
        self.store.add_memory("Sister is called Priya")
        self.assertEqual(first["text"], "Has an interview at Acme on Friday")

        self.assertEqual([m["text"] for m in self.store.list_memories("acme interview")], [first["text"]])
        self.assertEqual(self.store.list_memories("acme bank"), [])

        self.assertEqual(self.store.update_memory(first["id"], "Interview moved to Monday")["text"], "Interview moved to Monday")
        self.assertIsNone(self.store.update_memory("missing", "x"))
        self.assertTrue(self.store.delete_memory(first["id"]))
        self.assertFalse(self.store.delete_memory(first["id"]))
        self.assertEqual(self.store.clear_memories(), 1)
        self.assertEqual(self.store.list_memories(), [])

    def test_recently_used_memories_come_first(self):
        old = self.store.add_memory("Likes tea")
        self.store.add_memory("Plays chess")
        self.store.touch_memories([old["id"]])
        self.assertEqual(self.store.list_memories(limit=1)[0]["text"], "Likes tea")

    def test_search_ranks_by_meaning_words_and_follows_edits(self):
        birthday = self.store.add_memory("Sister Priya's birthday is on 4 May")
        self.store.add_memory("Works at Acme as a designer")
        self.assertEqual([m["text"] for m in self.store.search_memories("my sisters birthdays")], [birthday["text"]])
        self.store.update_memory(birthday["id"], "Priya turns 30 in May")
        self.assertEqual(self.store.search_memories("birthday"), [])
        self.assertEqual(len(self.store.search_memories("priya")), 1)
        self.store.delete_memory(birthday["id"])
        self.assertEqual(self.store.search_memories("priya"), [])
        self.assertEqual(len(self.store.search_memories('"" ')), 1)  # nothing to search: the recent ones

    def test_oldest_unused_memory_makes_room(self):
        with patch("chat_store.MAX_MEMORIES", 2):
            first = self.store.add_memory("One")
            self.store.add_memory("Two")
            self.store.touch_memories([first["id"]])
            self.store.add_memory("Three")
        self.assertEqual(sorted(m["text"] for m in self.store.list_memories()), ["One", "Three"])

    def test_memories_saved_before_search_existed_are_found(self):
        import sqlite3

        path = os.path.join(self.tmp.name, "old.db")
        with sqlite3.connect(path) as old:
            old.executescript(chat_store.SCHEMA)
            old.execute("INSERT INTO memories VALUES ('a', 'Allergic to peanuts', '', 1, 1)")
        old.close()
        reopened = ChatStore(path)
        self.assertEqual(len(reopened.search_memories("peanut")), 1)
        reopened.close()

    def test_recent_chats_skip_empty_ones(self):
        empty = self.store.create_chat("m", "Empty")
        chat = self.store.create_chat("m", "Budget")
        self.store.add_message(chat["id"], "user", "Help me plan a budget")
        self.store.add_message(chat["id"], "assistant", "Here is a plan")
        recent = self.store.recent_chats(3)
        self.assertEqual([c["title"] for c in recent], ["Budget"])
        self.assertEqual(recent[0]["asked"], "Help me plan a budget")
        self.assertNotIn(empty["id"], json.dumps(recent))


class GreetingContextTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = ChatStore(os.path.join(self.tmp.name, "t.db"))

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_part_of_day(self):
        self.assertEqual([part_of_day(datetime(2026, 1, 1, h)) for h in (6, 13, 19, 2)],
                         ["morning", "afternoon", "evening", "night"])

    def test_without_google_reads_only_local_things(self):
        class NoCalls:
            async def execute_skill(self, *args, **kwargs):
                raise AssertionError("Google must not be read when it is not connected")

        self.store.add_memory("Has an interview on Friday")
        now = datetime(2026, 3, 2, 8, 30, tzinfo=timezone.utc)
        context = asyncio.run(gather_context(NoCalls(), self.store, {"profile": {"name": "Dhrishit", "about": ""}}, False, now))
        self.assertEqual(context["part_of_day"], "morning")
        self.assertEqual(context["profile"], {"name": "Dhrishit"})
        self.assertEqual(context["memories"], ["Has an interview on Friday"])
        self.assertNotIn("unread_email", context)

    def test_with_google_reads_calendar_and_mail_and_survives_a_failure(self):
        calls = []

        class Google:
            async def execute_skill(self, name, **arguments):
                calls.append((name, arguments))
                if name == "gmail.read_inbox":
                    raise RuntimeError("offline")
                return SkillResult.success({"events": [{"summary": "Interview", "start": "x", "end": "y", "id": "secret"}]})

        now = datetime(2026, 3, 2, 8, 30, tzinfo=timezone.utc)
        context = asyncio.run(gather_context(Google(), self.store, {}, True, now))
        self.assertEqual(context["calendar_yesterday_to_tomorrow"], [{"summary": "Interview", "start": "x", "end": "y", "location": None}])
        self.assertEqual(context["unread_email"], [])
        calendar = dict(calls)["calendar.list_events"]
        self.assertEqual((calendar["time_min"][:10], calendar["time_max"][:10]), ("2026-03-01", "2026-03-04"))

    def test_greeting_prompt_carries_the_voice_and_the_context(self):
        messages = greeting_messages({"profile": {"name": "D"}})
        self.assertIn(GREETING_MARKER, messages[0]["content"])
        self.assertIn("never \"as an AI\"", messages[0]["content"])
        self.assertIn('"name": "D"', messages[1]["content"])


class FriendEndpointTests(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.requests: list[dict] = []
        self.replies: list = []

        registry = SkillRegistry()
        registry._skills = {s.name: s for s in (MemorySearchSkill(), MemoryRememberSkill())}
        registry._loaded = True

        def handler(request: httpx.Request) -> httpx.Response:
            self.requests.append(json.loads(request.content))
            return self.replies.pop(0)

        self.model_client = OpenRouterClient(api_key="k", transport=httpx.MockTransport(handler))
        self.patches = [
            patch("os.path.expanduser", return_value=self.home.name),
            patch.object(server, "client_for", return_value=(self.model_client, "m")),
            patch.object(server, "get_skill_registry", return_value=registry),
            patch.object(server, "_google_connected", return_value=False),
        ]
        for active in self.patches:
            active.start()
        self.client = TestClient(server.app, base_url="http://127.0.0.1")

    def tearDown(self):
        for active in self.patches:
            active.stop()
        if chat_store._store is not None:
            chat_store._store.close()
            chat_store._store = None
        self.home.cleanup()

    def test_greeting_streams_into_a_new_saved_chat(self):
        self.replies.append(httpx.Response(200, content=sse(delta(content="Morning, boss. "), delta(content="How did it go?"))))

        events = read_events(self.client.post("/greeting"))

        chat_id = events[0]["chat"]["id"]
        self.assertEqual("".join(e["content"] for e in events if isinstance(e, dict) and "content" in e),
                         "Morning, boss. How did it go?")
        self.assertEqual(events[-1], "[DONE]")
        chat = self.client.get(f"/chats/{chat_id}").json()
        self.assertEqual(chat["title"], "Morning, boss. How did it go?")
        self.assertEqual([(m["role"], m["content"]) for m in chat["messages"]], [("assistant", "Morning, boss. How did it go?")])
        self.assertNotIn("tools", self.requests[0])  # the greeting can never call a tool

    def test_failed_greeting_leaves_no_empty_chat(self):
        self.replies.append(httpx.Response(500, json={"error": {"message": "down"}}))

        events = read_events(self.client.post("/greeting"))

        self.assertTrue(any(isinstance(e, dict) and e.get("error") for e in events))
        self.assertEqual(self.client.get("/chats").json()["chats"], [])

    def test_greeting_without_a_model_says_connect_one(self):
        with patch.object(server, "client_for", return_value=(None, "m")):
            events = read_events(self.client.post("/greeting"))
        self.assertEqual(events[0]["code"], "no_api_key")

    def test_remembering_in_chat_reports_the_memory_and_undo_forgets_it(self):
        chat_id = self.client.post("/chats", json={"model": "m"}).json()["id"]
        self.replies += [
            httpx.Response(200, content=sse(tool_call("memory__remember", {"text": "Interview at Acme on Friday"}))),
            httpx.Response(200, content=sse(delta(content="Noted."))),
        ]

        events = read_events(self.client.post("/chat/stream", json={"message": "I have an interview Friday", "chat_id": chat_id}))

        done = next(e["tool"] for e in events if isinstance(e, dict) and e.get("tool", {}).get("status") == "done")
        self.assertEqual(done["remembered"]["text"], "Interview at Acme on Friday")
        self.assertFalse(any(isinstance(e, dict) and "approval" in e for e in events))  # no card for remembering
        saved = self.client.get(f"/chats/{chat_id}").json()["messages"][-1]["tools"][0]
        self.assertEqual(saved["remembered"]["id"], done["remembered"]["id"])

        self.assertEqual(self.client.delete(f"/memories/{done['remembered']['id']}").json(), {"success": True})
        self.assertEqual(self.client.get("/memories").json()["memories"], [])

    def test_memories_reach_the_system_prompt_with_the_personality(self):
        self.client.post("/memories", json={"text": "Sister is called Priya"})
        chat_id = self.client.post("/chats", json={"model": "m"}).json()["id"]
        self.replies.append(httpx.Response(200, content=sse(delta(content="Hi"))))

        self.client.post("/chat/stream", json={"message": "hey", "chat_id": chat_id})

        system = self.requests[0]["messages"][0]["content"]
        self.assertIn("Sister is called Priya", system)
        self.assertIn("warm, informal friend", system)

    def test_memory_endpoints(self):
        memory = self.client.post("/memories", json={"text": "Likes tea"}).json()
        self.assertEqual(self.client.patch(f"/memories/{memory['id']}", json={"text": "Likes green tea"}).json()["text"], "Likes green tea")
        self.assertEqual(self.client.patch("/memories/nope", json={"text": "x"}).status_code, 404)
        self.assertEqual(self.client.get("/memories", params={"q": "green"}).json()["memories"][0]["id"], memory["id"])
        self.assertEqual(self.client.post("/memories", json={"text": ""}).status_code, 422)
        self.assertEqual(self.client.delete("/memories").json(), {"forgotten": 1})
        self.assertEqual(self.client.delete("/memories/nope").status_code, 404)


if __name__ == "__main__":
    unittest.main()
