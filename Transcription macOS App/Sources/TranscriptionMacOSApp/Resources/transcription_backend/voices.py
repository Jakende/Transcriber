"""Local WeSpeaker verification. Only explicit confirmations write references."""
import json
import os
import tempfile
from functools import lru_cache
from pathlib import Path

import numpy as np
import soundfile as sf

MODEL = "voxceleb_resnet293_LM.onnx"


@lru_cache(maxsize=1)
def session(root):
    import onnxruntime as ort

    return ort.InferenceSession(str(root / MODEL), providers=["CPUExecutionProvider"])


def unit(vector):
    norm = np.linalg.norm(vector)
    if not np.isfinite(norm) or norm < 1e-8:
        raise ValueError("Keine verwertbare Stimme.")
    return vector / norm


def embedding(wav, document, label, root):
    import torch
    from torchaudio.compliance.kaldi import fbank

    regions = document.speaker_regions or document.segments
    clips = sorted((r for r in regions if r.speaker == label and r.end - r.start >= 1.5),
                   key=lambda r: r.end - r.start, reverse=True)
    vectors = []
    seconds = 0
    with sf.SoundFile(wav) as audio:
        for clip in clips[:3]:
            audio.seek(int(clip.start * 16000))
            data = audio.read(int(min(8, clip.end - clip.start) * 16000), dtype="float32")
            if len(data) < 24000 or np.max(np.abs(data)) < 0.001:
                continue
            features = fbank(torch.from_numpy(data).reshape(1, -1) * 32768,
                             num_mel_bins=80, sample_frequency=16000, dither=0)
            feats = (features - features.mean(0)).numpy()[None]
            vectors.append(unit(session(root).run(None, {"feats": feats})[0][0]))
            seconds += len(data) / 16000
    if not vectors:
        return None, 0
    return unit(np.mean(vectors, axis=0)), seconds


def profiles(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def update(path, name, key=None, vector=None):
    import fcntl

    with path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        entries = profiles(path)
        if vector is None:
            entries.pop(name, None)
        else:
            # Correcting an earlier confirmation moves the sample, never duplicates it.
            for samples in entries.values():
                samples.pop(key, None)
            entries = {n: s for n, s in entries.items() if s}
            entries.setdefault(name, {})[key] = vector.tolist()
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w") as out:
            json.dump(entries, out, allow_nan=False)
        os.replace(out.name, path)


def identify(document, wav, root, path):
    entries = profiles(path)
    if not entries:
        return
    centers = {n: unit(np.mean(list(samples.values()), axis=0)) for n, samples in entries.items()}
    matches = {}
    for label in document.speaker_names:
        vector, seconds = embedding(wav, document, label, root)
        if vector is None:
            continue
        scores = sorted(((float(vector @ v), n) for n, v in centers.items()), reverse=True)
        score, name = scores[0]
        margin = score - scores[1][0] if len(scores) > 1 else score
        # Conservative heuristics, not calibrated probabilities.
        if score >= 0.45:
            matches[label] = (name, score >= 0.75 and margin >= 0.15 and seconds >= 4)
    for label, (name, confident) in matches.items():
        if confident and sum(n == name for n, _ in matches.values()) == 1:
            document.speaker_names[label] = name
        else:
            document.speaker_suggestions[label] = name


def extract_references(items, root, ffmpeg, progress):
    """Extract only the confirmed clips, without running Whisper or changing jobs."""
    import subprocess
    from types import SimpleNamespace

    result = {}
    for index, item in enumerate(items, 1):
        progress(index, len(items))
        source = Path(item["path"])
        if not source.is_file():
            raise ValueError(f"{source.name}: Quelldatei fehlt.")
        with tempfile.TemporaryDirectory() as tmp:
            # Seek directly to each selected interval, even for long podcasts.
            wav = Path(tmp) / "reference.wav"
            regions = []
            with sf.SoundFile(wav, mode="w", samplerate=16000, channels=1) as out:
                for clip in item["clips"][:3]:
                    duration = min(8, clip["end"] - clip["start"])
                    if clip["start"] < 0 or duration < 1.5:
                        continue
                    command = [str(ffmpeg), "-nostdin", "-v", "error", "-ss", str(clip["start"]),
                               "-i", str(source), "-t", str(duration), "-map", "0:a:0", "-vn",
                               "-ar", "16000", "-ac", "1", "-f", "f32le", "pipe:1"]
                    decoded = subprocess.run(command, capture_output=True)
                    if decoded.returncode:
                        raise ValueError(f"{source.name}: Audioabschnitt nicht lesbar.")
                    start = out.tell() / 16000
                    out.write(np.frombuffer(decoded.stdout, dtype="<f4"))
                    regions.append(SimpleNamespace(start=start, end=out.tell() / 16000, speaker="ref"))
            if not regions:
                raise ValueError(f"{source.name}: Keine Sprachabschnitte verfügbar.")
            doc = SimpleNamespace(speaker_regions=regions)
            vector, seconds = embedding(wav, doc, "ref", root)
            if seconds < 3:
                raise ValueError(f"{source.name}: Mindestens drei Sekunden Sprache erforderlich.")
            result[item["id"]] = vector.tolist()
    return result
