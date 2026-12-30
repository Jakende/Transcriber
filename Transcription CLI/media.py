"""Media, transcription, preferences and playback."""
import json
import os
import subprocess
import sys
import tempfile
import threading
from dataclasses import asdict

import core as c
from core import MAC, ROOT, STATE, RES, STORE, JOBS, FORMATS, FF, Path, app, path, tool

EXT = app.SUPPORTED_EXTENSIONS | {".opus", ".aiff", ".aif", ".m4b", ".caf", ".amr", ".ac3", ".oga",
                                  ".mp2", ".wave", ".3g2", ".asf", ".ogv"}
WIN_RANGES = {"Automatisch": "auto", "Genau 2": "2-2", "2–4": "2-4", "4–6": "4-6", "5–8": "5-8", "6–10": "6-10"}
WIN_PRESETS = {"Locker – ähnliche Stimmen zusammen": .78, "Normal – ähnliche Stimmen eher zusammen": .60,
               "Streng – mehr Trennung": .45, "Sehr streng": .30}
PRESETS = dict(zip(("loose", "normal", "strict", "veryStrict"), WIN_PRESETS.values()))
OUTPUTS = {f: ("output" + ("Markdown" if f == "markdown" else f.upper())) if MAC else "format_" + f for f in FORMATS}
DEFAULTS = {"model": "turbo", "language": "de", "timecodes": True, "diarization": True,
            **{key: fmt == "markdown" for fmt, key in OUTPUTS.items()}}
if MAC:
    DEFAULTS.update(speakerRange="auto", exactCount=2, separation="normal", useSourceFolder=True,
                    showArchivedResults=False, podcastAutoTranscribe=True, outputFolderBookmark="",
                    podcastDownloadFolderBookmark="")
else:
    DEFAULTS.update(speaker_range_title="Automatisch", separation_title=list(WIN_PRESETS)[1],
                    use_source_folder=True, output_dir="")


@tool()
def settings():
    """Read effective platform preferences, allowed values and model choices."""
    saved = c.preferences()
    return {"values": {k: saved.get(k, v) for k, v in DEFAULTS.items()},
            "choices": {"language": ["de", "en", "auto"], "model": ["turbo", "medium", "small"],
                        **({"speakerRange": list(WIN_RANGES.values()) + ["exact"], "separation": list(PRESETS)}
                           if MAC else {"speaker_range_title": list(WIN_RANGES), "separation_title": list(WIN_PRESETS)})}}


@tool("write")
def settings_update(values: dict):
    """Update named preferences from settings. Restart the GUI to reload its preferences."""
    choices = settings()["choices"]
    for k, v in values.items():
        if k not in DEFAULTS or type(v) is not type(DEFAULTS[k]) or (k in choices and v not in choices[k]):
            raise ValueError(f"Invalid setting: {k}")
        if k == "exactCount" and not 1 <= v <= 100:
            raise ValueError("Invalid speaker count")
        if (k.endswith("Bookmark") or k == "output_dir") and v:
            if not path(v).is_dir():
                raise ValueError("Missing folder")
            values[k] = str(path(v))
    c.set_preferences(values)
    return settings()


@tool()
def diagnostics():
    """Report available engines, models, helpers, library and formats. No credentials."""
    models = RES / "models" if MAC else ROOT / "models"
    return {"platform": sys.platform, "library": str(ROOT), "jobs": len(list(JOBS.glob("*.transcript.json"))),
            "models": [p.name for p in models.glob("*")], "community": (ROOT / "community-1/config.yaml").is_file(),
            "tools": {name: str(p) if p and p.is_file() else None for name, p in app.TOOLS.items()},
            "engine": "whisper.cpp" if MAC else "openai-whisper", "formats": FORMATS,
            "extensions": sorted(EXT if MAC else app.SUPPORTED_EXTENSIONS),
            "report": "" if MAC else app.diagnostics_report()}


@tool()
def queue():
    """Read the persistent media queue, including podcast metadata."""
    return c.queue_items()


