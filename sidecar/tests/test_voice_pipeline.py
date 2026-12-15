"""Voice pipeline orchestration with the audio components replaced by fakes."""

import asyncio
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from skills.skill_base import SkillResult
from voice import pipeline as pipeline_module
from voice.pipeline import VoicePipeline


class FakeWakeWord:
    def __init__(self, log):
        self.log = log
        self.detector = SimpleNamespace(on_detected=None)

    def set_detection_callback(self, callback):
        self.detector.on_detected = callback

    async def start_listening(self):
        self.log.append("listen")
        return SkillResult.success({})

    async def stop_listening(self):
        self.log.append("stop_listen")
        return SkillResult.success({})


class FakeSTT:
    def __init__(self, log, text):
        self.log = log
        self.text = text
        self.stt = SimpleNamespace(_recording=False)

    async def initialize(self):
        self.log.append("prepare_stt")
        return SkillResult.success({})

    async def start_recording(self, **_options):
        self.log.append("record")
        return SkillResult.success({})

    async def stop_recording(self):
        self.log.append("transcribe")
        return SkillResult.success({"text": self.text})


class FakeTTS:
    def __init__(self, log):
        self.log = log
        self.spoken = []

    async def initialize(self):
        return SkillResult.success({})

    async def speak(self, text):
        self.log.append("speak")
        self.spoken.append(text)
        return SkillResult.success({})

    async def stop(self):
        return SkillResult.success({})


def build_pipeline(text="what is on my calendar", handler=None):
    log: list[str] = []
    pipeline = VoicePipeline()
    wake, stt, tts = FakeWakeWord(log), FakeSTT(log, text), FakeTTS(log)
    pipeline.set_components(wake, stt, tts)
    loops = []

    async def default_handler(prompt):
        loops.append(asyncio.get_running_loop())
        log.append("llm")
        return f"answer to {prompt}"

    pipeline.set_llm_handler(handler or default_handler)
    return pipeline, log, wake, tts, loops


@patch.object(pipeline_module, "VOICE_DEPS_AVAILABLE", True)
class VoicePipelineTests(unittest.TestCase):
    def test_wake_word_from_audio_thread_runs_turn_on_server_loop(self):
        async def scenario():
            pipeline, log, wake, tts, loops = build_pipeline()
            await pipeline.start()
            # The detector invokes its callback from its own capture thread.
            thread = threading.Thread(target=wake.detector.on_detected, args=("jarvis",))
            thread.start()
            thread.join(timeout=5)
            for _ in range(50):
                if "speak" in log and log[-1] == "listen":
                    break
                await asyncio.sleep(0.02)
            return log, tts, loops, asyncio.get_running_loop()

        log, tts, loops, server_loop = asyncio.run(scenario())

        self.assertEqual(log, ["prepare_stt", "listen", "stop_listen", "record", "transcribe", "llm", "speak", "listen"])
        self.assertEqual(tts.spoken, ["answer to what is on my calendar"])
        self.assertEqual(loops, [server_loop])

    def test_empty_transcription_skips_llm_and_resumes_listening(self):
        async def scenario():
            pipeline, log, _, tts, _ = build_pipeline(text="   ")
            await pipeline.start()
            await pipeline._conversation_turn()
            return log, tts

        log, tts = asyncio.run(scenario())

        self.assertNotIn("llm", log)
        self.assertEqual(tts.spoken, [])
        self.assertEqual(log[-1], "listen")

    def test_llm_failure_is_spoken_as_apology(self):
        async def failing(_prompt):
            raise RuntimeError("upstream down")

        async def scenario():
            pipeline, _, _, tts, _ = build_pipeline(handler=failing)
            result = await pipeline.process_text_input("hello")
            return result, tts

        result, tts = asyncio.run(scenario())

        self.assertTrue(result.success)
        self.assertEqual(len(tts.spoken), 1)
        self.assertIn("sorry", tts.spoken[0].lower())

    def test_start_fails_without_listening_when_speech_model_cannot_load(self):
        async def scenario():
            pipeline, log, _, _, _ = build_pipeline()

            async def broken():
                return SkillResult.failure("no disk space")

            pipeline._stt_skill.initialize = broken
            return await pipeline.start(), log, pipeline.is_running

        result, log, running = asyncio.run(scenario())

        self.assertFalse(result.success)
        self.assertIn("no disk space", result.error)
        self.assertNotIn("listen", log)
        self.assertFalse(running)

    def test_start_reports_missing_dependencies(self):
        with patch.object(pipeline_module, "VOICE_DEPS_AVAILABLE", False):
            result = asyncio.run(VoicePipeline().start())

        self.assertFalse(result.success)
        self.assertIn("pip install", result.error)


class QueuedSTT(FakeSTT):
    """Hears each queued sentence in turn, then silence."""

    def __init__(self, log, texts):
        super().__init__(log, "")
        self.texts = list(texts)

    async def stop_recording(self):
        self.log.append("transcribe")
        return SkillResult.success({"text": self.texts.pop(0) if self.texts else ""})


