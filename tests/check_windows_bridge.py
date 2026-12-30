"""Drive the real Windows Tk application via the CLI in a disposable app-data folder."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]


def main():
    with tempfile.TemporaryDirectory() as temp:
        os.environ["LOCALAPPDATA"] = temp
        os.environ.pop("TRANSCRIPTION_HOME", None)
        sys.path.insert(0, str(ROOT / "Transcription Windows"))
        from transcription_windows_app import Tk, TranscriptionApp
        root = Tk()
        root.withdraw()
        app = TranscriptionApp(root)

        def call(*args):
            proc = subprocess.Popen([sys.executable, str(ROOT / "Transcription CLI/transcription.py"), *args],
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8")
            end = time.monotonic() + 30
            while proc.poll() is None and time.monotonic() < end:
                root.update()
                time.sleep(.025)
            out, err = proc.communicate(timeout=3)
            assert not proc.returncode, (out, err)
            return json.loads(out)

        try:
            assert not call("desktop_status")["running"]
            media = Path(temp) / "Probe.mp3"
            media.touch()
            call("queue_update", "--add", str(media))
            call("settings_update", "--values", '{"language":"en"}')
            call("desktop", "--action", "refresh")
            assert app.language.get() == "en"
            assert call("desktop_status")["queue"] == [str(media.resolve())]
            call("desktop", "--action", "clear_log")
            print("Windows desktop commands passed")
        finally:
            app._close()


if __name__ == "__main__":
    main()