@tool("write")
def queue_update(add: list = [], remove: list = [], clear: bool = False):
    """Add local files/folders, remove paths or clear the persisted queue. Does not delete files."""
    drop = {str(path(p)) for p in remove}
    rows = {} if clear else {row["path"]: row for row in queue() if row["path"] not in drop}
    registry = STORE.podcast_records()
    for source in expand(add):
        item = {"path": str(source), "podcast": registry.get(str(source))}
        rows.setdefault(str(source), item)
    c.set_queue(list(rows.values()))
    return queue()


def expand(files):
    extensions = EXT if MAC else app.SUPPORTED_EXTENSIONS
    found = {}
    for value in files:
        p = path(value)
        if p.is_dir():
            for child in sorted(p.rglob("*")):
                if child.is_file() and child.suffix.lower() in extensions and not child.is_symlink() and not child.name.startswith("."):
                    found[child] = None
        elif p.is_file() and p.suffix.lower() in extensions:
            found[p] = None
        else:
            raise ValueError(f"Unsupported or missing file: {p}")
    return list(found)


def mac_transcribe(sources, options, extra, prompt, replacements):
    command = [sys.executable, "-B", str(RES / "transcribe_bulk.py"), "--resource-root", str(RES),
               "--state-dir", str(JOBS), "--language", options.language, "--model", options.model,
               "--speaker-range", options.speaker_range, "--cluster-threshold", str(options.cluster_threshold)]
    if options.output_dir:
        command += ["--output-dir", str(options.output_dir)]
    for fmt in options.formats:
        command += ["--format", fmt]
    if options.include_timecodes:
        command.append("--timecodes")
    if options.diarize:
        command.append("--diarize")
    if prompt:
        command += ["--prompt", prompt]
    for k, v in replacements.items():
        command += ["--replace", f"{k}={v}"]
    for file in sources:
        command += ["--file", str(file)]
    events = []
    with tempfile.TemporaryDirectory() as work:
        meta = Path(work) / "meta.json"
        c.save(meta, extra)
        command += ["--source-metadata-file", str(meta)]
        with subprocess.Popen(command, stdout=subprocess.PIPE, text=True, encoding="utf-8") as p:
            for line in p.stdout:
                try:
                    event = json.loads(line)
                except ValueError:
                    c.progress(line)
                    continue
                if event["type"] in ("result", "warning", "file_error", "fatal_error", "batch_complete"):
                    if event["type"] == "result":
                        event["id"] = Path(event["document_path"]).name.removesuffix(".transcript.json")
                    events.append(event)
                c.progress(event.get("message", event["type"]))
            if p.wait():
                raise RuntimeError(str(events[-5:]) or "Transcription failed")
    return events


