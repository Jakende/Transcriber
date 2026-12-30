"""Common state, typed tool registry and platform adapters."""
import contextlib
import inspect
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from subprocess import run

HERE = Path(__file__).resolve().parent
MAC = sys.platform == "darwin"
FROZEN = getattr(sys, "frozen", False)
RES = Path(os.environ.get("TRANSCRIPTION_RESOURCES", "/Applications/Transcription macOS.app/Contents/Resources"))
if not FROZEN:
    if (HERE.parent / "Transcription Windows/windows_services.py").is_file():
        sys.path.insert(0, str(HERE.parent / "Transcription Windows"))
    elif MAC:
        sys.path.insert(0, str(RES))

import windows_services as app
from transcription_backend import document

CUSTOM = os.getenv("TRANSCRIPTION_HOME")
ROOT = Path(CUSTOM).expanduser().resolve() if CUSTOM else (
    Path.home() / "Library/Application Support/Transcription macOS" if MAC else app.app_data_dir())
if CUSTOM and not MAC:
    app.app_data_dir = lambda: ROOT
JOBS = ROOT / "Jobs"
STATE = ROOT / "CLI"
for folder in (JOBS, STATE):
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
STORE = app.WindowsStore(ROOT)
if MAC:
    app.TOOLS.update({k: RES / "bin" / k for k in ("ffmpeg", "deno")})
    os.environ["PATH"] = str(RES / "bin") + os.pathsep + os.environ.get("PATH", "")
FF = app.TOOLS.get("ffmpeg")
FORMATS = ["markdown", "vtt", "srt", "txt", "csv"]
TOOLS = {}
ACCESS = {"write", "network", "private", "desktop"}
IS_MCP = False
LOG = None


def progress(message):
    if LOG:
        with LOG.open("a", encoding="utf-8") as out:
            print(str(message)[:1500], file=out)
    elif not IS_MCP:
        print(message, file=sys.stderr, flush=True)


def tool(*rights, platforms=None, slow=False):
    def register(func):
        if not platforms or sys.platform in platforms:
            TOOLS[func.__name__] = (func, set(rights), slow)
        return func
    return register


def schema(func):
    types = {str: "string", int: "integer", float: "number", bool: "boolean", list: "array", dict: "object"}
    properties, required = {}, []
    for k, p in inspect.signature(func).parameters.items():
        spec = {"type": types[p.annotation]}
        if p.default is inspect.Parameter.empty:
            required.append(k)
        else:
            spec["default"] = p.default
        if p.annotation is list:
            spec["items"] = {"type": "object" if k in ("operations", "references") else "string"}
            if k == "operations":
                spec["items"].update(required=["op"], properties={
                    "op": {"enum": ["set", "insert", "delete", "split", "merge", "name", "assign",
                                    "merge_speakers", "replace", "detect_languages", "metadata"]},
                    **{field: {"type": "string"} for field in ("speaker", "segment", "text", "name", "language", "source", "target")},
                    "segments": {"type": "array", "items": {"type": "string"}},
                    "start": {"type": "number"}, "end": {"type": "number"}, "only_empty": {"type": "boolean"},
                    "replacements": {"type": "object", "additionalProperties": {"type": "string"}},
                    "timecodes": {"type": "boolean"}, "fps_timecode": {"type": "integer"}, "podcast": {"type": "object"}
                })
            if k == "formats":
                spec["items"]["enum"] = FORMATS
        properties[k] = spec
    return {"type": "object", "properties": properties, "required": required, "additionalProperties": False}


def describe(name):
    func, rights, slow = TOOLS[name]
    return {"name": name, "description": inspect.getdoc(func) + (" Supports background execution." if slow else ""),
            "inputSchema": schema(func)}


def checked(name, args):
    if name not in TOOLS:
        raise ValueError(f"Unknown command: {name}")
    func, rights, slow = TOOLS[name]
    if rights - ACCESS:
        raise PermissionError("Requires " + ", ".join(sorted(rights - ACCESS)))
    inspect.signature(func).bind(**args)
    for k, value in args.items():
        expected = inspect.signature(func).parameters[k].annotation
        if type(value) is not expected and not (expected is float and type(value) is int):
            raise ValueError(f"{k}: expected {expected.__name__}")
        if expected is list:
            kind = dict if k in ("operations", "references") else str
            if any(type(x) is not kind for x in value):
                raise ValueError(f"{k}: expected list of {kind.__name__}")
    return func, rights, slow


def path(value):
    if not value:
        raise ValueError("Missing path")
    return Path(value).expanduser().resolve()


def identifier(value):
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", value):
        raise ValueError("Invalid ID")
    return value


def read(file, default=None):
    if not file.exists():
        return default
    return json.loads(file.read_text(encoding="utf-8"))


def save(file, value):
    data = json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2)
    file.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=file.parent, delete=False) as out:
        out.write(data.encode())
    tmp = Path(out.name)
    try:
        os.replace(tmp, file)
    finally:
        tmp.unlink(missing_ok=True)


@contextlib.contextmanager
def lock(file):
    with file.open("a+b") as handle:
        try:
            if sys.platform == "win32":
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError("Library busy. Retry when the current operation finishes.") from exc
        yield


def bridge(action, values=None):
    result = run([HERE / "mac-preferences", action], input=json.dumps(values or {}).encode(), capture_output=True)
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors="replace")[:400] or "macOS preferences unavailable")
    return json.loads(result.stdout)


def preferences():
    if MAC and not CUSTOM:
        return bridge("read")
    return STORE.load_preferences()


def set_preferences(values):
    if MAC and not CUSTOM:
        bridge("write", values)
    else:
        STORE.save_preferences({**preferences(), **values})


def archived():
    return set(preferences().get("archivedResultIDs", [])) if MAC and not CUSTOM else STORE.archived_ids()


def set_archived(values):
    if MAC and not CUSTOM:
        set_preferences({"archivedResultIDs": sorted(values)})
    else:
        STORE.save_archived_ids(values)


def archive_key(file):
    return str(file) if MAC else file.name.removesuffix(".transcript.json")


def terms():
    return preferences().get("confirmedGlossaryTerms", []) if MAC and not CUSTOM else STORE.glossary_terms()


def set_terms(values):
    values = sorted({v.strip() for v in values if v.strip()}, key=str.casefold)
    if MAC and not CUSTOM:
        set_preferences({"confirmedGlossaryTerms": values})
    else:
        STORE.save_glossary_terms(values)


def queue_items():
    if MAC and not CUSTOM:
        return bridge("queue")
    return read(STORE.queue_path, [])


def set_queue(values):
    if MAC and not CUSTOM:
        bridge("enqueue", values)
    else:
        save(STORE.queue_path, values)


def job_file(id):
    file = JOBS / (identifier(id) + ".transcript.json")
    if not file.is_file() or file.is_symlink():
        raise ValueError("Unknown transcript ID")
    return file


def confirm(value):
    if not value:
        raise ValueError("Explicit confirmation required (confirm=true)")


def page(items, offset, limit):
    if offset < 0 or limit < 1:
        raise ValueError("Use offset >= 0 and limit >= 1")
    return {"total": len(items), "offset": offset, "items": items[offset:offset+limit]}
