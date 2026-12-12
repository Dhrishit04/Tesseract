"""The voice engines with audio hardware and models faked: when recording ends, and what spoken approvals decide."""

import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np

from permissions import ApprovalBroker
from voice import approvals, microphones, stt, tts, wake_word
from voice.stt import WhisperSTT
from voice.wake_word import WakeWordDetector, available_wake_words, threshold_for

LOUD = 0.2
QUIET = 0.001


class FakeStream:
    """Plays back a list of volume levels, then stays quiet."""

    def __init__(self, levels=()):
        self.levels = list(levels)
        self.closed = False

    def read(self, frames):
        level = self.levels.pop(0) if self.levels else QUIET
        return np.full((frames, 1), level, dtype=np.float32), False

    def stop(self):
        pass

    def close(self):
        self.closed = True


def recorder(**overrides) -> WhisperSTT:
    engine = WhisperSTT()
    engine._recording = True
    for name, value in overrides.items():
        setattr(engine, name, value)
    return engine


class QuietMicrophoneTests(unittest.TestCase):
    def test_recordings_are_raised_before_whisper_hears_them(self):
        self.assertAlmostEqual(float(stt._boosted(np.full(10, 0.07, dtype=np.float32)).max()), 0.7, places=5)

    def test_silence_is_not_turned_into_noise(self):
        self.assertAlmostEqual(float(stt._boosted(np.full(10, 0.001, dtype=np.float32)).max()), 0.03, places=5)
        self.assertEqual(float(stt._boosted(np.zeros(10, dtype=np.float32)).max()), 0)

    def test_a_voice_under_the_old_threshold_counts_as_speech(self):
        engine = recorder()
        pause = [QUIET] * 40
        engine._record_loop(FakeStream([*pause, 0.005]), 30)
        self.assertGreater(len(engine._audio_buffer), len(pause))


class RuntimeTests(unittest.TestCase):
    def tearDown(self):
        patch.stopall()

    def test_without_the_gpu_libraries_only_the_cpu_is_tried(self):
        with tempfile.TemporaryDirectory() as empty, patch.object(stt, "GPU_LIBRARIES", Path(empty)):
            self.assertEqual(stt._runtimes(), (stt.CPU_RUNTIME,))

    def test_it_falls_back_to_the_next_runtime(self):
        engine = WhisperSTT()
        tried = []

        def load(device, compute_type):
            tried.append((device, compute_type))
            if device == "cuda":
                raise RuntimeError("out of memory")

        with patch.object(stt, "VOICE_DEPS_AVAILABLE", True), patch.object(stt, "_runtimes", return_value=(*stt.GPU_RUNTIMES, stt.CPU_RUNTIME)), patch.object(engine, "_load", load):
            self.assertTrue(engine.initialize().success)
        self.assertEqual(tried, [*stt.GPU_RUNTIMES, stt.CPU_RUNTIME])

    def test_a_failure_on_the_gpu_retries_on_the_cpu(self):
        engine = WhisperSTT()
        engine._device = "cuda"
        engine._model = MagicMock()
        engine._model.transcribe.side_effect = RuntimeError("out of memory")
        working = MagicMock()
        working.transcribe.return_value = ([SimpleNamespace(text=" hello ")], None)

        def load(device, _compute_type):
            engine._device, engine._model = device, working

        with patch.object(engine, "_load", load):
            self.assertEqual(engine._transcribe(np.zeros(10)).data["text"], "hello")

    def test_whisper_gets_the_hint_only_in_english(self):
        engine = WhisperSTT(language="es")
        engine._model = MagicMock()
        engine._model.transcribe.return_value = ([], None)
        engine._transcribe(np.zeros(10))
        self.assertIsNone(engine._model.transcribe.call_args.kwargs["initial_prompt"])


class MicrophoneChoiceTests(unittest.TestCase):
    def fake_sounddevice(self):
        devices = [{"name": "Microsoft Sound Mapper - Input", "hostapi": 0, "max_input_channels": 2},
                   {"name": "Earphones", "hostapi": 0, "max_input_channels": 1},
                   {"name": "Speakers", "hostapi": 0, "max_input_channels": 0},
                   {"name": "Earphones", "hostapi": 1, "max_input_channels": 1}]
        return SimpleNamespace(query_devices=lambda: devices, default=SimpleNamespace(hostapi=0))

    def test_each_microphone_is_listed_once(self):
        with patch.dict(sys.modules, {"sounddevice": self.fake_sounddevice()}):
            self.assertEqual(microphones.list_microphones(), ["Earphones"])

    def test_a_saved_microphone_is_found_by_name(self):
        with patch.dict(sys.modules, {"sounddevice": self.fake_sounddevice()}):
            self.assertEqual(microphones.input_device("Earphones"), 1)

    def test_an_unplugged_or_unset_microphone_means_the_default(self):
        with patch.dict(sys.modules, {"sounddevice": self.fake_sounddevice()}):
            self.assertIsNone(microphones.input_device("Gone"))
            self.assertIsNone(microphones.input_device(""))

    def test_changing_microphone_rebuilds_an_idle_engine(self):
        skill = stt.STTSkill()
        skill.load_settings({"voice": {}})
        skill.stt = WhisperSTT()
        skill.load_settings({"voice": {"input_device": "Earphones"}})
        self.assertIsNone(skill.stt)
        self.assertEqual(skill._new_engine().microphone, "Earphones")


