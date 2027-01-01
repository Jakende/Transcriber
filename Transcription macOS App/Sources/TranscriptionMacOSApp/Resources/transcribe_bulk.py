#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
from time import monotonic

import soundfile as sf
from pathlib import Path

os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

os.environ["PYANNOTE_METRICS_ENABLED"] = "0"
os.environ["HF_HUB_OFFLINE"] = "1"
from transcription_backend import blood, voices
from transcription_backend.document import (
    apply_replacements,
    build_document,
    read_document,
    render_existing_outputs,
    render_outputs,
    write_document,
)
from transcription_backend.events import emit
from transcription_backend.glossary import extract_candidates
from transcription_backend.media import normalize_audio, transcribe_words


MODEL_FILES = {
    "turbo": "ggml-large-v3-turbo.bin",
    "large-v3-turbo": "ggml-large-v3-turbo.bin",
    "medium": "ggml-medium.bin",
    "small": "ggml-small.bin",
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Offline-Transkription für die native macOS-App")
    parser.add_argument("--mode", choices=["transcribe", "render", "glossary", "enroll", "forget", "references", "scan", "relink"], default="transcribe")
    parser.add_argument("--file", action="append")
    parser.add_argument("--document")
    parser.add_argument("--label")
    parser.add_argument("--language", choices=["auto", "de", "en"], default="de")
    parser.add_argument("--engine", choices=["whisper.cpp", "whisper.blood"], default="whisper.cpp")
    parser.add_argument("--model", choices=sorted(MODEL_FILES), default="turbo")
    parser.add_argument("--diarize", action="store_true")
    parser.add_argument("--speaker-range", default="auto")
    parser.add_argument("--cluster-threshold", type=float, default=0.5)
    parser.add_argument("--timecodes", action="store_true")
    parser.add_argument("--format", action="append", dest="formats", choices=["markdown", "vtt", "srt", "txt", "csv"])
    parser.add_argument("--output-dir")
    parser.add_argument("--state-dir")
    parser.add_argument("--resource-root")
    parser.add_argument("--whisper-cli")
    parser.add_argument("--ffmpeg")
    parser.add_argument("--models-dir")
    parser.add_argument("--speaker-models-dir")
    parser.add_argument("--replace", action="append", default=[], help="Begriffsersetzung als Quelle=Ziel")
    parser.add_argument("--prompt", help="Kontext mit bestätigten Namen und Fachbegriffen")
    parser.add_argument("--source-metadata-file", help="Temporäre JSON-Datei mit Podcast-Metadaten nach Quellpfad")
    return parser.parse_args()


def resolve_executable(explicit: str | None, bundled: Path, name: str) -> Path:
    if explicit:
        candidate = Path(explicit)
    elif bundled.exists():
        candidate = bundled
    else:
        found = shutil.which(name)
        candidate = Path(found) if found else bundled
    if not candidate.exists() or not os.access(candidate, os.X_OK):
        raise FileNotFoundError(f"{name} wurde nicht gefunden: {candidate}")
    return candidate.resolve()


def run_transcription(args: argparse.Namespace) -> int:
    if not args.file:
        raise ValueError("Mindestens eine --file-Angabe ist erforderlich.")
    script_root = Path(__file__).resolve().parent
    resource_root = Path(args.resource_root).resolve() if args.resource_root else script_root
    experimental = args.engine == "whisper.blood"
    if experimental:
        blood.validate_options(args.model, args.diarize, args.prompt)
        whisper_cli = resource_root / "bin" / "whisper-blood"
        if not whisper_cli.is_file() or not os.access(whisper_cli, os.X_OK):
            raise FileNotFoundError("whisper.blood fehlt im App-Bundle. Bitte Standard wählen.")
    else:
        whisper_cli = resolve_executable(args.whisper_cli, resource_root / "bin" / "whisper-cli", "whisper-cli")
    ffmpeg = resolve_executable(args.ffmpeg, resource_root / "bin" / "ffmpeg", "ffmpeg")
    models_dir = Path(args.models_dir).resolve() if args.models_dir else resource_root / "models"
    speaker_models = Path(args.speaker_models_dir).resolve() if args.speaker_models_dir else models_dir / "speaker"
    model_path = models_dir / MODEL_FILES[args.model]
    if not model_path.exists():
        raise FileNotFoundError(f"Whisper-Modell fehlt: {model_path}")

    state_dir = Path(args.state_dir).expanduser().resolve() if args.state_dir else Path.home() / "Library" / "Application Support" / "Transcription macOS" / "Jobs"
    state_dir.mkdir(parents=True, exist_ok=True)
    formats = set(args.formats or ["markdown"])
    # Avoid loading PyTorch for the Metal-only fast path.
    if args.diarize:
        from transcription_backend.diarization import (
            community_regions, diarize_audio, parse_speaker_range, single_speaker_regions,
        )
        minimum, maximum = parse_speaker_range(args.speaker_range)
    else:
        minimum = maximum = 0
    succeeded = 0
    source_metadata = {}
    if args.source_metadata_file:
        metadata_path = Path(args.source_metadata_file).expanduser().resolve()
        try:
            loaded = json.loads(metadata_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise ValueError(f"Podcast-Metadaten konnten nicht gelesen werden: {error}") from error
        if not isinstance(loaded, dict):
            raise ValueError("Podcast-Metadaten müssen nach Quellpfad geordnet sein.")
        source_metadata = loaded
    emit("started", file_count=len(args.file), model=args.model, language=args.language)

    for file_index, raw_path in enumerate(args.file):
        source = Path(raw_path).expanduser().resolve()
        file_id = f"file-{file_index}"
        if not source.is_file():
            emit("file_error", file_id=file_id, source_path=str(source), message="Quelldatei wurde nicht gefunden.")
            continue
        try:
            started = monotonic()

            def report(message):
                emit("diagnostic", file_id=file_id, message=message)

            def timing(stage, since):
                elapsed = max(0.001, monotonic() - since)
                report(f"{stage} · {elapsed:.1f} s · {duration / elapsed:.2f}× Echtzeit")

            emit("progress", file_id=file_id, source_path=str(source), stage="normalize", percent=2, message="Bereite Audio vor …")
            with tempfile.TemporaryDirectory(prefix="transcription-macos-") as temporary:
                work = Path(temporary)
                wav_path = work / "audio.wav"
                normalize_audio(source, wav_path, ffmpeg)

                duration = sf.info(wav_path).duration
                regions = []
                single = args.diarize and minimum == maximum == 1
                used_community = False
                if single:
                    report("Eine Person vorgegeben · Sprechertrennung übersprungen")
                if args.diarize and not single:
                    emit("progress", file_id=file_id, source_path=str(source), stage="diarize", percent=10, message="Erkenne Sprecher …")
                    community = state_dir.parent / "community-1"
                    stage_start = monotonic()
                    last_percent = 10

                    def on_batch(percent, message):
                        nonlocal last_percent
                        last_percent = max(last_percent, int(percent))
                        emit("progress", file_id=file_id, stage="diarize", percent=last_percent, message=message)

                    try:
                        if not (community / "config.yaml").is_file():
                            raise FileNotFoundError("Community-1 fehlt")
                        regions = community_regions(wav_path, community, minimum, maximum, on_batch, report)
                        used_community = True
                    except Exception as error:
                        emit("warning", message=f"{source.name}: {error}. Verwende lokale ECAPA-Trennung.")
                        try:
                            regions = diarize_audio(wav_path, speaker_models, minimum, maximum, args.cluster_threshold, on_batch)
                        except Exception as fallback:
                            emit("warning", message=f"{source.name}: Sprechertrennung fehlgeschlagen: {fallback}")
                    timing("Sprechertrennung", stage_start)
                    count = len({r.speaker for r in regions})
                    if minimum == maximum and minimum and count != minimum:
                        emit("warning", message=f"{source.name}: {minimum} Personen vorgegeben, {count} erkannt. Bitte Zuordnung prüfen.")
                    emit(
                        "progress",
                        file_id=file_id,
                        source_path=str(source),
                        stage="diarize",
                        percent=35,
                        message=f"{len(set(region.speaker for region in regions))} Sprecher erkannt.",
                    )

                start_percent = 35 if args.diarize and not single else 10
                stage_start = monotonic()

                def on_whisper_progress(percent: int, message: str) -> None:
                    overall = start_percent + int(percent * (80 - start_percent) / 100)
                    emit("progress", file_id=file_id, source_path=str(source), stage="transcribe", percent=overall, message=message)

                if experimental:
                    report("whisper.blood · Metal · experimentell · Abschnittszeitmarken")
                    on_whisper_progress(0, "whisper.blood transkribiert …")
                    segments = blood.transcribe_segments(whisper_cli, model_path, wav_path, args.language, duration)
                    if not segments:
                        raise ValueError("whisper.blood hat keine Sprache erkannt. Bitte Standard versuchen.")
                    tokens = []
                    on_whisper_progress(100, "Abschnitte erkannt")
                else:
                    on_whisper_progress(0, "Whisper wird geladen …")
                    tokens = transcribe_words(
                        wav_path,
                        whisper_cli,
                        model_path,
                        args.language,
                        work / "whisper",
                        on_whisper_progress,
                        args.prompt,
                        report,
                    )
                timing(args.engine, stage_start)
                if single:
                    regions = single_speaker_regions(tokens)
                    if not regions:
                        emit("warning", message=f"{source.name}: Eine Person vorgegeben, keine Sprache erkannt.")
                emit("progress", file_id=file_id, source_path=str(source), stage="merge", percent=88, message="Übernehme Abschnitte …" if experimental else "Führe Text und Sprecher zusammen …")
                document = build_document(
                    source,
                    args.language,
                    args.model,
                    tokens,
                    regions,
                    args.timecodes,
                    podcast=source_metadata.get(str(source)) or source_metadata.get(str(Path(raw_path).expanduser())),
                )
                if experimental:
                    document.engine = args.engine
                    document.segments = segments
                if regions:
                    if single:
                        document.speaker_model = "single-speaker"
                    elif used_community:
                        document.speaker_model = "pyannote/speaker-diarization-community-1"
                    try:
                        if (state_dir.parent / "voices.json").is_file():
                            report("WeSpeaker · CPU")
                            emit("progress", file_id=file_id, stage="identify", percent=91, message="Stimmprofile abgleichen …")
                        voices.identify(document, wav_path, speaker_models, state_dir.parent / "voices.json")
                    except Exception as error:
                        emit("warning", message=f"{source.name}: Stimmabgleich fehlgeschlagen: {error}")
                target = Path(args.output_dir).expanduser().resolve() if args.output_dir else source.parent
                outputs = render_outputs(document, target, formats)
                document_path = write_document(document, state_dir)
                timing(source.name, started)
                succeeded += 1
                emit(
                    "result",
                    file_id=file_id,
                    source_path=str(source),
                    document_path=str(document_path),
                    outputs=outputs,
                    speaker_count=len(document.speaker_names),
                    segment_count=len(document.segments),
                )
        except KeyboardInterrupt:
            emit("cancelled", file_id=file_id, source_path=str(source))
            return 130
        except Exception as error:
            emit("file_error", file_id=file_id, source_path=str(source), message=str(error))

    emit("batch_complete", succeeded=succeeded, failed=len(args.file) - succeeded)
    return 0 if succeeded else 1


def run_render(args: argparse.Namespace) -> int:
    if not args.document:
        raise ValueError("--document ist für den Render-Modus erforderlich.")
    path = Path(args.document).resolve()
    document = read_document(path)
    replacements = {}
    for item in args.replace:
        if "=" not in item:
            raise ValueError(f"Ungültige Ersetzung: {item}")
        source, destination = item.split("=", 1)
        replacements[source] = destination
    apply_replacements(document, replacements)
    if args.output_dir:
        formats = set(args.formats or document.outputs or ["markdown"])
        outputs = render_outputs(document, Path(args.output_dir).resolve(), formats)
    else:
        outputs = render_existing_outputs(document, set(args.formats) if args.formats else None)
    write_document(document, path.parent)
    emit("result", document_path=str(path), outputs=outputs, speaker_count=len(document.speaker_names), segment_count=len(document.segments))
    return 0


def run_glossary(args: argparse.Namespace) -> int:
    if not args.document:
        raise ValueError("--document ist für die Begriffsprüfung erforderlich.")
    document = read_document(Path(args.document).resolve())
    text = " ".join(segment.text for segment in document.segments)
    emit("glossary", candidates=extract_candidates(text, document.language))
    return 0


def main() -> int:
    args = parse_args()
    try:
        if args.mode == "relink":
            from transcription_backend.relink import repair
            request = Path(args.document)
            try:
                folder = Path(json.loads(request.read_text())["folder"])
                ffmpeg = resolve_executable(args.ffmpeg, Path(args.resource_root) / "bin/ffmpeg", "ffmpeg")
                report = repair(Path(args.state_dir), folder, ffmpeg,
                                progress=lambda name: emit("progress", message=name))
                response = dict(count=len(report["changes"]), issues=report["issues"])
            except Exception as error:
                response = {"error": str(error)}
            request.with_suffix(".result").write_text(json.dumps(response))
            return 0
        if args.mode == "scan":
            from transcription_backend.voice_scan import scan

            request = Path(args.document)
            root = Path(args.resource_root)
            try:
                options = json.loads(request.read_text())
                response = scan(Path(options["folder"]), options["extensions"], Path(args.state_dir),
                                root / "models/speaker", resolve_executable(args.ffmpeg, root / "bin/ffmpeg", "ffmpeg"),
                                lambda message: emit("progress", message=message))
            except Exception as error:
                response = {"error": str(error)}
            request.with_suffix(".result").write_text(json.dumps(response, allow_nan=False))
            return 0
        if args.mode == "references":
            request = Path(args.document)
            root = Path(args.resource_root)
            try:
                samples = voices.extract_references(
                    json.loads(request.read_text()), root / "models/speaker",
                    resolve_executable(args.ffmpeg, root / "bin/ffmpeg", "ffmpeg"),
                    lambda i, n: emit("progress", message=f"Referenz {i} von {n} …"),
                )
                response = {"samples": samples}
            except Exception as error:
                response = {"error": str(error)}
            request.with_suffix(".result").write_text(json.dumps(response, allow_nan=False))
            return 0
        if args.mode in ("enroll", "forget"):
            document = read_document(Path(args.document))
            name = document.speaker_names[args.label].strip()
            if not name or (name.startswith("Sprecher ") and name[9:].isdigit()):
                raise ValueError("Bitte zuerst einen Namen eingeben.")
            path = Path(args.state_dir).parent / "voices.json"
            if args.mode == "forget":
                voices.update(path, name)
                return 0
            root = Path(args.resource_root)
            ffmpeg = resolve_executable(args.ffmpeg, root / "bin/ffmpeg", "ffmpeg")
            with tempfile.TemporaryDirectory() as tmp:
                wav = Path(tmp) / "voice.wav"
                normalize_audio(document.source, wav, ffmpeg)
                vector, seconds = voices.embedding(wav, document, args.label, root / "models/speaker")
                if seconds < 3:
                    raise ValueError("Mindestens drei Sekunden klare Sprache erforderlich.")
                voices.update(path, name, document.id + ":" + args.label, vector)
            return 0
        if args.mode == "render":
            return run_render(args)
        if args.mode == "glossary":
            return run_glossary(args)
        return run_transcription(args)
    except KeyboardInterrupt:
        emit("cancelled")
        return 130
    except Exception as error:
        emit("fatal_error", message=str(error))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
