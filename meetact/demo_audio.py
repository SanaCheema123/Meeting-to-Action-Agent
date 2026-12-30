"""Demo recordings made with Microsoft neural voices (edge-tts, needs internet), to try transcription end to end.
Each speaker gets their own voice; Urdu lines use Pakistani Urdu voices."""
import asyncio
import os
import subprocess

from . import config
from .demo import MEETINGS
from .transcript import parse_text
from .transcribe import ffmpeg

VOICES = {"en": ["en-GB-SoniaNeural", "en-GB-RyanNeural", "en-US-JennyNeural", "en-US-GuyNeural", "en-AU-NatashaNeural"],
          "ur": ["ur-PK-UzmaNeural", "ur-PK-AsadNeural"]}


def _say(text, voice, target):
    import edge_tts
    c = edge_tts.Communicate(text, voice)
    if hasattr(c, "save_sync"):
        c.save_sync(str(target))
    else:
        asyncio.run(c.save(str(target)))


def make():
    out = []
    for n, (title, _, text) in enumerate(MEETINGS[:2]):
        lang = "ur" if n == 1 else "en"
        target = config.DATA / "audio" / f"demo_{'urdu' if lang == 'ur' else 'english'}_meeting.mp3"
        if target.exists():
            out.append(target)
            continue
        parts, voice_of = [], {}
        folder = config.DATA / "audio" / f"parts_{n}"
        folder.mkdir(parents=True, exist_ok=True)
        for i, seg in enumerate(parse_text(text)):
            v = voice_of.setdefault(seg["speaker"], VOICES[lang][len(voice_of) % len(VOICES[lang])])
            piece = folder / f"{i:03d}.mp3"
            if not piece.exists():
                _say(seg["text"], v, piece)
            parts.append(piece)
        gap = folder / "gap.mp3"
        if not gap.exists():
            subprocess.run([ffmpeg(), "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                            "anullsrc=r=24000:cl=mono", "-t", "0.7", "-c:a", "libmp3lame", "-b:a", "48k", str(gap)],
                           capture_output=True)
        listing = folder / "list.txt"
        listing.write_text("".join(f"file '{p.name}'\nfile 'gap.mp3'\n" for p in parts), encoding="utf-8")
        r = subprocess.run([ffmpeg(), "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i",
                            str(listing), "-ar", "24000", "-ac", "1", "-c:a", "libmp3lame", "-b:a", "64k", str(target)],
                           capture_output=True)
        if r.returncode:
            raise RuntimeError(r.stderr.decode("utf-8", "replace")[-300:])
        out.append(target)
    return out
