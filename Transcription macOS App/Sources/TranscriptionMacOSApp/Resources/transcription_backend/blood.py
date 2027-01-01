"""Adapter for the pinned multilingual whisper.blood CLI (segment times only)."""
from __future__ import annotations

import platform
import re
import subprocess
import uuid
from pathlib import Path

from .models import TranscriptSegment


def validate_options(model: str, diarize: bool, prompt: str | None) -> None:
    if model not in {"small", "medium"}:
        raise ValueError("whisper.blood unterstützt nur Small und Medium.")
    if diarize or prompt:
        raise ValueError("Für Sprechererkennung oder Wörterbuchvorgaben bitte Standard wählen.")
    if platform.machine() != "arm64" or int(platform.mac_ver()[0].split(".")[0] or 0) < 15:
        raise ValueError("whisper.blood benötigt Apple Silicon und macOS 15 oder neuer.")


def timestamp(value: str) -> float:
    match = re.fullmatch(r"(\d+):([0-5]\d):([0-5]\d),(\d{3})", value)
    if not match:
        raise ValueError(f"Ungültige Zeitmarke von whisper.blood: {value}")
    hours, minutes, seconds, millis = map(int, match.groups())
    return hours * 3600 + minutes * 60 + seconds + millis / 1000


def parse_srt(output: str, duration: float) -> list[TranscriptSegment]:
    segments = []
    for block in re.split(r"\n[ \t]*\n+", output.strip().replace("\r\n", "\n")):
        if not block:
            continue
        lines = block.splitlines()
        if len(lines) < 3 or not lines[0].isdigit() or lines[1].count(" --> ") != 1:
            raise ValueError("Unvollständige SRT-Ausgabe von whisper.blood.")
        start, end = map(timestamp, lines[1].split(" --> "))
        text = " ".join(line.strip() for line in lines[2:]).strip()
        if not text or start >= min(end, duration) or end > duration + 0.1 or (segments and start < segments[-1].end):
            raise ValueError(f"Ungültiger Abschnitt von whisper.blood: {lines[0]}")
        segments.append(TranscriptSegment(str(uuid.uuid4()), start, min(end, duration), text))
    return segments


def transcribe_segments(executable: Path, model: Path, audio: Path, language: str,
                        duration: float) -> list[TranscriptSegment]:
    result = subprocess.run(
        [str(executable), "transcribe", str(model), str(audio), "--lang", language, "--chunks", "--srt"],
        capture_output=True, encoding="utf-8",
    )
    if result.returncode:
        reason = result.stderr.strip()[-600:] or f"Exit-Code {result.returncode}"
        raise RuntimeError(f"whisper.blood fehlgeschlagen. Bitte Standard versuchen. {reason}")
    return parse_srt(result.stdout, duration)
