import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Transcription macOS App" /
                       "Sources/TranscriptionMacOSApp/Resources"))
from transcription_backend import relink


class RelinkTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.jobs = self.root / "Jobs"
        self.jobs.mkdir()
        self.folder = self.root / "moved"
        self.folder.mkdir()
        self.old = self.root / "test.mp3"
        self.job = self.jobs / "a.transcript.json"
        self.audio = self.folder / "test.mp3"
        self.audio.touch()
        self.md = self.folder / "test.md"
        self.md.write_text("source_file: test.mp3\ncreated: today\nHallo Welt")
        self.job.write_text(json.dumps(dict(source_path=str(self.old), created="today",
                                            outputs={"markdown": str(self.old.with_suffix(".md"))},
                                            segments=[dict(end=200, text="Hallo Welt")])))
        self.before = self.job.read_bytes()

    def repair(self, seconds=200):
        with patch.object(relink, "duration", return_value=seconds):
            return relink.repair(self.jobs, self.folder, "ffmpeg")["changes"]

    def test_move_with_verified_markdown(self):
        self.assertEqual(len(self.repair(191)), 1)
        doc = json.loads(self.job.read_text())
        self.assertEqual(doc["source_path"], str(self.audio))
        self.assertEqual(doc["outputs"]["markdown"], str(self.md))
        self.assertEqual(next((self.root / "LinkBackups").rglob(self.job.name)).read_bytes(), self.before)
        self.assertFalse(self.repair())

    def test_existing_or_ambiguous_audio(self):
        self.old.touch()
        self.assertFalse(self.repair())
        self.old.unlink()
        (self.folder / "sub").mkdir()
        (self.folder / "sub" / self.audio.name).touch()
        self.assertFalse(self.repair())
        self.assertEqual(self.job.read_bytes(), self.before)

    def test_unrelated_export_and_duration(self):
        self.md.write_text("other recording")
        self.assertFalse(self.repair(191))
        self.assertFalse(self.repair(300))
        self.assertEqual(self.repair()[0]["outputs"], {})
