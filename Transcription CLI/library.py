"""Transcript library, multi-operation edits and export."""
import hashlib
import math
import uuid
from datetime import datetime, timezone

import core as c
from core import tool, app, document, Path, JOBS, STATE, job_file, read, save, confirm, path


def revision(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def summary(file, data, archived):
    source = Path(data["source_path"])
    return dict(id=file.name.removesuffix(".transcript.json"), source=str(source), missing=not source.is_file(),
                archived=c.archive_key(file) in archived, created=data.get("created"), outputs=data.get("outputs", {}),
                model=data.get("model"), language=data.get("language"), speakers=data.get("speaker_names", {}),
                segments=len(data["segments"]))


@tool()
def results(query: str = "", archived: str = "all", missing_only: bool = False, full_text: bool = False,
            offset: int = 0, limit: int = 50):
    """List/search transcripts by path and speaker, optionally text. archived: all, active or archived."""
    if archived not in ("all", "active", "archived"):
        raise ValueError("Invalid archive filter")
    items, issues, hidden = [], [], c.archived()
    for file in sorted(JOBS.glob("*.transcript.json"), key=lambda f: f.stat().st_mtime, reverse=True):
        if file.is_symlink():
            continue
        try:
            data = read(file)
            row = summary(file, data, hidden)
            if archived != "all" and row["archived"] != (archived == "archived"):
                continue
            text = row["source"] + " " + str(row["speakers"])
            if full_text:
                text += " " + " ".join(seg["text"] for seg in data["segments"])
            if query.casefold() in text.casefold() and (not missing_only or row["missing"]):
                items.append(row)
        except (OSError, KeyError, TypeError, ValueError) as error:
            issues.append([file.name, str(error)])
    return dict(c.page(items, offset, limit), issues=issues)


@tool()
def transcript(id: str, offset: int = 0, limit: int = 100, regions: bool = False, query: str = "", speaker: str = ""):
    """Read metadata, speaker suggestions and paginated segments. regions=true includes original speaker intervals."""
    file = job_file(id)
    raw = file.read_bytes()
    data = c.json.loads(raw)
    if not regions:
        data.pop("speaker_regions", None)
    matches = [s for s in data.pop("segments") if query.casefold() in s["text"].casefold()
               and (not speaker or speaker == s.get("speaker"))]
    return dict(data, revision=hashlib.sha256(raw).hexdigest(), segments=c.page(matches, offset, limit))


@tool("write")
def archive(ids: list, restore: bool = False):
    """Archive or unarchive selected transcript IDs. Does not change media or exports."""
    keys = {c.archive_key(job_file(i)) for i in ids}
    old = c.archived()
    new = old - keys if restore else old | keys
    c.set_archived(new)
    batch = STATE / "archive.json"
    if batch.exists():
        save(batch, sorted(set(read(batch)) - keys))
    return {"changed": len(new ^ old)}


@tool("write")
def archive_missing(confirm: bool = False, undo: bool = False):
    """Preview missing sources including disconnected drives. Confirm to archive all or undo last CLI batch."""
    old = c.archived()
    batch = STATE / "archive.json"
    if undo:
        keys = set(read(batch, [])) & old
        if confirm:
            c.set_archived(old - keys)
            save(batch, [])
    else:
        keys = {c.archive_key(job_file(r["id"])) for r in results(archived="active", missing_only=True, limit=10**9)["items"]}
        if confirm and keys:
            save(batch, sorted(keys))
            c.set_archived(old | keys)
    return {"count": len(keys), "applied": confirm, "undo": undo}


@tool("write", slow=True)
def relink(folder: str, confirm: bool = False):
    """Find missing media and adjacent exports recursively. Preview unless confirmed. Makes backups."""
    from transcription_backend.relink import repair
    return repair(JOBS, path(folder), c.FF, apply=confirm, progress=c.progress)


@tool("write")
def trash(id: str, confirm: bool, restore: bool = False):
    """Move internal transcript to recoverable CLI trash, or restore. Never deletes original files."""
    c.confirm(confirm)
    saved = STATE / "Trash" / (c.identifier(id) + ".transcript.json")
    saved.parent.mkdir(exist_ok=True)
    file = JOBS / saved.name
    src, dest = (saved, file) if restore else (job_file(id), saved)
    if dest.exists() or src.is_symlink():
        raise ValueError("Conflicting document")
    src.rename(dest)
    return {"id": id, "restored": restore}


@tool()
def trash_list():
    """List records recoverable through trash(restore=true)."""
    return [f.name.removesuffix(".transcript.json") for f in (STATE / "Trash").glob("*.transcript.json")]


@tool("write")
def import_vtt(file: str, audio: str = "", language: str = "de"):
    """Import WebVTT with optional local recording. Returns new transcript ID."""
    src = path(file)
    if src.suffix.lower() != ".vtt" or (audio and not path(audio).is_file()):
        raise ValueError("Provide a VTT and an existing audio file")
    doc = app.parse_vtt(src, path(audio) if audio else None)
    doc.language = language
    document.write_document(doc, JOBS)
    return {"id": doc.id, "segments": len(doc.segments)}


def commit(file, doc, expected, direction="edit"):
    hist = STATE / "History" / file.name
    current = read(file)
    if revision(file) != expected or current["id"] != doc.id:
        raise ValueError("Transcript changed. Read the current revision first.")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
    save(hist / ("redo" if direction == "undo" else "undo") / (stamp + ".json"), current)
    save(file, doc.to_dict())
    if direction == "edit":
        for previous in (hist / "redo").glob("*.json"):
            previous.unlink()
    return {"id": doc.id, "revision": revision(file), "segments": len(doc.segments)}


@tool("write")
def history(id: str, action: str = "list", expected: str = ""):
    """List, undo or redo CLI edits. Optionally require the revision returned by transcript."""
    file = job_file(id)
    folder = STATE / "History" / file.name
    stacks = {k: sorted((folder / k).glob("*.json")) for k in ("undo", "redo")}
    if action == "list":
        return {k: [f.stem for f in files] for k, files in stacks.items()}
    if not stacks.get(action):
        raise ValueError("No matching history")
    prev = stacks[action][-1]
    result = commit(file, document.read_document(prev), expected or revision(file), action)
    prev.unlink()
    return result


def apply(doc, op):
    kind = op["op"]
    ids = {s.id: s for s in doc.segments}
    if kind in ("set", "split", "merge", "delete"):
        seg = ids[op["segment"]]
        before = len(ids)
        if kind == "set":
            for k in ("start", "end", "speaker", "language", "text"):
                if k in op:
                    setattr(seg, k, op[k])
        elif kind == "delete":
            doc.segments.remove(seg)
        else:
            (app.split_segment if kind == "split" else app.merge_segment_with_next)(doc, seg.id)
            if len(doc.segments) == before:
                raise ValueError("Cannot split/merge this segment")
    elif kind == "insert":
        doc.segments.append(app.TranscriptSegment(str(uuid.uuid4()), op["start"], op["end"], op["text"],
                                                  op.get("speaker"), op.get("language")))
        doc.segments.sort(key=lambda s: s.start)
    elif kind == "assign":
        selected = op.get("segments", list(ids))
        for key in selected:
            if not op.get("only_empty") or not ids[key].speaker:
                ids[key].speaker = op["speaker"]
    elif kind == "name":
        doc.speaker_names[op["speaker"]] = op["name"]
        doc.speaker_suggestions.pop(op["speaker"], None)
    elif kind == "merge_speakers":
        if op["source"] == op["target"] or not {op["source"], op["target"]} <= set(app.speaker_labels(doc)):
            raise ValueError("Select two different existing speakers")
        app.merge_speakers(doc, op["source"], op["target"])
        doc.speaker_suggestions.pop(op["source"], None)
    elif kind == "replace":
        app.replace_terms(doc, op["replacements"])
    elif kind == "detect_languages":
        app.annotate_segment_languages(doc)
    elif kind == "metadata":
        for key in ("language", "timecodes", "fps_timecode", "podcast"):
            if key in op:
                setattr(doc, key, op[key])
    else:
        raise ValueError(f"Unknown edit operation {kind}")


@tool("write")
def edit(id: str, operations: list, expected: str = "", preview: bool = False):
    """Apply ordered edits. Each object has op: set/split/merge/delete (+segment ID), insert, assign, name,
    merge_speakers, replace, metadata or detect_languages. Pass expected revision for conflict detection.
    Set accepts text, start/end seconds, speaker, language. Export separately to update output files."""
    file = job_file(id)
    original = expected or revision(file)
    doc = document.read_document(file)
    for op in operations:
        apply(doc, op)
    if not doc.segments or not operations or type(doc.fps_timecode) is not int or doc.fps_timecode < 1:
        raise ValueError("Empty edit or invalid frame rate")
    if type(doc.timecodes) is not bool or not isinstance(doc.language, str) or not isinstance(doc.podcast, (dict, type(None))):
        raise ValueError("Invalid metadata")
    for s in doc.segments:
        if not (0 <= s.start < s.end and math.isfinite(s.end) and isinstance(s.text, str)
                and isinstance(s.speaker, (str, type(None))) and isinstance(s.language, (str, type(None)))):
            raise ValueError("Invalid segment")
        if s.speaker:
            doc.speaker_names.setdefault(s.speaker, s.speaker)
    if doc.podcast is not None:
        for key in ("feed_url", "show_title", "episode_title", "downloaded_at", "audio_url", "categories"):
            if not isinstance(doc.podcast.get(key), list if key == "categories" else str):
                raise ValueError(f"Missing podcast field {key}")
    if not all(isinstance(v, str) and v.strip() for v in doc.speaker_names.values()):
        raise ValueError("Invalid speaker name")
    doc.diarization = bool(doc.speaker_names)
    return doc.to_dict() if preview else commit(file, doc, original)


@tool("write")
def export(id: str, directory: str = "", formats: list = [], refresh: bool = False):
    """Export markdown/vtt/srt/txt/csv without collisions. refresh=true overwrites existing linked exports."""
    file = job_file(id)
    version = revision(file)
    doc = document.read_document(file)
    if set(formats) - set(c.FORMATS):
        raise ValueError("Unknown format")
    if refresh:
        if directory:
            raise ValueError("Refresh uses existing paths")
        for fmt, target in doc.outputs.items():
            if Path(target).suffix.lower() != document.FORMATS[fmt] or Path(target).resolve() == doc.source.resolve():
                raise ValueError("Unsafe export path")
        return document.render_existing_outputs(doc, set(formats))
    old = doc.outputs.copy()
    outputs = document.render_outputs(doc, path(directory) if directory else doc.source.parent, set(formats or ["markdown"]))
    doc.outputs = {**old, **outputs}
    return dict(commit(file, doc, version), outputs=outputs)


@tool()
def glossary():
    """List confirmed dictionary terms."""
    return c.terms()


@tool("write")
def glossary_update(add: list = [], remove: list = [], import_file: str = "", export_file: str = ""):
    """Add/remove terms, import UTF-8 lines or export a new UTF-8 text file."""
    values = set(c.terms()) | set(add)
    if import_file:
        values.update(path(import_file).read_text(encoding="utf-8-sig").splitlines())
    c.set_terms(values - set(remove))
    if export_file:
        with path(export_file).open("x", encoding="utf-8") as out:
            out.write("\n".join(c.terms()) + "\n")
    return c.terms()


@tool(slow=True)
def glossary_candidates(id: str):
    """Extract suggested names and terms from a stored transcript."""
    return app.glossary_candidates(document.read_document(job_file(id)))


@tool()
def backups(id: str, version: str = ""):
    """List GUI backup versions or fetch a specific snapshot by its timestamp."""
    file = job_file(id)
    versions = {p.stem: p for p in (c.ROOT / "Backups" / file.name).glob("*.json") if not p.is_symlink()}
    return read(versions[version]) if version else sorted(versions, reverse=True)


@tool("write")
def restore_backup(id: str, version: str, confirm: bool):
    """Restore a GUI backup into the library with CLI undo history."""
    c.confirm(confirm)
    file = job_file(id)
    expected = revision(file)
    doc = app.TranscriptDocument.from_dict(backups(id, version))
    return commit(file, doc, expected)


@tool("write")
def queue_order(files: list):
    """Reorder the queue using all existing paths exactly once."""
    rows = {r["path"]: r for r in c.queue_items()}
    if len(files) != len(rows) or set(files) != set(rows):
        raise ValueError("Provide all current paths exactly once")
    c.set_queue([rows[p] for p in files])
    return c.queue_items()


@tool("desktop")
def desktop_status():
    """Fetch running desktop app activity, progress, open editors and selected files."""
    return desktop_request("status", "")


@tool("desktop", "write")
def desktop(action: str, id: str = ""):
    """Running app: refresh library/queue, open a transcript by ID, start GUI queue, cancel or clear_log."""
    if action not in ("refresh", "open", "start", "cancel", "clear_log"):
        raise ValueError("Invalid desktop action")
    if action == "open":
        job_file(id)
    return desktop_request(action, id)


def desktop_request(action, id):
    import time
    folder = STATE / "Bridge"
    folder.mkdir(exist_ok=True)
    token = str(uuid.uuid4())
    request = folder / "request.json"
    reply = folder / (token + ".json")
    with c.lock(folder / "bridge.lock"):
        save(request, {"action": action, "id": id, "token": token, "expires": time.time() + 8})
        try:
            for _ in range(90):
                time.sleep(.1)
                if reply.exists():
                    response = read(reply)
                    if "error" in response:
                        raise ValueError(response["error"])
                    return response
            raise TimeoutError("No desktop response. Start the updated app with its main window open.")
        finally:
            request.unlink(missing_ok=True)
            reply.unlink(missing_ok=True)
