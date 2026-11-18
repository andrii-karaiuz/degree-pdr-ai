"""Offline, resumable ASR for C2BBKodAOFw only. Never publishes or edits DB.

Run with database/local-media/asr-venv/Scripts/python. Install/download tools
and model separately; this executable only accepts existing local assets.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import math
import os
import subprocess
import time
import wave
from pathlib import Path

from prepare_video_pilot import ROOT, PILOT, OUTPUT, PRIVATE, digest

SOURCE = PRIVATE / 'video-lectures/originals/01-C2BBKodAOFw.mp4'
TOOLS = PRIVATE / 'tools/ffmpeg'
CORE_MS = 600_000
OVERLAP_MS = 3_000


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf8')
    os.replace(temporary, path)


def windows(duration_ms):
    if duration_ms <= 0:
        raise ValueError('Duration must be positive')
    return [{'index': i + 1, 'core_start_ms': start,
             'core_end_ms': min(start + CORE_MS, duration_ms),
             'audio_start_ms': max(0, start - OVERLAP_MS),
             'audio_end_ms': min(start + CORE_MS + OVERLAP_MS, duration_ms)}
            for i, start in enumerate(range(0, duration_ms, CORE_MS))]


def split_audio(source, target, start_ms, end_ms):
    """PCM slicing at exact sample boundaries; context overlaps both edges."""
    with wave.open(str(source), 'rb') as reader:
        rate = reader.getframerate()
        if rate != 16000 or reader.getnchannels() != 1 or reader.getsampwidth() != 2:
            raise ValueError('Expected 16kHz mono PCM s16 audio')
        start = start_ms * rate // 1000
        count = (end_ms - start_ms) * rate // 1000
        if start >= reader.getnframes():
            raise ValueError('Chunk begins outside audio')
        reader.setpos(start)
        with wave.open(str(target), 'wb') as writer:
            writer.setparams(reader.getparams())
            writer.writeframes(reader.readframes(count))


def owned_words(words, window):
    """A word crossing a chunk boundary belongs to one core by its midpoint."""
    return [w for w in words if window['core_start_ms'] <=
            (w['start_ms'] + w['end_ms']) / 2 < window['core_end_ms']]


def clock(ms, *, subtitle=False, vtt=False):
    seconds, fraction = divmod(ms, 1000)
    hours, seconds = divmod(seconds, 3600)
    minutes, seconds = divmod(seconds, 60)
    base = f'{hours:02d}:{minutes:02d}:{seconds:02d}'
    return base + (('.' if vtt else ',') + f'{fraction:03d}' if subtitle else '')


def collect(chunks):
    result = []
    for chunk in chunks:
        window = chunk['window']
        for raw in chunk['raw_segments']:
            words = owned_words(raw['words'], window)
            if not words:
                continue
            start, end = words[0]['start_ms'], words[-1]['end_ms']
            if end <= start:
                continue
            flags = []
            if raw['avg_logprob'] < -0.8:
                flags.append('low_segment_logprob')
            if raw['no_speech_prob'] > 0.5:
                flags.append('possible_silence_hallucination')
            if raw['compression_ratio'] > 2.4:
                flags.append('possible_repetition')
            if any(w['probability'] < 0.4 for w in words):
                flags.append('low_word_probability')
            if any(abs(w['start_ms'] - edge) < 1000 or abs(w['end_ms'] - edge) < 1000
                   for w in words for edge in (window['core_start_ms'], window['core_end_ms'])
                   if edge > 0):
                flags.append('review_chunk_boundary')
            result.append({'id': len(result) + 1, 'start_ms': start, 'end_ms': end,
                'text': ''.join(w['word'] for w in words).strip(), 'words': words,
                'review_status': 'needs_review', 'flags': flags,
                **{k: raw[k] for k in ('avg_logprob', 'no_speech_prob', 'compression_ratio')}})
    return result


def render(job, manifest, chunks):
    template = json.loads((OUTPUT / PILOT / 'staging/transcript.json').read_text(encoding='utf8'))
    template['status'] = 'needs_review'
    template['source'] = {'path': SOURCE.relative_to(ROOT).as_posix(),
        'sha256': manifest['source_sha256'], 'actual_duration_ms': manifest['duration_ms'],
        'audio_offset_ms': 0, 'timeline_identity_status': 'needs_review'}
    template['asr'] = {**manifest['asr'], 'word_timestamps': True}
    template['segments'] = collect(chunks)
    # Topics/links are authored separately after content and boundary review.
    template['topics'] = []
    template['rule_candidates'] = []
    atomic_json(job / 'transcript.json', template)
    segments = template['segments']
    (job / 'transcript.txt').write_text('\n'.join(s['text'] for s in segments) + '\n', encoding='utf8')
    (job / 'transcript-timed.txt').write_text('\n'.join(
        f"[{clock(s['start_ms'])}–{clock(s['end_ms'])}] {s['text']}" for s in segments) + '\n', encoding='utf8')
    for extension in ('srt', 'vtt'):
        entries = [f"{s['id']}\n{clock(s['start_ms'], subtitle=True, vtt=extension=='vtt')} --> "
                   f"{clock(s['end_ms'], subtitle=True, vtt=extension=='vtt')}\n{s['text']}\n" for s in segments]
        (job / f'subtitles.{extension}').write_text(
            ('WEBVTT\n\n' if extension == 'vtt' else '') + '\n'.join(entries), encoding='utf8')
    uncertain = [{'segment_id': s['id'], 'start_ms': s['start_ms'], 'end_ms': s['end_ms'],
                  'text': s['text'], 'flags': s['flags']} for s in segments if s['flags']]
    atomic_json(job / 'uncertain-segments.json', uncertain)
    completed_ms = sum(c['window']['core_end_ms'] - c['window']['core_start_ms'] for c in chunks)
    progress = {'duration_ms': manifest['duration_ms'], 'completed_ms': completed_ms,
                'percent': round(100 * completed_ms / manifest['duration_ms'], 3),
                'completed_chunks': len(chunks), 'total_chunks': len(manifest['windows']),
                'asr_segments': len(segments), 'uncertain_segments': len(uncertain),
                'reviewed_audio_ms': 0, 'verified_links': 0, 'published': False}
    atomic_json(job / 'progress.json', progress)
    return progress


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--phase', choices=('pilot', 'full'), required=True)
    parser.add_argument('--model', type=Path, required=True)
    parser.add_argument('--model-name', default='medium')
    parser.add_argument('--device', choices=('cpu', 'cuda'), default='cpu')
    parser.add_argument('--compute-type', default='int8')
    args = parser.parse_args()
    # Only model downloads happen during setup. Inference has no network API.
    os.environ['HF_HUB_OFFLINE'] = '1'
    os.environ['HF_HUB_DISABLE_TELEMETRY'] = '1'
    model_dir = args.model.resolve()
    if not model_dir.is_relative_to((PRIVATE / 'asr-models').resolve()):
        raise ValueError('Model must be in private project storage')
    if not SOURCE.is_file():
        raise ValueError(f'Missing first lecture: {SOURCE}')
    for name in ('model.bin', 'config.json', 'tokenizer.json'):
        if not (model_dir / name).is_file():
            raise ValueError(f'Incomplete local model: {name}')
    handles = []
    if args.device == 'cuda' and os.name == 'nt':
        cuda = PRIVATE / 'tools/cuda'
        if cuda.is_dir():
            handles.append(os.add_dll_directory(str(cuda)))
            os.environ['PATH'] = str(cuda) + os.pathsep + os.environ.get('PATH', '')
    from faster_whisper import WhisperModel
    import numpy as np
    probe = json.loads(subprocess.check_output([str(TOOLS / 'ffprobe.exe'), '-v', 'error',
        '-show_format', '-show_streams', '-of', 'json', str(SOURCE)], encoding='utf8'))
    duration = float(probe['format']['duration'])
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError('Invalid source duration')
    if not any(s.get('codec_type') == 'audio' for s in probe['streams']):
        raise ValueError('No audio stream')
    model_hashes = {p.name: digest(p) for p in sorted(model_dir.iterdir())
                    if p.is_file() and p.suffix in ('.bin', '.json', '.txt') and p.name != 'download-provenance.json'}
    versions = {name: importlib.metadata.version(name) for name in
                ('faster-whisper', 'ctranslate2', 'av', 'tokenizers')}
    options = dict(language='uk', task='transcribe', beam_size=5,
                   word_timestamps=True, vad_filter=True, condition_on_previous_text=False)
    asr = {'engine': 'faster-whisper', 'model': args.model_name, 'language': 'uk',
           'task': 'transcribe', 'device': args.device, 'compute_type': args.compute_type,
           'model_files_sha256': model_hashes, 'package_versions': versions, 'options': options}
    source_hash = digest(SOURCE)
    signature = {'source_sha256': source_hash, 'asr': asr,
                 'core_ms': CORE_MS, 'overlap_ms': OVERLAP_MS, 'pipeline_version': 1}
    run_id = hashlib.sha256(json.dumps(signature, sort_keys=True).encode()).hexdigest()[:16]
    job = OUTPUT / PILOT / source_hash / run_id
    job.mkdir(parents=True, exist_ok=True)
    manifest = {**signature, 'duration_ms': round(duration * 1000), 'probe': probe,
                'windows': windows(round(duration * 1000))}
    manifest_path = job / 'source.json'
    if manifest_path.exists() and json.loads(manifest_path.read_text(encoding='utf8')) != manifest:
        raise ValueError('Existing job manifest differs; do not overwrite')
    atomic_json(manifest_path, manifest)
    print(json.dumps({'job': str(job), 'run_id': run_id, 'duration_seconds': duration}, ensure_ascii=False), flush=True)
    audio = job / 'audio.wav'
    if not audio.exists():
        temporary = job / 'audio.partial.wav'
        subprocess.run([str(TOOLS / 'ffmpeg.exe'), '-hide_banner', '-loglevel', 'error', '-y',
            '-copyts', '-start_at_zero', '-i', str(SOURCE), '-map', '0:a:0', '-vn',
            '-af', 'aresample=16000:async=1:first_pts=0', '-ac', '1',
            '-c:a', 'pcm_s16le', str(temporary)], check=True)
        with wave.open(str(temporary), 'rb') as reader:
            if abs(reader.getnframes() / reader.getframerate() - duration) > 2:
                raise ValueError('Audio/video duration differs; review timeline before ASR')
        os.replace(temporary, audio)
    selected = manifest['windows'][:1] if args.phase == 'pilot' else manifest['windows']
    model = None
    for window in selected:
        chunk_file = job / 'chunks' / f"{window['index']:04d}.json"
        if chunk_file.exists():
            existing = json.loads(chunk_file.read_text(encoding='utf8'))
            if existing['window'] != window or not existing.get('complete'):
                raise ValueError('Invalid completed checkpoint')
            print(f"RESUME skip completed chunk {window['index']}", flush=True)
            continue
        if model is None:
            model = WhisperModel(str(model_dir), device=args.device,
                compute_type=args.compute_type, cpu_threads=8, num_workers=1, local_files_only=True)
        chunk_audio = job / f"chunk-{window['index']:04d}.wav"
        split_audio(audio, chunk_audio, window['audio_start_ms'], window['audio_end_ms'])
        started = time.monotonic()
        print(f"START chunk {window['index']} [{window['core_start_ms']},{window['core_end_ms']})", flush=True)
        # Feed our already normalized PCM directly. This also avoids depending
        # on PyAV's changing file-decoder keyword arguments.
        with wave.open(str(chunk_audio), 'rb') as reader:
            samples = np.frombuffer(reader.readframes(reader.getnframes()), dtype='<i2').astype(np.float32) / 32768.0
        segments, info = model.transcribe(samples, **options)
        raw = []
        for segment in segments:
            offset = window['audio_start_ms']
            words = [{'start_ms': offset + round(w.start * 1000),
                      'end_ms': offset + round(w.end * 1000), 'word': w.word,
                      'probability': w.probability} for w in segment.words or []]
            raw.append({'start_ms': offset + round(segment.start * 1000),
                'end_ms': offset + round(segment.end * 1000), 'text': segment.text,
                'words': words, 'avg_logprob': segment.avg_logprob,
                'no_speech_prob': segment.no_speech_prob, 'compression_ratio': segment.compression_ratio})
            print(f"SEGMENT {offset/1000+segment.end:.2f}s", flush=True)
        chunk = {'window': window, 'raw_segments': raw, 'complete': True,
                 'elapsed_seconds': round(time.monotonic() - started, 3),
                 'language': info.language, 'input_audio_sha256': digest(chunk_audio)}
        atomic_json(chunk_file, chunk)
        chunks = [json.loads(p.read_text(encoding='utf8')) for p in sorted((job / 'chunks').glob('*.json'))]
        print(json.dumps(render(job, manifest, chunks)), flush=True)
    chunks = [json.loads(p.read_text(encoding='utf8')) for p in sorted((job / 'chunks').glob('*.json'))]
    print(json.dumps({'job': str(job), **render(job, manifest, chunks)}), flush=True)


if __name__ == '__main__':
    main()
