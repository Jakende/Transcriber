import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Transcription macOS App"
                       / "Sources" / "TranscriptionMacOSApp" / "Resources"))
from transcription_backend import blood


class BloodTests(unittest.TestCase):
    def test_preserves_segment_boundaries_and_unicode(self):
        cues = blood.parse_srt("1\r\n00:00:00,000 --> 00:00:01,100\r\nHöhe\r\nüber Null\r\n\r\n"
                               "2\r\n00:00:01,100 --> 00:00:02,020\r\nTwo", 2)
        self.assertEqual([(c.text, c.start, c.end, c.speaker) for c in cues],
                         [("Höhe über Null", 0, 1.1, None), ("Two", 1.1, 2, None)])
        self.assertNotEqual(cues[0].id, cues[1].id)

    def test_silence_and_long_recordings(self):
        self.assertEqual(blood.parse_srt("  ", 15), [])
        self.assertEqual(blood.timestamp("100:00:00,001"), 360000.001)

    def test_malformed_or_overlapping_cues_fail(self):
        cue = "1\n00:00:00,000 --> 00:00:04,000\nHallo"
        for value in ("error", cue + "\n\n" + cue, cue.replace("04,", "20,"),
                      cue.replace("04,", "00,"), cue.replace("04,", "70,")):
            with self.subTest(value=value), self.assertRaises(ValueError):
                blood.parse_srt(value, 10)

    def test_incompatible_options(self):
        for args in [("turbo", False, None), ("small", True, None), ("medium", False, "Name")]:
            with self.assertRaises(ValueError):
                blood.validate_options(*args)

    @patch.object(blood.platform, "machine", return_value="arm64")
    @patch.object(blood.platform, "mac_ver", return_value=("14.7", (), ""))
    def test_older_system(self, *_):
        with self.assertRaisesRegex(ValueError, "macOS 15"):
            blood.validate_options("medium", False, None)
