"""Read-only search for voice references in a user-selected folder."""
from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from types import SimpleNamespace
import unicodedata

import numpy as np
import soundfile as sf

from . import voices

TRANSCRIPTS = {".md", ".markdown", ".vtt", ".srt", ".txt"}
TIMING = re.compile(r"(\d+:\d\d:\d\d(?:[:.,]\d+)?)\s*(?:--?>?|–)\s*(\d+:\d\d:\d\d(?:[:.,]\d+)?)")


def normalized(value):
    return unicodedata.normalize("NFC", str(value)).casefold()


def seconds(stamp, fps):
    h, m, s, *frames = stamp.replace(",", ".").split(":")
    return int(h) * 3600 + int(m) * 60 + float(s) + (int(frames[0]) / fps if frames else 0)


def parse_transcript(path):
    if path.name.endswith(".transcript.json"):
        doc = json.loads(path.read_text(encoding="utf-8"))
        return doc["source_file"], job_turns(doc)
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    header = text.split("\n---", 1)[0] if text.startswith("---") else ""
    match = re.search(r"(?m)^source_file:[ \t]*(.+)$", header)
    source = match[1].strip() if match else ""
    if source.startswith('"'):
        try:
            source = json.loads(source)
        except ValueError:
            source = source.strip('"')
    fps = re.search(r"(?m)^fps_timecode:\s*(\d+)", header)
    fps = max(1, int(fps[1])) if fps else 25
    turns = []
    lines = text.splitlines()
    for i, line in enumerate(lines):
        stamp = TIMING.search(line)
        if stamp:
            body = line[stamp.end():].strip() or (lines[i + 1] if i + 1 < len(lines) else "")
            name = re.match(r"(?:\*\*|<v )?([^:>*]{1,60})(?::|>)", body)
            turns.append((seconds(stamp[1], fps), seconds(stamp[2], fps), name[1].strip() if name else ""))
    return Path(source.strip("'").replace("\\", "/")).name, turns


def job_turns(doc):
    names = doc.get("speaker_names", {})
    return [(float(r["start"]), float(r["end"]), names.get(r.get("speaker"), ""))
            for r in doc.get("speaker_regions") or doc.get("segments", [])]


def find_media(transcript, source, index):
    # A transcript can only select a file from the enumerated media, never an arbitrary path.
    stem = re.sub(r"(?i)(?:[ _.-](?:transkript|transcript|transkription|transcription))?$", "",
                  transcript.name.removesuffix(".transcript.json") if transcript.name.endswith(".transcript.json") else transcript.stem)
    options = []
    if source:
        options.append(index.get(("file", normalized(source)), []))
    options.append(index.get(("stem", normalized(stem)), []))
    if source:
        options.append(index.get(("stem", normalized(Path(source).stem)), []))
    for local in (True, False):
        for group in options:
            possible = [p for p in group if not local or p.parent == transcript.parent]
            if possible:
                return possible
    return []


def inventory(folder, extensions, issues):
    media, transcripts = [], []
    index = defaultdict(list)

    def failed(error):
        issues.append(str(error))

    for directory, dirs, files in os.walk(folder, onerror=failed):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and not d.endswith(".app"))
        for name in sorted(files):
            path = Path(directory) / name
            if name.startswith(".") or path.is_symlink() or not path.is_file():
                continue
            if path.suffix.lower().lstrip(".") in extensions:
                media.append(path)
                index["file", normalized(name)].append(path)
                index["stem", normalized(path.stem)].append(path)
            elif path.suffix.lower() in TRANSCRIPTS or name.endswith(".transcript.json"):
                transcripts.append(path)
    linked = defaultdict(list)
    for path in transcripts:
        try:
            source, turns = parse_transcript(path)
            matches = find_media(path, source, index)
            if len(matches) == 1:
                linked[matches[0]].append((path, turns))
            elif source or turns or path.suffix.lower() != ".txt":
                reason = "Mehrdeutige Zuordnung" if matches else "Keine Mediendatei gefunden"
                issues.append(f"{path.relative_to(folder)} · {reason}")
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
            issues.append(f"{path.name} · {error}")
    return media, linked


def intervals(turns, duration):
    # Prefer isolated, labeled turns. For untimed or unlabeled audio cover the whole file.
    groups = defaultdict(list)
    for start, end, speaker in turns:
        if speaker and 0 <= start < duration and min(end, duration) - start >= 3:
            groups[speaker].append((start, min(end, duration)))
    if groups:
        for label, ranges in groups.items():
            for start, end in sorted(ranges, key=lambda x: x[0] - x[1])[:3]:
                yield start, min(end, start + 8), label
    else:
        for offset in range(0, int(duration), 5):
            if duration - offset >= 3:
                yield offset, min(duration, offset + 6), ""