class RecordingTests(unittest.TestCase):
    def test_it_stops_after_the_owner_goes_quiet(self):
        engine = recorder()
        stream = FakeStream([QUIET, LOUD, LOUD])
        engine._record_loop(stream, 30)
        self.assertFalse(engine._recording)
        self.assertTrue(stream.closed)
        self.assertLess(len(engine._audio_buffer), 40)

    def test_what_was_said_is_still_there_after_it_stopped_itself(self):
        engine = recorder()
        engine._record_loop(FakeStream([LOUD]), 30)
        with patch.object(engine, "transcribe_audio", return_value="text") as transcribe:
            self.assertEqual(engine.stop_recording(), "text")
        transcribe.assert_called_once()

    def test_a_pause_before_speaking_doesnt_end_the_recording(self):
        engine = recorder()
        pause = [QUIET] * 40  # longer than the silence limit, shorter than the wait for speech
        engine._record_loop(FakeStream([*pause, LOUD]), 30)
        self.assertGreater(len(engine._audio_buffer), len(pause))

    def test_it_gives_up_when_nobody_speaks(self):
        engine = recorder()
        engine._record_loop(FakeStream(), 30)
        self.assertLess(len(engine._audio_buffer), int(7 * 16000 / 1024))

    def test_a_noisy_room_still_counts_as_quiet(self):
        engine = recorder()
        noise = 0.02  # above the fixed threshold
        engine._record_loop(FakeStream([noise] * 8 + [LOUD] * 5 + [noise] * 200), 30)
        self.assertFalse(engine._recording)
        self.assertLess(len(engine._audio_buffer), 200)

    def test_dictation_waits_for_the_stop_button(self):
        engine = recorder(_auto_stop=False)
        engine._record_loop(FakeStream([LOUD]), 3)
        self.assertTrue(engine._recording)

    def test_a_time_limit_ends_it(self):
        engine = recorder()
        engine._record_loop(FakeStream([LOUD] * 500), 1)
        self.assertEqual(len(engine._audio_buffer), int(16000 / 1024))


class TranscribeTests(unittest.TestCase):
    def test_segments_are_joined_and_silence_is_filtered(self):
        engine = WhisperSTT(language="auto")
        engine._model = MagicMock()
        engine._model.transcribe.return_value = (iter([SimpleNamespace(text=" Open"), SimpleNamespace(text=" Excel ")]), None)
        result = engine.transcribe_audio(np.zeros((10, 1), dtype=np.int16))
        self.assertEqual(result.data["text"], "Open Excel")
        arguments = engine._model.transcribe.call_args
        self.assertIsNone(arguments.kwargs["language"])
        self.assertTrue(arguments.kwargs["vad_filter"])
        self.assertEqual(arguments.args[0].dtype, np.float32)
        self.assertEqual(arguments.args[0].ndim, 1)


class WakeWordTests(unittest.TestCase):
    def test_higher_sensitivity_means_a_lower_bar(self):
        self.assertAlmostEqual(threshold_for(0.7), 0.3)
        self.assertEqual(threshold_for(1.0), wake_word.MIN_THRESHOLD)
        self.assertEqual(threshold_for(0.0), wake_word.MAX_THRESHOLD)

    def detect(self, scores, sensitivity=0.5):
        heard = []
        detector = WakeWordDetector("hey_jarvis", sensitivity, heard.append)
        detector._running = True
        detector._model = MagicMock()
        remaining = iter(scores)

        def predict(_frame):
            score = next(remaining, None)
            if score is None:
                detector._running = False
                score = 0.0
            return {"hey_jarvis": score}

        detector._model.predict.side_effect = predict
        stream = FakeStream()
        stream.read = lambda frames: (np.zeros((frames, 1), dtype=np.int16), False)
        detector._listen_loop(stream)
        return heard, detector, stream

    def test_a_score_over_the_bar_is_a_detection(self):
        heard, detector, _ = self.detect([0.1, 0.9])
        self.assertEqual(heard, ["hey_jarvis"])
        detector._model.reset.assert_called_once()

    def test_a_low_score_is_nothing(self):
        self.assertEqual(self.detect([0.2, 0.3])[0], [])

    def test_the_microphone_is_released_when_it_stops(self):
        self.assertTrue(self.detect([0.1])[2].closed)

    def test_a_trained_model_is_offered_first(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "hi_tessa.onnx").write_text("x")
            with patch.object(wake_word, "TRAINED_MODELS", Path(folder)):
                self.assertEqual(available_wake_words()[:2], ["hi_tessa", "hey_jarvis"])

    def test_a_word_saved_by_the_old_engine_falls_back(self):
        client = MagicMock()
        with tempfile.TemporaryDirectory() as folder, patch.dict(sys.modules, {"openwakeword.model": client, "openwakeword.utils": client}), \
                patch.object(wake_word, "model_dir", return_value=Path(folder)):
            wake_word._load_model("jarvis")
        client.download_models.assert_called_once()
        self.assertEqual(client.download_models.call_args.args[0], ["hey_jarvis"])

    def test_a_missing_microphone_is_reported(self):
        fake_sounddevice = MagicMock()
        fake_sounddevice.InputStream.side_effect = OSError("no input device")
        detector = WakeWordDetector()
        detector._model = MagicMock()
        with patch.object(wake_word, "VOICE_DEPS_AVAILABLE", True), patch.dict(sys.modules, {"sounddevice": fake_sounddevice}):
            result = detector.start()
        self.assertFalse(result.success)
        self.assertIn("no input device", result.error)
        self.assertFalse(detector._running)


