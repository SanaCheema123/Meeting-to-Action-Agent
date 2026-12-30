"""Speech to text for Urdu, English and both mixed.

groq   Whisper large v3 on Groq (free key, fast, the best choice for Urdu and mixed speech)
local  faster-whisper on this computer (offline; optional install, uses the GPU when there is one)

Long recordings are cut into 10 minute pieces; each piece's text is saved as soon as it is ready, so a stopped
transcription continues with the next piece.
"""
import hashlib
import os
import re
import subprocess
import time
from pathlib import Path

import requests

from . import config

CHUNK_SECONDS = 600
# A short mixed sample nudges Whisper to keep Urdu in Urdu script and English words in English.
PROMPT = "میٹنگ میں ہم نے launch plan, deadlines اور tasks پر بات کی۔ Okay, next item please."


class TranscribeError(Exception):
    pass


def ffmpeg():
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return "ffmpeg"


def duration(path):
    r = subprocess.run([ffmpeg(), "-hide_banner", "-nostdin", "-i", str(path)], capture_output=True)
    m = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", r.stderr.decode("utf-8", "replace"))
    return int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else None


def chunks(path):
    """16 kHz mono MP3 pieces of at most 10 minutes (small enough for the free API limits)."""
    path = Path(path)
    total = duration(path)
    if not total:
        raise TranscribeError("that file could not be read as audio or video")
    key = hashlib.sha1(f"{path.resolve()}{path.stat().st_size}".encode()).hexdigest()[:12]
    folder = config.DATA / "chunks" / key
    folder.mkdir(parents=True, exist_ok=True)
    out = []
    start = 0.0
    n = 0
    while start < total - 0.5:
        piece = folder / f"{n:03d}.mp3"
        if not piece.exists():
            tmp = folder / f"{n:03d}.part.mp3"
            r = subprocess.run([ffmpeg(), "-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-ss", f"{start:.2f}",
                                "-t", str(CHUNK_SECONDS), "-i", str(path), "-vn", "-ac", "1", "-ar", "16000", "-b:a", "48k",
                                str(tmp)], capture_output=True)
            if r.returncode or not tmp.exists():
                raise TranscribeError(f"audio conversion failed: {r.stderr.decode('utf-8', 'replace')[-300:]}")
            os.replace(tmp, piece)
        out.append((piece, start))
        start += CHUNK_SECONDS
        n += 1
    return out, total


def _groq_piece(piece, language):
    key = os.environ.get("GROQ_API_KEY", "")
    if not key:
        raise TranscribeError("no Groq key is saved (Settings)")
    data = {"model": os.environ.get("GROQ_WHISPER_MODEL", "whisper-large-v3"), "response_format": "verbose_json",
            "temperature": "0", "prompt": PROMPT}
    if language in ("ur", "en"):
        data["language"] = language
    for attempt in range(5):
        try:
            with open(piece, "rb") as f:
                r = requests.post("https://api.groq.com/openai/v1/audio/transcriptions",
                                  headers={"Authorization": f"Bearer {key}"}, data=data,
                                  files={"file": (piece.name, f, "audio/mpeg")}, timeout=300)
        except requests.RequestException as error:
            if attempt == 4:
                raise TranscribeError(f"Groq could not be reached ({error.__class__.__name__})") from None
            time.sleep(5 * (attempt + 1))
            continue
        if r.status_code in (429, 500, 502, 503):
            time.sleep(min(60, 10 * (attempt + 1)))
            continue
        if r.status_code in (401, 403):
            raise TranscribeError("Groq rejected the key")
        if not r.ok:
            raise TranscribeError(f"Groq answered {r.status_code}: {r.text[:200]}")
        js = r.json()
        return [{"start": s["start"], "end": s["end"], "text": s["text"].strip()} for s in js.get("segments") or []
                if s.get("text", "").strip()] or [{"start": 0, "end": 0, "text": js.get("text", "").strip()}]
    raise TranscribeError("Groq kept refusing (rate limit); try again in a few minutes, finished pieces are kept")


_local_model = None


def _local_piece(piece, language):
    global _local_model
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        raise TranscribeError("offline transcription needs faster-whisper: pip install faster-whisper") from None
    if _local_model is None:
        size = os.environ.get("LOCAL_WHISPER_MODEL", "small")
        try:
            import torch
            cuda = torch.cuda.is_available()
        except Exception:
            cuda = False
        _local_model = WhisperModel(size, device="cuda" if cuda else "cpu", compute_type="float16" if cuda else "int8")
    segs, _ = _local_model.transcribe(str(piece), language=language if language in ("ur", "en") else None,
                                      initial_prompt=PROMPT, vad_filter=True)
    return [{"start": s.start, "end": s.end, "text": s.text.strip()} for s in segs if s.text.strip()]


def transcribe(path, engine="groq", language="auto", log=print, progress=None):
    pieces, total = chunks(path)
    out = []
    for i, (piece, offset) in enumerate(pieces):
        cache = piece.with_suffix(f".{engine}.{language}.json")
        segs = config.read_json(cache)
        if segs is None:
            segs = (_groq_piece if engine == "groq" else _local_piece)(piece, language)
            config.write_json(cache, segs)
        for s in segs:
            out.append({"start": round(s["start"] + offset, 1), "end": round(s["end"] + offset, 1), "speaker": None,
                        "text": s["text"]})
        if progress:
            progress((i + 1) / len(pieces), f"Transcribed {min(total, (i + 1) * CHUNK_SECONDS) / 60:.0f} of {total / 60:.0f} minutes")
        log(f"piece {i + 1}/{len(pieces)} done")
    return out
