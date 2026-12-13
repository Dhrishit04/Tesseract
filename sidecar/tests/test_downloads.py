"""First-run downloads: state, progress and failure, with the real downloaders replaced."""

import asyncio
import unittest
from unittest.mock import patch

import downloads


class DownloadTests(unittest.IsolatedAsyncioTestCase):
    async def test_progress_then_ready_and_failure_can_be_retried(self):
        gate = asyncio.Event()
        calls = []

        async def fake_voice(item):
            calls.append(item.id)
            item.progress, item.detail = 50, "Speaking voice (2 of 3)"
            await gate.wait()

        async def broken(item):
            raise RuntimeError("Network unreachable")

        ready = {"voice": False, "browser": False}
        with patch.dict(downloads.DOWNLOADERS, {"voice": fake_voice, "browser": broken}), \
             patch.dict(downloads.CHECKS, {"voice": lambda: ready["voice"], "browser": lambda: ready["browser"]}), \
             patch.object(downloads, "_available", return_value=""):
            manager = downloads.Downloads()
            states = {d["id"]: d["state"] for d in await manager.refresh()}
            self.assertEqual(states, {"voice": "missing", "browser": "missing"})

            manager.start("voice")
            manager.start("voice")  # a second click doesn't start a second download
            await asyncio.sleep(0)
            voice = {d["id"]: d for d in await manager.refresh()}["voice"]
            self.assertEqual((voice["state"], voice["progress"]), ("downloading", 50))
            gate.set()
            await manager.items["voice"].task
            ready["voice"] = True
            self.assertEqual({d["id"]: d for d in await manager.refresh()}["voice"]["state"], "ready")
            self.assertEqual(calls, ["voice"])

            manager.start("browser")
            await manager.items["browser"].task
            browser = {d["id"]: d for d in await manager.refresh()}["browser"]
            self.assertEqual(browser["state"], "failed")
            self.assertIn("Network unreachable", browser["error"])
            self.assertEqual(manager.start("browser")["state"], "downloading")
            await manager.items["browser"].task

    def test_browser_progress_is_read_from_the_installer_output(self):
        self.assertEqual(downloads.PERCENT.findall(b"|\xe2\x96\xa0\xe2\x96\xa0   |  40% of 172.8 MiB\n"), [b"40"])
