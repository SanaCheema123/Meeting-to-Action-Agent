"""Transcripts as a list of segments: {start, end, speaker, text}. From audio (see transcribe.py), or from text
files: plain lines with optional "Name: ..." speakers and [mm:ss] times, WebVTT or SRT subtitles."""
import re


def _secs(stamp):
    parts = [float(p.replace(",", ".")) for p in stamp.split(":")]
    total = 0.0
    for p in parts:
        total = total * 60 + p
    return total


def parse_text(text):
    text = str(text or "").replace("\r\n", "\n").lstrip("\ufeff")
    if not text.strip():
        return []
    if text.lstrip().startswith("WEBVTT") or re.search(r"\d\d:\d\d[:.,]\d\d[.,]\d{3}\s*-->", text):
        return _cues(text)
    segs, clock = [], 0.0
    for line in text.split("\n"):
        line = line.strip()
        if not line:
            continue
        start = None
        m = re.match(r"^\[?(\d{1,2}:\d{2}(?::\d{2})?)\]?\s*", line)
        if m:
            start = _secs(m[1])
            line = line[m.end():]
        speaker = None
        m = re.match(r"^([^:：]{1,40})[:：]\s+(.+)$", line)
        if m and len(m[1].split()) <= 4 and not re.search(r"https?$", m[1]):
            speaker, line = m[1].strip(), m[2].strip()
        if start is None:
            start = clock
        clock = start + max(2.0, len(line.split()) / 2.5)
        segs.append({"start": round(start, 1), "end": round(clock, 1), "speaker": speaker, "text": line})
    return segs


def _cues(text):
    segs = []
    blocks = re.split(r"\n\s*\n", text)
    for b in blocks:
        m = re.search(r"(\d{1,2}:\d{2}(?::\d{2})?[.,]\d{3})\s*-->\s*(\d{1,2}:\d{2}(?::\d{2})?[.,]\d{3})", b)
        if not m:
            continue
        body = " ".join(line.strip() for line in b[m.end():].strip().split("\n") if line.strip())
        speaker = None
        v = re.match(r"<v\s+([^>]+)>(.*)", body)
        if v:
            speaker, body = v[1].strip(), re.sub(r"</v>", "", v[2]).strip()
        else:
            s = re.match(r"^([^:]{1,40}):\s+(.+)$", body)
            if s and len(s[1].split()) <= 4:
                speaker, body = s[1].strip(), s[2].strip()
        body = re.sub(r"<[^>]+>", "", body)
        if body:
            segs.append({"start": round(_secs(m[1]), 1), "end": round(_secs(m[2]), 1), "speaker": speaker, "text": body})
    return segs


def language(segments):
    text = " ".join(s["text"] for s in segments)
    urdu = len(re.findall(r"[\u0600-\u06FF]", text))
    latin = len(re.findall(r"[A-Za-z]", text))
    if urdu and latin and min(urdu, latin) / max(urdu, latin) > 0.1:
        return "mixed"
    if urdu > latin:
        return "ur"
    words = re.findall(r"[a-z]+", text.lower())
    roman = sum(w in {"hai", "hain", "ke", "ka", "ki", "aap", "kar", "aur", "mein", "nahi", "theek", "tak", "se", "ko",
                      "hum", "main", "ji", "kya", "wala", "wali"} for w in words)
    return "mixed" if words and roman / len(words) > 0.08 else "en"


def clock(seconds):
    s = int(seconds or 0)
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"
