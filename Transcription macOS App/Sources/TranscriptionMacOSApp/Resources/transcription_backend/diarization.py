"""Offline speaker diarization adapted from LocalTranscript (MIT).

Pipeline: Silero VAD -> overlapping windows -> SpeechBrain ECAPA embeddings ->
cosine clustering. The transcription app keeps this module independent from
Whisper so the full transcript can retain its linguistic context.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import warnings

import numpy as np
import soundfile as sf
import torch

from .models import SpeakerRegion


_vad_model = None
_embedding_model = None


def _load_audio_16k(path: Path) -> tuple[torch.Tensor, int]:
    data, sample_rate = sf.read(path, always_2d=True, dtype="float32")
    waveform = torch.from_numpy(data.T)
    if waveform.shape[0] > 1:
        waveform = waveform.mean(dim=0, keepdim=True)
    if sample_rate != 16000:
        raise ValueError("Die Diarisierung erwartet normalisiertes 16-kHz-Audio.")
    return waveform, sample_rate


def _get_vad():
    global _vad_model
    if _vad_model is None:
        from silero_vad import load_silero_vad

        _vad_model = load_silero_vad()
    return _vad_model


def _get_embedder(model_root: Path):
    global _embedding_model
    if _embedding_model is None:
        from speechbrain.inference.speaker import EncoderClassifier

        local_model = model_root / "spkrec-ecapa-voxceleb"
        source = str(local_model) if (local_model / "hyperparams.yaml").exists() else "speechbrain/spkrec-ecapa-voxceleb"
        _embedding_model = EncoderClassifier.from_hparams(
            source=source,
            savedir=str(local_model),
            run_opts={"device": "cpu"},
        )
    return _embedding_model


def _speech_regions(waveform: torch.Tensor) -> list[tuple[float, float]]:
    from silero_vad import get_speech_timestamps

    timestamps = get_speech_timestamps(
        waveform.squeeze(0).float(),
        _get_vad(),
        sampling_rate=16000,
        return_seconds=True,
        min_silence_duration_ms=150,
        min_speech_duration_ms=250,
    )
    return [(float(item["start"]), float(item["end"])) for item in timestamps]


def _windows(start: float, end: float, size: float = 1.5, hop: float = 0.75) -> list[tuple[float, float]]:
    duration = end - start
    if duration < 0.4:
        return []
    if duration <= size:
        return [(start, end)]
    result: list[tuple[float, float]] = []
    current = start
    while current + size <= end + 1e-3:
        result.append((current, current + size))
        current += hop
    if result and result[-1][1] < end - 0.15:
        result.append((max(start, end - size), end))
    return result


def _embed(waveform: torch.Tensor, sample_rate: int, windows: list[tuple[float, float]], model_root: Path, progress=None) -> np.ndarray:
    encoder = _get_embedder(model_root)
    embeddings = []
    with torch.no_grad():
        for i, (start, end) in enumerate(windows, 1):
            chunk = waveform[:, max(0, int(start * sample_rate)):min(waveform.shape[1], int(end * sample_rate))]
            minimum = int(0.2 * sample_rate)
            if chunk.shape[1] < minimum:
                chunk = torch.nn.functional.pad(chunk, (0, minimum - chunk.shape[1]))
            embeddings.append(encoder.encode_batch(chunk).squeeze().detach().cpu().numpy())
            if progress and (i % 16 == 0 or i == len(windows)):
                progress(10 + 21 * i / len(windows), f"ECAPA · CPU · {i}/{len(windows)}")
    return np.asarray(embeddings)


def _cluster(embeddings: np.ndarray, fixed_speakers: int | None, threshold: float) -> np.ndarray:
    from sklearn.cluster import AgglomerativeClustering, SpectralClustering

    if fixed_speakers == 1 or len(embeddings) == 1:
        return np.zeros(len(embeddings), dtype=int)
    normalized = embeddings / (np.linalg.norm(embeddings, axis=1, keepdims=True) + 1e-9)
    affinity = np.clip(normalized @ normalized.T, 0.0, 1.0)
    distance = 1.0 - affinity
    np.fill_diagonal(distance, 0.0)

    if fixed_speakers == len(embeddings):
        return np.arange(len(embeddings))
    if fixed_speakers and 1 < fixed_speakers < len(embeddings):
        return SpectralClustering(
            n_clusters=fixed_speakers,
            affinity="precomputed",
            assign_labels="kmeans",
            random_state=0,
        ).fit_predict(affinity)

    labels = AgglomerativeClustering(
        n_clusters=None,
        metric="precomputed",
        linkage="average",
        distance_threshold=0.5 + max(0.0, min(0.85, threshold)) * 0.55,
    ).fit_predict(distance)

    for _ in range(2):
        unique = np.unique(labels)
        centroids = []
        for label in unique:
            mean = normalized[labels == label].mean(axis=0)
            centroids.append(mean / (np.linalg.norm(mean) + 1e-9))
        refined = unique[np.argmax(normalized @ np.asarray(centroids).T, axis=1)]
        if np.array_equal(refined, labels):
            break
        labels = refined
    return labels


def diarize_audio(
    wav_path: Path,
    model_root: Path,
    min_speakers: int = 0,
    max_speakers: int = 0,
    threshold: float = 0.5,
    progress=None,
) -> list[SpeakerRegion]:
    waveform, sample_rate = _load_audio_16k(wav_path)
    speech_regions = _speech_regions(waveform)
    if not speech_regions:
        return []

    windows: list[tuple[float, float]] = []
    region_indexes: list[int] = []
    for index, (start, end) in enumerate(speech_regions):
        for window in _windows(start, end):
            windows.append(window)
            region_indexes.append(index)
    if not windows:
        return []

    embeddings = _embed(waveform, sample_rate, windows, model_root, progress)
    fixed = min_speakers if min_speakers > 0 and min_speakers == max_speakers else None
    labels = _cluster(embeddings, 1 if fixed == 1 else None, threshold)
    found = len(set(int(label) for label in labels))
    if max_speakers > 0 and found > max_speakers:
        labels = _cluster(embeddings, max_speakers, threshold)
    elif min_speakers > 0 and found < min_speakers and len(embeddings) >= min_speakers:
        if not fixed:
            labels = _cluster(embeddings, min_speakers, threshold)
        elif fixed <= len(speech_regions):
            # Try the requested count only if distinct speech turns support it.
            candidate = _cluster(embeddings, fixed, threshold)
            centers = np.stack([embeddings[candidate == k].mean(0) for k in np.unique(candidate)])
            centers /= np.linalg.norm(centers, axis=1, keepdims=True) + 1e-9
            if np.max(centers @ centers.T - np.eye(len(centers))) < 0.65:
                labels = candidate

    labels_by_region: dict[int, list[int]] = {}
    for index, label in zip(region_indexes, labels):
        labels_by_region.setdefault(index, []).append(int(label))

    regions: list[SpeakerRegion] = []
    for index, (start, end) in enumerate(speech_regions):
        candidates = labels_by_region.get(index, [])
        if candidates:
            label = Counter(candidates).most_common(1)[0][0]
            regions.append(SpeakerRegion(start, end, f"SPEAKER_{label:02d}"))

    totals: dict[str, float] = {}
    for region in regions:
        totals[region.speaker] = totals.get(region.speaker, 0.0) + region.end - region.start
    reliable = {speaker for speaker, duration in totals.items() if duration >= 2.0}
    if reliable and not fixed:
        for region in regions:
            if region.speaker not in reliable:
                midpoint = (region.start + region.end) / 2
                nearest = min(
                    (other for other in regions if other.speaker in reliable),
                    key=lambda other: abs((other.start + other.end) / 2 - midpoint),
                )
                region.speaker = nearest.speaker

    merged: list[SpeakerRegion] = []
    for region in sorted(regions, key=lambda item: item.start):
        if merged and merged[-1].speaker == region.speaker and region.start - merged[-1].end < 0.5:
            merged[-1].end = region.end
        else:
            merged.append(region)

    durations: dict[str, float] = {}
    for region in merged:
        durations[region.speaker] = durations.get(region.speaker, 0.0) + region.end - region.start
    ordered = sorted(durations, key=lambda speaker: -durations[speaker])
    relabel = {speaker: f"SPEAKER_{index:02d}" for index, speaker in enumerate(ordered)}
    for region in merged:
        region.speaker = relabel[region.speaker]
    return merged


def parse_speaker_range(value: str) -> tuple[int, int]:
    if value == "auto":
        return 0, 0
    try:
        minimum, maximum = value.split("-", 1)
        return max(0, int(minimum)), max(0, int(maximum))
    except (ValueError, TypeError):
        raise ValueError(f"Ungültiger Sprecherbereich: {value}") from None


def single_speaker_regions(tokens):
    # Keep speech intervals separate so references do not include long silences.
    regions = []
    for token in tokens:
        if not token.text.strip() or token.end <= token.start:
            continue
        if regions and token.start <= regions[-1].end + 0.8:
            regions[-1].end = max(regions[-1].end, token.end)
        else:
            regions.append(SpeakerRegion(token.start, token.end, "SPEAKER_00"))
    return regions


def community_regions(wav, directory, minimum, maximum, progress=None, report=None):
    from pyannote.audio import Pipeline

    pipeline = Pipeline.from_pretrained(str(directory))
    waveform, rate = _load_audio_16k(wav)
    audio = {"waveform": waveform, "sample_rate": rate}
    report = report or (lambda message: None)
    backend = "CPU"
    seen = set()

    def hook(step, artifact=None, *, completed=None, total=None, **kwargs):
        if not progress:
            return
        if step == "discrete_diarization":
            progress(34, f"Zuordnung · {backend}")
        elif step in ("segmentation", "embeddings") and total and completed is not None:
            start, span, title = ((10, 7, "Sprachabschnitte") if step == "segmentation"
                                  else (17, 16, "Stimmmerkmale"))
            done = min(total, completed)
            progress(start + span * done / total, f"{title} · {backend} · {done}/{total}")

    def run():
        if minimum == maximum and minimum:
            if minimum > 1:
                estimate = pipeline(audio, hook=hook).exclusive_speaker_diarization
                if len(estimate.labels()) <= minimum:
                    return estimate
                if progress:
                    progress(34, f"Vorgabe anwenden · {backend}")
            options = {"num_speakers": minimum}
        else:
            options = {}
            if minimum:
                options["min_speakers"] = minimum
            if maximum:
                options["max_speakers"] = maximum
        return pipeline(audio, hook=hook, **options).exclusive_speaker_diarization

    with warnings.catch_warnings():
        original = warnings.showwarning

        def show(message, category, filename, lineno, file=None, line=None):
            if filename.endswith("pyannote/audio/models/blocks/pooling.py") and "degrees of freedom" in str(message):
                key = "Kurzes Sprachfenster mit zu wenigen Messwerten für die Streuung."
            elif filename.endswith("torchaudio/compliance/kaldi.py") and "was resized" in str(message):
                key = "TorchAudio hat die Puffergröße für die Merkmalsanalyse angepasst."
            else:
                return original(message, category, filename, lineno, file, line)
            if key not in seen:
                report("Hinweis · " + key)
                seen.add(key)

        warnings.showwarning = show
        result = None
        if torch.backends.mps.is_available():
            try:
                pipeline.to(torch.device("mps"))
                backend = "MPS"
                report("Community-1 · Apple GPU (MPS) mit CPU-Unterstützung")
                result = run()
            except (RuntimeError, NotImplementedError, TypeError, ValueError) as error:
                report(f"MPS fehlgeschlagen ({str(error)[:160]}). Neuer Versuch auf CPU.")
                pipeline = Pipeline.from_pretrained(str(directory))
                backend = "CPU"
        if result is None:
            report("Community-1 · CPU")
            result = run()
    return [SpeakerRegion(float(turn.start), float(turn.end), label) for turn, label in result]