class SlowTTS(FakeTTS):
    """Speaks until stopped, as a long answer would."""

    def __init__(self, log):
        super().__init__(log)
        self.stopped = asyncio.Event()

    async def speak(self, text):
        self.log.append("speak")
        self.spoken.append(text)
        await self.stopped.wait()
        return SkillResult.success({})

    async def stop(self):
        self.log.append("stop_speaking")
        self.stopped.set()
        return SkillResult.success({})


@patch.object(pipeline_module, "VOICE_DEPS_AVAILABLE", True)
class ConversationTests(unittest.TestCase):
    def test_follow_up_keeps_talking_without_the_wake_word_until_silence(self):
        async def scenario():
            pipeline, log, wake, tts, _ = build_pipeline()
            stt = QueuedSTT(log, ["what's the weather", "and tomorrow?"])
            pipeline.set_components(wake, stt, tts)
            pipeline.configure(follow_up=True, barge_in=False)
            await pipeline._conversation_turn()
            return log, tts

        log, tts = asyncio.run(scenario())
        self.assertEqual(tts.spoken, ["answer to what's the weather", "answer to and tomorrow?"])
        self.assertEqual(log.count("record"), 3)  # the third listen hears nothing and ends the conversation

    def test_saying_the_wake_word_while_it_speaks_cuts_in(self):
        async def scenario():
            pipeline, log, wake, _, _ = build_pipeline()
            tts = SlowTTS(log)
            stt = QueuedSTT(log, ["read my email", "stop, just the first one"])
            pipeline.set_components(wake, stt, tts)
            pipeline.configure(follow_up=False, barge_in=True)
            turn = asyncio.create_task(pipeline._conversation_turn())
            for _ in range(100):
                if tts.spoken:
                    break
                await asyncio.sleep(0.01)
            # The detector calls back from its audio thread mid-sentence.
            threading.Thread(target=wake.detector.on_detected, args=("jarvis",)).start()
            for _ in range(100):
                if len(tts.spoken) == 2:
                    tts.stopped.set()
                    break
                await asyncio.sleep(0.01)
            await asyncio.wait_for(turn, 5)
            return log, tts

        log, tts = asyncio.run(scenario())
        self.assertEqual(tts.spoken, ["answer to read my email", "answer to stop, just the first one"])
        self.assertIn("stop_speaking", log)
        self.assertEqual(log[-1], "stop_listen")  # no wake-word session left running


class SyncWithSettingsTests(unittest.TestCase):
    def sync(self, voice, running=False, processing=False, rebuild=False, start=None):
        import server

        pipeline = SimpleNamespace(is_running=running, is_processing=processing, calls=[])

        async def fake_start():
            pipeline.calls.append("start")
            pipeline.is_running = True
            return start or SkillResult.success({})

        async def fake_stop():
            pipeline.calls.append("stop")
            pipeline.is_running = False

        pipeline.start, pipeline.stop = fake_start, fake_stop
        with patch.object(server, "get_pipeline", return_value=pipeline), patch.object(server, "VOICE_DEPS_AVAILABLE", True), \
                patch.object(server, "load_settings", return_value={"voice": voice}), patch.object(server, "_voice_start_error", ""), \
                patch.object(server, "get_wake_word_skill", return_value=SimpleNamespace(_rebuild_pending=rebuild)), patch.object(server, "_voice_skills"):
            asyncio.run(server._sync_voice_pipeline())
            return pipeline.calls, server._voice_start_error

    ON = {"voice_enabled": True, "wake_word_enabled": True}

    def test_starts_when_switched_on(self):
        self.assertEqual(self.sync(self.ON)[0], ["start"])

    def test_stays_off_without_the_wake_word(self):
        self.assertEqual(self.sync({"voice_enabled": True})[0], [])

    def test_stops_when_switched_off(self):
        self.assertEqual(self.sync({"voice_enabled": False}, running=True)[0], ["stop"])

    def test_restarts_to_pick_up_new_wake_settings(self):
        self.assertEqual(self.sync(self.ON, running=True, rebuild=True)[0], ["stop", "start"])

    def test_leaves_a_turn_in_progress_alone(self):
        self.assertEqual(self.sync({"voice_enabled": False}, running=True, processing=True)[0], [])

    def test_keeps_the_reason_it_could_not_start(self):
        self.assertEqual(self.sync(self.ON, start=SkillResult.failure("no microphone"))[1], "no microphone")


class StartupLoadTests(unittest.TestCase):
    def test_voice_libraries_load_before_the_server_only_when_voice_is_on(self):
        import main

        with patch.object(main, "load_settings", return_value={"voice": {"voice_enabled": False}}), patch("builtins.__import__") as imported:
            main.load_voice_libraries()
        imported.assert_not_called()

        with patch.object(main, "load_settings", return_value={"voice": {"voice_enabled": True}}), patch("builtins.__import__") as imported:
            main.load_voice_libraries()
        self.assertEqual([call.args[0] for call in imported.call_args_list], ["faster_whisper", "openwakeword.model", "sounddevice"])


if __name__ == "__main__":
    unittest.main()
