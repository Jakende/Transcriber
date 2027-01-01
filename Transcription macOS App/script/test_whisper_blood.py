"""Offline smoke test on an Apple Silicon Mac with a GPU and macOS 15+."""
import json
import os
from pathlib import Path
import subprocess
import tempfile


def main() -> None:
    root = Path(__file__).resolve().parents[1] / "dist/Transcription macOS.app/Contents/Resources"
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", HF_HUB_OFFLINE="1",
               DYLD_LIBRARY_PATH=str(root / "lib"))
    subprocess.run([root / "bin/whisper-blood", "selfcheck"], check=True, env=env)
    with tempfile.TemporaryDirectory(prefix="Transcription Test ") as folder:
        work = Path(folder)
        sources = []
        for voice, text in [("Anna", "Heute treffen wir uns im Garten und sprechen über das Wetter."),
                            ("Samantha", "Today we are going to talk about the weather in the garden.")]:
            audio = work / f"{voice}.aiff"
            subprocess.run(["say", "-v", voice, "-o", audio, text], check=True)
            sources.extend(["--file", str(audio)])
        for engine, model in [("whisper.blood", "small"), ("whisper.blood", "medium"),
                              ("whisper.cpp", "turbo")]:
            command = [root / "python-runtime/bin/python3", root / "transcribe_bulk.py",
                       "--engine", engine, "--model", model, "--language", "auto",
                       "--state-dir", work / "jobs", "--output-dir", work / model,
                       "--timecodes", *sources]
            for fmt in ["markdown", "srt", "vtt", "txt", "csv"]:
                command.extend(["--format", fmt])
            result = subprocess.run(command, env=env, text=True, stdout=subprocess.PIPE,
                                    check=True, timeout=180)
            events = [json.loads(line) for line in result.stdout.splitlines()]
            results = [event for event in events if event["type"] == "result"]
            assert len(results) == 2, events
            for event in results:
                doc = json.loads(Path(event["document_path"]).read_text())
                assert doc["engine"] == engine and doc["model"] == model
                assert doc["segments"] and doc["timecodes"] and not doc["diarization"]
                assert all(0 <= s["start"] < s["end"] for s in doc["segments"])
                assert len(doc["outputs"]) == 5
                assert all(Path(file).stat().st_size for file in doc["outputs"].values())
                print(engine, model, doc["source_file"], doc["segments"][0]["text"])


if __name__ == "__main__":
    main()