def fingerprint(source):
    digest = hashlib.sha256()
    with source.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def match_file(source, turns, centers, blocked, root, ffmpeg, notify):
    best = {}
    with tempfile.TemporaryDirectory() as tmp:
        wav = Path(tmp) / "scan.wav"
        cmd = [str(ffmpeg), "-nostdin", "-v", "error", "-protocol_whitelist", "file,pipe",
               "-i", str(source), "-map", "0:a:0", "-vn", "-ar", "16000", "-ac", "1",
               "-c:a", "pcm_s16le", "-rf64", "auto", str(wav)]
        result = subprocess.run(cmd, capture_output=True)
        if result.returncode:
            raise ValueError("Tonspur nicht lesbar")
        samples = list(intervals(turns, sf.info(wav).duration))
        for i, (start, end, label) in enumerate(samples, 1):
            if i == 1 or i % 10 == 0:
                notify(f"Abschnitt {i}/{len(samples)}")
            region = SimpleNamespace(start=start, end=end, speaker="ref")
            vector, length = voices.embedding(wav, SimpleNamespace(speaker_regions=[region]), "ref", root)
            if vector is None or length < 3:
                continue
            scores = sorted(((float(vector @ center), name) for name, center in centers.items()), reverse=True)
            score, name = scores[0]
            if name in blocked or score < 0.45 or (len(scores) > 1 and score - scores[1][0] < 0.10):
                continue
            if name not in best or score > best[name]["score"]:
                best[name] = dict(profile=name, score=score, vector=vector.tolist(), start=start,
                                  end=end, speaker=label, path=str(source))
    return best


def scan(folder, extensions, jobs, root, ffmpeg, progress):
    if not folder.is_dir():
        raise ValueError("Ordner nicht verfügbar.")
    entries = voices.profiles(jobs.parent / "voices.json")
    if not entries:
        raise ValueError("Zuerst ein Stimmprofil anlegen.")
    centers = {n: voices.unit(np.mean(list(values.values()), axis=0)) for n, values in entries.items()}
    issues, suggestions = [], []
    progress("Suche Transkripte und Aufnahmen …")
    media, linked = inventory(folder, set(extensions), issues)
    sources = {normalized(p): p for p in media}
    stored, exclusions = {}, defaultdict(set)
    owners = {key: name for name, samples in entries.items() for key in samples}
    for path in jobs.glob("*.transcript.json"):
        try:
            doc = json.loads(path.read_text())
            source = sources.get(normalized(doc["source_path"]))
            if source:
                turns = job_turns(doc)
                if turns and (source not in stored or doc.get("speaker_regions")):
                    stored[source] = turns
                for key, name in owners.items():
                    if key.startswith(doc["id"] + ":"):
                        exclusions[source].add(name)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
    seen = set()
    processed = skipped = 0
    for i, source in enumerate(sorted(media, key=lambda p: p not in linked), 1):
        def notify(stage):
            progress(f"{i}/{len(media)} · {stage} · {source.name}")
        notify("Prüfe Aufnahme")
        try:
            digest = fingerprint(source)
            if digest in seen:
                skipped += 1
                continue
            seen.add(digest)
            blocked = exclusions[source].copy()
            for key, owner in owners.items():
                if key.startswith(f"scan:{digest}:") or key == f"audio:{source.name} · {source.stat().st_size}":
                    blocked.add(owner)
            if len(blocked) == len(centers):
                skipped += 1
                continue
            docs = linked.get(source, [])
            transcript, turns = max(docs, key=lambda pair: len(pair[1]), default=(None, []))
            candidates = match_file(source, stored.get(source) or turns, centers, blocked, root, ffmpeg, notify)
            processed += 1
            for candidate in candidates.values():
                candidate.update(id=f"scan:{digest}:{candidate['start']:.3f}:{source.name}",
                                 title=str(source.relative_to(folder)),
                                 transcript=str(transcript.relative_to(folder)) if transcript else "")
                suggestions.append(candidate)
        except Exception as error:
            issues.append(f"{source.relative_to(folder)} · {str(error)[:200]}")
    return dict(matches=sorted(suggestions, key=lambda x: -x["score"]), issues=issues,
                processed=processed, skipped=skipped, linked=sum(map(len, linked.values())))
