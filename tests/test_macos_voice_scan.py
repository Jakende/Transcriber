import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Transcription macOS App" /
                       "Sources/TranscriptionMacOSApp/Resources"))
from transcription_backend import voice_scan as scan


class FolderTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.sub = self.root / "sub"
        self.sub.mkdir()

    def test_sibling_and_fps(self):
        audio = self.sub / "Überblick.wav"
        audio.touch()
        (self.root / audio.name).touch()
        md = self.sub / "Folge.md"
        md.write_text('---\nsource_file: "Überblick.wav"\nfps_timecode: 25\n---\n'
                      '00:01:00:10 - 00:01:05:20\n**Anna:** Hallo')
        issues = []
        media, linked = scan.inventory(self.root, {"wav"}, issues)
        self.assertEqual(len(media), 2)
        self.assertEqual(linked[audio], [(md, [(60.4, 65.8, "Anna")])])
        self.assertFalse(issues)

    def test_ambiguity_and_missing(self):
        for ext in ["wav", "mp3"]:
            (self.sub / ("Episode." + ext)).touch()
        (self.sub / "Episode.md").write_text("Transcript")
        (self.sub / "Missing.md").write_text("---\nsource_file: missing.ogg\n---")
        issues = []
        _, linked = scan.inventory(self.root, {"wav", "mp3"}, issues)
        self.assertFalse(linked)
        self.assertEqual(len(issues), 2)

    def test_no_external_file_access(self):
        (self.root / "outside.mp3").touch()
        (self.sub / "external.md").write_text("---\nsource_file: ../outside.mp3\n---")
        (self.sub / "linked.mp3").symlink_to(self.root / "outside.mp3")
        media, linked = scan.inventory(self.sub, {"mp3"}, [])
        self.assertFalse(media)
        self.assertFalse(linked)

    def test_untimed_coverage(self):
        self.assertEqual(list(scan.intervals([], 14)), [(0, 6, ""), (5, 11, ""), (10, 14, "")])

    def test_exclude_confirmed_and_copies(self):
        jobs = self.root / "Jobs"
        jobs.mkdir()
        a = self.sub / "one.wav"
        a.write_bytes(b"test")
        (self.sub / "two.wav").write_bytes(b"test")
        key = f"scan:{scan.fingerprint(a)}:1.000:one.wav"
        path = self.root / "voices.json"
        path.write_text(json.dumps({"A": {key: [1., 0.]}}))
        before = path.read_bytes()
        with patch.object(scan, "match_file") as matcher:
            report = scan.scan(self.sub, ["wav"], jobs, None, None, lambda _: None)
            matcher.assert_not_called()
        self.assertEqual(report["skipped"], 2)
        self.assertEqual(before, path.read_bytes())
