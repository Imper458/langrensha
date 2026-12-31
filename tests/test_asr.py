from pathlib import Path
from unittest import TestCase, skipUnless
from unittest.mock import patch
import wave

from game import asr

_SAMPLE = Path(__file__).resolve().parents[1] / "models/asr/test_wavs/0.wav"


class TestASR(TestCase):
    def test_reject_invalid_audio_even_without_model(self):
        for pcm in (b"", b"x", bytes(90 * 32000 + 2)):
            with self.subTest(length=len(pcm)), self.assertRaises(ValueError):
                asr.transcribe(pcm)

    def test_unavailable(self):
        with patch.object(asr, "_MODEL", _SAMPLE / "missing"):
            self.assertFalse(asr.available())
            with self.assertRaises(RuntimeError):
                asr.transcribe(bytes(32000))

    def test_only_normalize_seats_and_terminal_command(self):
        self.assertEqual(asr._normalize("十一号十二号和一号过卖"), "11号12号和1号过麦")
        self.assertEqual(asr._normalize("第一天过卖和一张票"), "第一天过卖和一张票")

    @skipUnless(asr.available(), "Install the local model and its dependencies first.")
    def test_silence_and_short_audio(self):
        self.assertEqual(asr.transcribe(bytes(32000)), "")
        self.assertEqual(asr.transcribe(b"\xff\x7f" * 500), "")

    @skipUnless(asr.available() and _SAMPLE.exists(), "Optional reference audio unavailable.")
    def test_reference_speech_short_and_long(self):
        with wave.open(str(_SAMPLE), "rb") as audio:
            self.assertEqual((audio.getnchannels(), audio.getframerate(), audio.getsampwidth()), (1, 16000, 2))
            pcm = audio.readframes(audio.getnframes())
        self.assertIn("研究感兴趣", asr.transcribe(pcm))
        self.assertGreaterEqual(asr.transcribe((pcm + bytes(16000)) * 3).count("感兴趣"), 3)