class PiperTests(unittest.TestCase):
    def test_speed_becomes_piper_s_length_scale(self):
        engine = tts.PiperTTS(speed=2.0)
        engine._initialized = True
        engine._piper = MagicMock()
        engine._piper.synthesize_wav.side_effect = lambda _text, wav, _config: (wav.setnchannels(1), wav.setsampwidth(2), wav.setframerate(16000))
        fake_piper = ModuleType("piper")
        fake_piper.SynthesisConfig = lambda **kwargs: SimpleNamespace(**kwargs)
        with patch.dict(sys.modules, {"piper": fake_piper}):
            result = engine.synthesize("hi")
        self.addCleanup(Path(result.data["audio_path"]).unlink, missing_ok=True)
        self.assertEqual(engine._piper.synthesize_wav.call_args.args[2].length_scale, 0.5)


class FakeVoice:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.said = []

    async def ask(self, question, max_seconds=None):
        self.said.append((question, max_seconds))
        return self.answers.pop(0)


class SpokenApprovalTests(unittest.TestCase):
    def decide(self, voice, verdict="allow", irreversible=False, summary="Open Excel"):
        async def scenario():
            broker = ApprovalBroker()
            request = broker.open(chat_id=None, tool="t", title="Open an app", summary=summary, details={}, irreversible=irreversible, model="m")
            with patch.object(approvals, "classify_reply", return_value=verdict) as classify:
                await approvals.answer_by_voice(voice, broker, request.id, MagicMock(), "m")
            return await broker.wait(request.id), classify

        return asyncio.run(scenario())

    def test_a_spoken_yes_allows_it(self):
        decision, _ = self.decide(FakeVoice("yes go on"))
        self.assertEqual((decision.verdict, decision.via, decision.reply), ("allow", "reply", "yes go on"))

    def test_the_question_says_what_will_happen(self):
        voice = FakeVoice("yes")
        self.decide(voice)
        self.assertIn("Open Excel", voice.said[0][0])

    def test_a_long_summary_is_not_read_out(self):
        voice = FakeVoice("yes")
        self.decide(voice, summary="x" * 500)
        self.assertIn("Open an app", voice.said[0][0])

    def test_silence_is_a_no(self):
        for heard in ("", None):
            with self.subTest(heard=heard):
                decision, classify = self.decide(FakeVoice(heard))
                self.assertEqual(decision.verdict, "deny")
                classify.assert_not_called()

    def test_what_the_model_understood_is_used(self):
        self.assertEqual(self.decide(FakeVoice("check the other one first"), verdict="other")[0].verdict, "other")

    def test_an_irreversible_action_gives_a_last_chance(self):
        voice = FakeVoice("yes", "")
        self.assertEqual(self.decide(voice, irreversible=True)[0].verdict, "allow")
        self.assertEqual(voice.said[1][1], approvals.COUNTDOWN_SECONDS)

    def test_stop_during_the_last_chance_cancels(self):
        self.assertEqual(self.decide(FakeVoice("yes", "Stop."), irreversible=True)[0].verdict, "deny")

    def test_failing_to_listen_during_the_last_chance_cancels(self):
        self.assertEqual(self.decide(FakeVoice("yes", None), irreversible=True)[0].verdict, "deny")

    def test_a_no_never_gets_a_last_chance(self):
        voice = FakeVoice("no")
        self.decide(voice, verdict="deny", irreversible=True)
        self.assertEqual(len(voice.said), 1)


if __name__ == "__main__":
    unittest.main()
