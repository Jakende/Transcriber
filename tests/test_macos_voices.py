import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import ANY, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Transcription macOS App" /
                       "Sources/TranscriptionMacOSApp/Resources"))
import numpy as np
from transcription_backend import voices
from transcription_backend.diarization import community_regions, parse_speaker_range


class VoiceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "voices.json"
        voices.update(self.path, "Anna", "a", np.array([1., 0.]))
        self.doc = SimpleNamespace(speaker_names={"A": "Sprecher 1"}, speaker_suggestions={})

    def identify(self, score, duration=5):
        original = self.path.read_bytes()
        with patch.object(voices, "embedding", return_value=(np.array([score, 0.]), duration)):
            voices.identify(self.doc, None, None, self.path)
        self.assertEqual(original, self.path.read_bytes())

    def test_confident(self):
        self.identify(.9)
        self.assertEqual(self.doc.speaker_names["A"], "Anna")

    def test_short(self):
        self.identify(.9, 2)
        self.assertEqual(self.doc.speaker_suggestions, {"A": "Anna"})
        self.assertEqual(self.doc.speaker_names["A"], "Sprecher 1")

    def test_collision(self):
        self.doc.speaker_names["B"] = "Sprecher 2"
        self.identify(.9)
        self.assertEqual(len(self.doc.speaker_suggestions), 2)

    def test_unknown(self):
        self.identify(.1)
        self.assertFalse(self.doc.speaker_suggestions)
        self.assertEqual(self.doc.speaker_names["A"], "Sprecher 1")

    def test_correct_then_delete(self):
        voices.update(self.path, "B", "a", np.array([1., 0.]))
        self.assertEqual(list(voices.profiles(self.path)), ["B"])
        voices.update(self.path, "B")
        self.assertEqual(voices.profiles(self.path), {})

    def test_exact_and_ranges(self):
        self.assertEqual(parse_speaker_range("17-17"), (17, 17))
        self.assertEqual(parse_speaker_range("auto"), (0, 0))
        with patch("pyannote.audio.Pipeline.from_pretrained") as load, patch(
            "transcription_backend.diarization._load_audio_16k", return_value=(None, 16000)
        ):
            pipeline = load.return_value
            pipeline.return_value.exclusive_speaker_diarization.labels.return_value = ["A", "B", "C", "D"]
            community_regions(None, ".", 3, 3)
            self.assertEqual(pipeline.call_args.kwargs, {"hook": ANY, "num_speakers": 3})
            community_regions(None, ".", 2, 4)
            self.assertEqual(pipeline.call_args.kwargs, {"hook": ANY, "min_speakers": 2, "max_speakers": 4})

    def test_single_skips_silence(self):
        from transcription_backend.diarization import single_speaker_regions
        from transcription_backend.models import WordToken
        tokens = [WordToken(0, 1, "A"), WordToken(1.2, 2, "B"), WordToken(10, 11, "C")]
        regions = single_speaker_regions(tokens)
        self.assertEqual([(r.start, r.end) for r in regions], [(0, 2), (10, 11)])
        self.assertEqual(len({r.speaker for r in regions}), 1)
        self.assertEqual(single_speaker_regions([]), [])

    def test_mps_fallback_and_batch_progress(self):
        from unittest.mock import MagicMock
        progress, messages = [], []
        gpu, cpu = MagicMock(), MagicMock()
        gpu.side_effect = RuntimeError("unsupported operation")
        def run(audio, hook):
            hook("segmentation", completed=32, total=3)
            hook("embeddings", completed=1, total=2)
            return SimpleNamespace(exclusive_speaker_diarization=[])
        cpu.side_effect = run
        with patch("torch.backends.mps.is_available", return_value=True), patch(
            "pyannote.audio.Pipeline.from_pretrained", side_effect=[gpu, cpu]
        ), patch("transcription_backend.diarization._load_audio_16k", return_value=(None, 16000)):
            community_regions(None, ".", 0, 0, lambda n, text: progress.append(n), messages.append)
        self.assertEqual(progress, [17, 25])
        self.assertIn("CPU", messages[-1])
