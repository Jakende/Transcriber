"""Repair missing library paths without changing the selected media or exports."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unicodedata
from collections import defaultdict


def key(name):
    return unicodedata.normalize("NFC", name).casefold()


def duration(path, ffmpeg):
    probe = subprocess.run([str(ffmpeg), "-nostdin", "-hide_banner", "-protocol_whitelist",
                            "file,pipe", "-i", str(path)], capture_output=True, timeout=20)
    text = probe.stderr.decode(errors="replace")
    found = re.search(r"Duration: (\d+):(\d+):([\d.]+)", text)
    if found and "Audio:" in text:
        return int(found[1]) * 3600 + int(found[2]) * 60 + float(found[3])
    return 0


def replace(path, original, data, backup):
    # Keep the original timestamps used by the results list.
    stat = path.stat()
    backup.mkdir(mode=0o700, parents=True, exist_ok=True)
    shutil.copy2(path, backup / path.name)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        temp = Path(out.name)
        out.write(json.dumps(data, ensure_ascii=False, indent=2).encode())
    try:
        os.utime(temp, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        if path.read_bytes() != original:
            raise ValueError("Zwischenzeitlich geändert")
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def repair(jobs, folder, ffmpeg, apply=True, progress=lambda _: None):
    if not folder.is_dir():
        raise ValueError("Ordner nicht erreichbar.")
    index = defaultdict(list)
    for directory, dirs, names in os.walk(folder):
        dirs[:] = [d for d in dirs if not d.startswith(".") and not d.endswith(".app")]
        for name in names:
            item = Path(directory) / name
            if not name.startswith(".") and not item.is_symlink() and item.is_file():
                index[key(name)].append(item)
    changes, issues = [], []
    backup = jobs.parent / "LinkBackups"
    if apply:
        backup.mkdir(exist_ok=True)
        backup = Path(tempfile.mkdtemp(dir=backup))
    registry = jobs.parent / "PodcastDownloads.json"
    old = registry.read_bytes() if registry.exists() else b"{}"
    records = json.loads(old)
    added = 0
    for job in sorted(jobs.glob("*.transcript.json")):
        try:
            original = job.read_bytes()
            doc = json.loads(original)
            source = Path(doc["source_path"])
            if source.exists():
                continue
            candidates = index.get(key(source.name), [])
            if not candidates:
                continue
            if len(candidates) != 1:
                issues.append(source.name + " · mehrdeutig")
                continue
            target = candidates[0]
            progress(target.name)
            end = max((s["end"] for s in doc["segments"]), default=0)
            length = duration(target, ffmpeg)
            # Some old Whisper jobs have a padded last segment. Require additional
            # independent evidence before accepting that discrepancy.
            if not end or length <= 0 or length < end - 30 or length > end + max(20, end * 0.05):
                issues.append(f"{source.name} · Dauer prüfen ({length:.1f} / {end:.1f} s)")
                continue
            updates = {}
            verified = False
            for fmt, value in doc.get("outputs", {}).items():
                output = Path(value)
                if output.exists():
                    continue
                nearby = [f for f in index.get(key(output.name), []) if f.parent == target.parent]
                if len(nearby) != 1:
                    continue
                if fmt == "markdown":
                    text = nearby[0].read_text(encoding="utf-8-sig")
                    header = re.search(r"(?m)^source_file: *(.+)$", text)
                    if header and key(header[1].strip().strip('"').strip("'")) != key(source.name):
                        continue
                    excerpts = sorted((s["text"].strip() for s in doc["segments"]), key=len, reverse=True)[:3]
                    if not any(t and key(t) in key(text) for t in excerpts):
                        continue
                    verified = bool(header and doc.get("created") and doc["created"] in text[:180])
                updates[fmt] = str(nearby[0])
            if length < end - 2 and not verified:
                issues.append(source.name + " · abweichende Dauer")
                continue
            doc["source_path"] = str(target)
            doc["outputs"].update(updates)
            if apply:
                replace(job, original, doc, backup)
            changes.append(dict(job=job.name, source=str(target), previous=str(source), outputs=updates))
            if str(source) in records and str(target) not in records:
                records[str(target)] = records[str(source)]
                added += 1
        except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as exc:
            issues.append(f"{job.name} · {exc}")
    if apply and added:
        replace(registry, old, records, backup)
    report = dict(changes=changes, issues=issues, registry=added)
    if apply:
        (backup / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
    return report