@tool("write", slow=True)
def transcribe(files: list = [], model: str = "", language: str = "", speakers: str = "",
               threshold: float = 0.0, formats: list = [], timecodes: str = "default", directory: str = "",
               prompt: str = "", replacements: dict = {}, consume_queue: bool = False):
    """Transcribe paths/folders, or the queue if omitted. speakers: off, auto, 1, 2, 2-4 etc.
    Models: turbo, medium, small. Language: de, en, auto. timecodes: default/on/off.
    Mac supports prompt and replacements. Windows may download uncached models on first use."""
    prefs = settings()["values"]
    options = app.TranscriptionOptions()
    options.model = model or prefs["model"]
    options.language = language or prefs["language"]
    if options.model not in ("turbo", "medium", "small") or options.language not in ("de", "en", "auto"):
        raise ValueError("Unknown model or language")
    if timecodes not in ("default", "on", "off"):
        raise ValueError("Invalid timecodes")
    options.include_timecodes = prefs["timecodes"] if timecodes == "default" else timecodes == "on"
    if MAC:
        selected = prefs["speakerRange"]
        if selected == "exact":
            selected = str(prefs["exactCount"])
        options.cluster_threshold = threshold or PRESETS[prefs["separation"]]
    else:
        selected = WIN_RANGES[prefs["speaker_range_title"]]
        options.cluster_threshold = threshold or WIN_PRESETS[prefs["separation_title"]]
    speakers = speakers or (selected if prefs["diarization"] else "off")
    options.diarize = speakers != "off"
    if speakers not in ("off", "auto"):
        parts = speakers.split("-")
        if len(parts) > 2 or not 1 <= int(parts[0]) <= int(parts[-1]) <= 100:
            raise ValueError("Invalid speaker range")
        options.speaker_range = f"{int(parts[0])}-{int(parts[-1])}"
    options.formats = set(formats or [k for k, v in OUTPUTS.items() if prefs[v]])
    if not options.formats or options.formats - set(FORMATS) or not 0 < options.cluster_threshold <= 1:
        raise ValueError("Invalid formats or threshold")
    if not directory and not prefs.get("useSourceFolder" if MAC else "use_source_folder"):
        directory = prefs["outputFolderBookmark" if MAC else "output_dir"]
        if not directory:
            raise ValueError("Choose output directory")
    if directory:
        options.output_dir = path(directory)
        if not options.output_dir.is_dir():
            raise ValueError("Output directory must exist")
    pending = {item["path"]: item.get("podcast") for item in queue()}
    sources = expand(files or list(pending))
    if not sources:
        raise ValueError("No media")
    registry = STORE.podcast_records()
    metadata = {str(p): pending.get(str(p)) or registry.get(str(p)) for p in sources}
    if MAC:
        terms = c.terms()
        initial = prompt or (("Wichtige Namen und Fachbegriffe: " + ", ".join(terms))[:1000] if terms else "")
        events = mac_transcribe(sources, options, {k: v for k, v in metadata.items() if v}, initial, replacements)
    else:
        if prompt or replacements:
            raise ValueError("Use glossary_update or edit for Windows")
        if c.IS_MCP and "network" not in c.ACCESS:
            raise PermissionError("Windows model loading requires --network")
        worker = app.Transcriber(lambda msg, level: c.progress(msg), lambda pct, msg: c.progress(f"{pct}% {msg}"))
        worker.load_model(options.model)
        events = []
        for source in sources:
            try:
                item = app.QueueItem(str(source), metadata[str(source)])
                row = worker.transcribe_one(item, options, STORE, threading.Event())
                events.append(dict(type="result", id=row.document_id, source_path=str(source), outputs=row.outputs))
            except Exception as exc:
                events.append(dict(type="file_error", source_path=str(source), message=str(exc)))
        if not any(e["type"] == "result" for e in events):
            raise RuntimeError(str(events))
    if consume_queue:
        queue_update(remove=[e["source_path"] for e in events if e["type"] == "result"])
    return events


@tool()
def downloads():
    """List downloaded podcast metadata indexed by source path."""
    return STORE.podcast_records()


@tool("network")
def feed(url: str, offset: int = 0, limit: int = 50, index_id: int = 0):
    """Read an HTTPS podcast feed and episode IDs."""
    data = asdict(app.load_rss_feed(url, index_id or None))
    data["episodes"] = c.page(data["episodes"], offset, limit)
    return data


@tool("network")
def podcast_search(query: str):
    """Search Podcast Index using configured credentials."""
    if MAC:
        pair = c.bridge("credentials")
        key, secret = pair.get("key"), pair.get("secret")
    else:
        key, secret = app.load_podcast_credentials()
    if not key or not secret:
        raise ValueError("Missing Podcast Index credentials")
    return app.podcast_index_search(query, key, secret)


@tool("write", "private")
def credentials_save(clear: bool = False):
    """Store PODCAST_INDEX_KEY and PODCAST_INDEX_SECRET from environment in OS credential store or clear."""
    pair = {"key": "" if clear else os.environ["PODCAST_INDEX_KEY"],
            "secret": "" if clear else os.environ["PODCAST_INDEX_SECRET"]}
    if MAC:
        c.bridge("credentials-save", pair)
    else:
        app.save_podcast_credentials(**pair)
    return {"configured": not clear}


@tool("network")
def youtube_info(url: str):
    """Inspect one YouTube URL."""
    return app.inspect_youtube(url)


