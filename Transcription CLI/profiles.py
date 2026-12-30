"""macOS voice library. Only confirmed operations persist embeddings."""
import copy
import json
import math
import re

import core as c
from core import STATE, ROOT, RES, JOBS, tool, confirm, read, save, path, job_file
from media import EXT

FILE = ROOT / "voices.json"
MODEL = "voxceleb_resnet293_LM.onnx"
MODELS = RES / "models/speaker"


def validate(data):
    seen = set()
    for name, samples in data.items():
        if not name or len(name) > 60 or name != name.strip() or not name.isprintable() or re.fullmatch(r"Sprecher [0-9]+", name):
            raise ValueError("Invalid profile name")
        if not samples:
            raise ValueError("A profile needs a reference")
        for key, vector in samples.items():
            if not key or key in seen or len(vector) != 256 or not all(math.isfinite(x) and abs(x) <= 1.001 for x in vector):
                raise ValueError("Invalid or duplicate reference")
            if not .99 <= sum(v*v for v in vector) <= 1.01:
                raise ValueError("Invalid vector length")
            seen.add(key)


def write(before, after):
    validate(after)
    with c.lock(FILE.with_suffix(".lock")):
        if read(FILE, {}) != before:
            raise ValueError("Voice library changed. Review again.")
        save(FILE, after)
    return voice_list()


@tool()
def voice_list():
    """List local profile names and reference keys. Never returns raw embeddings."""
    return {name: sorted(samples) for name, samples in read(FILE, {}).items()}


def reference_rows(doc):
    groups = {}
    for turn in doc.get("speaker_regions") or doc["segments"]:
        speaker = turn.get("speaker") or ""
        groups.setdefault(speaker, [])
        if turn["start"] >= 0 and turn["end"] - turn["start"] >= 1.5:
            groups[speaker].append({"start": turn["start"], "end": turn["end"]})
    for speaker, clips in groups.items():
        if not speaker and len(groups) > 1:
            continue
        yield {"id": doc["id"] + ":" + speaker, "speaker": speaker,
               "name": doc.get("speaker_names", {}).get(speaker, ""), "path": doc["source_path"],
               "clips": sorted(clips, key=lambda x: x["start"] - x["end"])[:3]}


@tool()
def voice_references(id: str = "", query: str = "", offset: int = 0, limit: int = 40):
    """List candidate speaker clips from one transcript or all including archives. Use play before confirming."""
    owners = {key: name for name, keys in voice_list().items() for key in keys}
    items = []
    for file in [job_file(id)] if id else sorted(JOBS.glob("*.transcript.json")):
        if file.is_symlink():
            continue
        for row in reference_rows(read(file)):
            if query.casefold() in (row["path"] + " " + row["name"]).casefold():
                items.append(dict(row, profile=owners.get(row["id"]), available=c.Path(row["path"]).is_file()))
    return c.page(items, offset, limit)


@tool("write", slow=True)
def voice_enroll(name: str, references: list, confirm: bool, move: bool = False):
    """Create/improve a profile with explicitly confirmed references. Each object has id (transcript ID)
    and speaker (label), or file and optional start/end seconds for a single voice. move reassigns references."""
    c.confirm(confirm)
    from transcription_backend import voices
    before = read(FILE, {})
    next_profiles = copy.deepcopy(before)
    items = []
    for ref in references:
        if "file" in ref:
            src = path(ref["file"])
            start = ref.get("start", 0)
            end = ref.get("end", start + 8)
            key = f"audio:{src.name} · {src.stat().st_size}"
            if start or end != 8:
                key += f":{start}-{end}"
            item = {"id": key, "path": str(src), "clips": [{"start": start, "end": end}]}
        else:
            doc = read(job_file(ref["id"]))
            candidates = {row["speaker"]: row for row in reference_rows(doc)}
            item = candidates[ref["speaker"]]
        for owner, samples in next_profiles.items():
            if item["id"] in samples:
                if owner == name or not move:
                    raise ValueError(f"Reference already assigned to {owner}")
                del samples[item["id"]]
        items.append(item)
    if not items or len({i["id"] for i in items}) != len(items):
        raise ValueError("Choose distinct references")
    vectors = voices.extract_references(items, MODELS, c.FF, lambda i, n: c.progress(f"{i}/{n}"))
    next_profiles.setdefault(name, {}).update(vectors)
    return write(before, {k: v for k, v in next_profiles.items() if v})


@tool("write")
def voice_manage(action: str, name: str, confirm: bool, target: str = "", keys: list = []):
    """Explicitly rename, merge into target, remove selected reference keys, or delete a profile."""
    c.confirm(confirm)
    before = read(FILE, {})
    after = copy.deepcopy(before)
    samples = after.pop(name)
    if action == "rename" and target not in before:
        after[target] = samples
    elif action == "merge" and target in after:
        after[target].update(samples)
    elif action == "remove" and keys:
        for key in keys:
            del samples[key]
        if samples:
            after[name] = samples
    elif action != "delete":
        raise ValueError("Invalid operation or target")
    return write(before, after)


@tool("write", "private")
def voice_transfer(file: str, action: str, confirm: bool):
    """Import or export a macOS profile archive. Contains sensitive embeddings. Requires --private."""
    c.confirm(confirm)
    current = read(FILE, {})
    if action == "export":
        with path(file).open("x", encoding="utf-8") as out:
            json.dump({"model": MODEL, "profiles": current}, out)
        return {"count": len(current)}
    data = read(path(file))
    if action != "import" or data["model"] != MODEL or not data["profiles"]:
        raise ValueError("Incompatible voice archive")
    validate(data["profiles"])
    after = copy.deepcopy(current)
    for name, refs in data["profiles"].items():
        for key, value in refs.items():
            if after.setdefault(name, {}).get(key, value) != value:
                raise ValueError("Conflicting reference")
            after[name][key] = value
    return write(current, after)


@tool(slow=True)
def voice_scan(folder: str):
    """Compare local audio and nearby transcripts with all profiles. No enrollment. Returns reviewable matches."""
    from transcription_backend.voice_scan import scan
    report = scan(path(folder), [x[1:] for x in EXT], JOBS, MODELS, c.FF, c.progress)
    for row in report["matches"]:
        row.pop("vector")
    return report


@tool("write", slow=True)
def voice_confirm(references: list, confirm: bool):
    """Bulk confirm selected voice_scan rows. Supply each full match object including profile, path and id."""
    c.confirm(confirm)
    from transcription_backend.voice_scan import fingerprint, match_file
    from transcription_backend import voices
    import numpy as np
    before = read(FILE, {})
    after = copy.deepcopy(before)
    centers = {n: voices.unit(np.mean(list(v.values()), axis=0)) for n, v in before.items()}
    if not references:
        raise ValueError("Choose matches")
    for row in references:
        source = path(row["path"])
        digest = fingerprint(source)
        name = row["profile"]
        expected = f"scan:{digest}:{row['start']:.3f}:{source.name}"
        if row["id"] != expected or any(k.startswith(f"scan:{digest}:") for k in after[name]):
            raise ValueError("Changed source or duplicate reference")
        turns = [(row["start"], row["end"], row["speaker"] or "sample")]
        result = match_file(source, turns, centers, set(), MODELS, c.FF, c.progress)
        if name not in result or result[name]["start"] != row["start"]:
            raise ValueError("Voice match changed. Scan again.")
        after[name][expected] = result[name]["vector"]
    return write(before, after)
