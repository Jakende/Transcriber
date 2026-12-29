#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
python="dist/Transcription macOS.app/Contents/Resources/python-runtime/bin/python3"
if [[ ! -x "$python" ]]; then
    python="/Applications/Transcription macOS.app/Contents/Resources/python-runtime/bin/python3"
fi
if [[ ! -x "$python" ]]; then python=".bundle-cache/resources/python-runtime/bin/python3"; fi
export PYTHONDONTWRITEBYTECODE=1 PYANNOTE_METRICS_ENABLED=0
"$python" - <<'PY'
from pathlib import Path
from getpass import getpass
import os
from huggingface_hub import get_token, snapshot_download
from huggingface_hub.errors import GatedRepoError

target = Path.home() / "Library/Application Support/Transcription macOS/community-1"
print("Zugriff zuerst unter https://huggingface.co/pyannote/speaker-diarization-community-1 freischalten.")
try:
    snapshot_download("pyannote/speaker-diarization-community-1",
                      revision="3533c8cf8e369892e6b79ff1bf80f7b0286a54ee",
                      local_dir=target, token=get_token() or getpass("Hugging Face Lesetoken: "),
                      ignore_patterns=["*.onnx", "*.md", ".gitattributes"])
except GatedRepoError:
    raise SystemExit("Das angemeldete Konto hat noch keinen Zugriff auf Community-1.")
from pyannote.audio import Pipeline
Pipeline.from_pretrained(str(target))
print("Community-1 ist eingerichtet. Die nächste Transkription nutzt das lokale Modell.")
PY