@tool("network", "write", slow=True)
def download(url: str, directory: str, episode_ids: list = [], keep_video: bool = False,
             enqueue: bool = True, transcribe_now: bool = False, index_id: int = 0):
    """Download selected RSS episode IDs or one YouTube URL (no IDs). Optional video, queue and transcription."""
    folder = path(directory)
    if not folder.is_dir():
        raise ValueError("Choose a mounted, writable directory")
    items, video = [], None
    if episode_ids:
        podcast = app.load_rss_feed(url, index_id or None)
        episodes = {e.id: e for e in podcast.episodes}
        if set(episode_ids) - set(episodes):
            raise ValueError("Unknown episode")
        for key in dict.fromkeys(episode_ids):
            with tempfile.TemporaryDirectory(dir=folder) as temp:
                item = app.download_podcast_episode(podcast, episodes[key], Path(temp))
                dest = app.available_path(folder, item.source.stem, ".mp3" if MAC else item.source.suffix)
                if MAC:
                    audio = Path(temp) / "converted" / "audio.mp3"
                    audio.parent.mkdir()
                    subprocess.run([FF, "-v", "error", "-nostdin", "-i", item.path, "-map", "0:a:0", "-vn",
                                    "-c:a", "copy" if item.source.suffix.lower() == ".mp3" else "libmp3lame", audio], check=True)
                    audio.rename(dest)
                else:
                    item.source.rename(dest)
                item.path = str(dest)
                STORE.register_podcast(dest, item.podcast)
                items.append(item)
    else:
        item, video = app.download_youtube(url, folder, keep_video)
        items.append(item)
    files = [item.path for item in items]
    if enqueue:
        queue_update(add=files)
    return {"files": files, "video": str(video) if video else None,
            "results": transcribe(files=files, consume_queue=enqueue) if transcribe_now else []}


@tool("desktop", slow=True)
def play(file: str, start: float = 0, seconds: float = 10, speed: float = 1, loop: bool = False):
    """Play a local clip from start (seconds), with speed 0.5 to 2. Stop using task_cancel or Ctrl-C."""
    source = path(file)
    if not source.is_file() or start < 0 or seconds <= 0 or not .5 <= speed <= 2:
        raise ValueError("Invalid media or interval")
    import time
    paused, position, end = False, start, start + seconds
    with tempfile.TemporaryDirectory() as temp:
        wav = Path(temp) / "preview.wav"
        while position < end:
            proc = None
            if not paused:
                subprocess.run([FF, "-y", "-nostdin", "-v", "error", "-ss", str(position), "-i", source,
                                "-t", str(end-position), "-vn", "-af", f"atempo={speed}", wav], check=True)
                if wav.stat().st_size < 128:
                    raise ValueError("Empty audio interval")
                proc = subprocess.Popen(["/usr/bin/afplay", wav] if MAC else
                                        [app.TOOLS["ffplay"], "-nostats", "-loglevel", "error", "-nodisp", "-autoexit", wav])
            since = time.monotonic()
            try:
                while proc is None or proc.poll() is None:
                    time.sleep(.1)
                    commands = sorted(c.LOG.parent.glob("play-*.json")) if c.LOG else []
                    if not commands:
                        continue
                    if not paused:
                        position += (time.monotonic() - since) * speed
                    for message in commands:
                        command = c.read(message)
                        message.unlink()
                        action = command["action"]
                        if action == "stop":
                            return {"stopped": True}
                        if action == "seek":
                            position = max(start, min(end, command["value"]))
                        if action == "speed":
                            speed = command["value"]
                        if action in ("pause", "resume"):
                            paused = action == "pause"
                    break
                else:
                    if proc.returncode:
                        raise RuntimeError("Playback failed")
                    position = start if loop else end
            finally:
                if proc is not None and proc.poll() is None:
                    proc.terminate()
                    proc.wait()
    return {"played": str(source)}


@tool("desktop")
def reveal(file: str):
    """Reveal a local file in Finder or Explorer."""
    source = path(file)
    if not source.is_file():
        raise FileNotFoundError(source)
    subprocess.Popen(["/usr/bin/open", "-R", source] if MAC else ["explorer.exe", "/select,", str(source)])
    return {"file": str(source)}


@tool("desktop")
def playback_control(task: str, action: str, value: float = 0):
    """Control a background play task. Use pause, resume, seek (absolute seconds), speed (0.5-2), or stop."""
    p = STATE / "Tasks" / c.identifier(task)
    status = c.read(p / "status.json", {})
    if status.get("command") != "play" or status.get("state") not in {"starting", "running"}:
        raise ValueError("No active playback")
    if action not in ("pause", "resume", "seek", "speed", "stop") or (action == "speed" and not .5 <= value <= 2):
        raise ValueError("Invalid playback control")
    import time
    c.save(p / f"play-{time.time_ns()}.json", {"action": action, "value": value})
    return {"requested": action}
