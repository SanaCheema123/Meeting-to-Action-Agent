"""Decisions, action items (owner, deadline) and open questions from a transcript.

Two extractors share the same checks:
  rules  built in, offline, for English, Urdu and Roman Urdu phrasings (works without any key)
  ai     Groq or Gemini; better with free form talk. Its items are kept only when their quoted evidence is
         really in the transcript; owners must be people of the team, deadlines are re-checked.
"""
import json
import re
from datetime import date

from . import dates, llm

FIRST_PERSON = re.compile(
    r"\b(i will|i'll|i can|i shall|let me|main\b.*\b(?:dunga|dungi|doon ?ga|doon ?gi|karunga|karungi|kar lunga|kar lungi|"
    r"aaunga|aaungi|bhejunga|bhej dunga|bhej dungi|le aaunga|le aaungi))|میں .*?(?:دوں گا|دوں گی|کروں گا|کروں گی|لاؤں گا|لاؤں گی)", re.I)
ASSIGN = re.compile(
    r"\b(will|can you|could you|please|to (?:write|send|fix|update|prepare|share|call|book|check|draft|finish)|"
    r"kar de(?:ga|gi|in|na|nge)|bana de(?:ga|gi|in)|bhej de(?:ga|gi|in)|share kar|le aa(?:yega|yegi|ega|egi)|"
    r"dekh le(?:ga|gi)|kar dena|place kar|karna hai|karni hai)\b|(?:کر دے گا|کر دے گی|بنا دے گا|بنا دے گی|بھیج دے|کر دیں|کریں گے|کرے گا|کرے گی|تیار کر)",
    re.I)
DECISION = re.compile(r"\b(we decided|decided to|decision:|final decision|we agreed|agreed to|agreed that|tay hua|tay hai|"
                      r"faisla|final hai)\b|طے ہوا|فیصلہ", re.I)
HIGH = re.compile(r"\b(urgent|asap|immediately|crash|critical|blocker|jaldi|fori)\b|فوری|جلدی", re.I)
CONFIRM = re.compile(r"^(yes|yeah|sure|ok|okay|theek hai|ji|jee|ٹھیک ہے|جی)\b", re.I)


def sentences(segment):
    parts = re.split(r"(?<=[.!?۔؟])\s+", segment["text"].strip())
    return [p.strip() for p in parts if p.strip()]


def people_index(people):
    idx = []
    for p in people:
        names = {p["name"], p["name"].split()[0], *p.get("aliases", [])}
        for n in names:
            if n:
                idx.append((n.lower(), p["id"]))
    return sorted(idx, key=lambda x: -len(x[0]))


def find_person(text, index):
    low = " " + text.lower() + " "
    best = None
    for name, pid in index:
        m = re.search(rf"(?<![\w\u0600-\u06FF]){re.escape(name)}(?![\w\u0600-\u06FF])", low)
        if m and (best is None or m.start() < best[0]):
            best = (m.start(), pid, name)
    return (best[1], best[2]) if best else (None, None)


def speaker_id(seg, index):
    if not seg.get("speaker"):
        return None
    return find_person(seg["speaker"], index)[0]


def clean_title(text, name=None, phrase=None):
    t = text
    if name:
        t = re.sub(rf"^{re.escape(name)}\s*[,،:]?\s*", "", t, flags=re.I)
    if phrase:
        t = re.sub(rf"\s*(?:by|before|until|till|on|ke end tak|tak)?\s*(?:the )?{re.escape(phrase)}\s*(?:tak|تک)?", " ", t, flags=re.I)
    t = re.sub(r"^(?:okay|ok|so|and|also|good|yes)[,\s]+", "", t, flags=re.I)
    t = re.sub(r"^(?:i will|i'll|i can|we will|let me|can you|could you|please|will)\s+", "", t, flags=re.I)
    t = re.sub(rf"^{re.escape(name)}\s+(?:will|to)\s+", "", t, flags=re.I) if name else t
    t = re.sub(r"\b(please|properly)\b", "", t, flags=re.I)
    t = re.sub(r"\s*(?:before|by|until)?\s*(?:the\s+)?end of\s*$", "", t, flags=re.I)
    t = re.sub(r"^(?:to|that)\s+", "", t, flags=re.I)
    t = re.sub(r"^میں\s+", "", t)
    t = re.sub(r"\s+", " ", t).strip(" ,.?!۔؟")
    t = re.sub(r"\s*(?:before|by|until)?\s*(?:the\s+)?end of$", "", t, flags=re.I).strip(" ,.")
    return (t[:1].upper() + t[1:]) if t else text.strip()


def rules(segments, people, meeting_day):
    index = people_index(people)
    found = []
    last_action = None
    for k, seg in enumerate(segments):
        spk = speaker_id(seg, index)
        for s in sentences(seg):
            deadline, phrase = dates.resolve(s, meeting_day)
            if DECISION.search(s):
                m = DECISION.search(s)
                title = s[m.end():].strip(" :,-") or s
                title = re.sub(r"^(?:ke|kay|that|keh|کہ|یہ بھی ہوا کہ|یہ بھی ہوا)\s+", "", title).strip()
                found.append({"kind": "decision", "title": clean_title(title), "evidence": s, "at": seg["start"],
                              "owner_id": None, "deadline": None})
                continue
            if CONFIRM.search(s) and last_action and last_action["owner_id"] == spk and len(s.split()) <= 9:
                if deadline and not last_action.get("deadline"):
                    last_action["deadline"] = deadline.isoformat()
                continue                                       # "Yes, I'll do that" confirms the task before
            first = FIRST_PERSON.search(s)
            assign = ASSIGN.search(s)
            pid, name = find_person(s, index)
            owner = None
            if first and not (pid and s.lower().startswith(name)):
                owner = spk
                name = None
            elif assign and pid:
                owner = pid
            if owner is None and not (first and spk):
                if s.rstrip().endswith(("?", "؟")) and not assign:
                    found.append({"kind": "question", "title": clean_title(s), "evidence": s, "at": seg["start"],
                                  "owner_id": None, "deadline": None})
                elif re.search(r"\b(let'?s decide|decide (?:it|that)|baad mein decide)\b", s, re.I) and found and \
                        found[-1]["kind"] == "question" and deadline:
                    found[-1]["deadline"] = deadline.isoformat()
                continue
            item = {"kind": "action", "title": clean_title(s, name, phrase), "evidence": s, "at": seg["start"],
                    "owner_id": owner, "deadline": deadline.isoformat() if deadline else None,
                    "priority": "high" if HIGH.search(s) else "normal"}
            found.append(item)
            last_action = item
    return found


AI_PROMPT = """You extract meeting outcomes. The meeting was on {day} ({weekday}). The transcript may mix Urdu (in Urdu
script or Roman Urdu) and English. Team members (use exactly these names for owners): {team}.

Return JSON: {{"decisions": [{{"text": "...", "evidence": "...", "at": seconds}}],
"actions": [{{"task": "...", "owner": "name or null", "deadline": "YYYY-MM-DD or null", "deadline_words": "...",
"priority": "low|normal|high", "evidence": "...", "at": seconds}}],
"questions": [{{"text": "...", "evidence": "...", "at": seconds}}]}}

Rules: write task and decision text in short, clear English, starting with a verb for tasks. "evidence" must be copied
word for word from one transcript line (the original language). Only include actions someone agreed to or was asked
to do. A confirmation ("yes, I'll do it") is not a separate task. Resolve deadlines to dates relative to the meeting
day; if no deadline was said, use null. Do not invent owners or deadlines.

TRANSCRIPT:
{transcript}"""


def _norm(text):
    return re.sub(r"[\W_]+", " ", str(text).lower()).strip()


def evidence_ok(evidence, segments):
    """True when the quote is really in the transcript (allowing small punctuation or spacing differences)."""
    e = _norm(evidence)
    if len(e) < 6:
        return False
    full = " ".join(_norm(s["text"]) for s in segments)
    if e in full:
        return True
    words = set(e.split())
    return any(len(words & set(_norm(s["text"]).split())) / max(1, len(words)) >= 0.8 for s in segments)


def ai(segments, people, meeting_day, service, log=print):
    chat = llm.Chat(service)
    lines = "\n".join(f"[{s['start']:.0f}s] {s.get('speaker') or 'Speaker'}: {s['text']}" for s in segments)
    prompt = AI_PROMPT.format(day=meeting_day.isoformat(), weekday=meeting_day.strftime("%A"),
                              team=", ".join(p["name"] for p in people) or "unknown", transcript=lines[:60000])
    reply = chat.ask_json([{"role": "user", "content": prompt}])
    index = people_index(people)
    found, dropped = [], 0
    for kind, key, text_key in (("decision", "decisions", "text"), ("action", "actions", "task"), ("question", "questions", "text")):
        for it in reply.get(key) or []:
            if not isinstance(it, dict) or not str(it.get(text_key, "")).strip():
                continue
            if not evidence_ok(it.get("evidence", ""), segments):
                dropped += 1
                continue
            owner = None
            if kind == "action" and it.get("owner"):
                owner = find_person(str(it["owner"]), index)[0]
            deadline = None
            if kind == "action":
                deadline = _check_deadline(it.get("deadline"), meeting_day)
                if deadline is None:
                    guess, _ = dates.resolve(f"{it.get('deadline_words') or ''} {it.get('evidence', '')}", meeting_day)
                    deadline = guess.isoformat() if guess else None
            try:
                at = float(it.get("at") or 0)
            except (TypeError, ValueError):
                at = 0.0
            found.append({"kind": kind, "title": str(it[text_key]).strip()[:300], "evidence": str(it["evidence"]).strip(),
                          "at": at, "owner_id": owner, "deadline": deadline,
                          "priority": it.get("priority") if it.get("priority") in ("low", "normal", "high") else "normal"})
    if dropped:
        log(f"{dropped} AI items dropped: their quote was not found in the transcript")
    return found, chat.name


def _check_deadline(value, meeting_day):
    try:
        d = date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None
    if d < meeting_day or (d - meeting_day).days > 400:
        return None
    return d.isoformat()


def run(segments, people, meeting_day, choice="auto", log=print):
    """(items, extractor name). Falls back to the built in rules when no AI is available or it fails."""
    services = [s for s in (["groq", "gemini"] if choice == "auto" else [choice]) if s in llm.available()] \
        if choice != "rules" else []
    for service in services:
        try:
            found, name = ai(segments, people, meeting_day, service, log)
            return found, name
        except (llm.LLMError, KeyError, ValueError, json.JSONDecodeError) as error:
            log(f"{service}: {error}")
    return rules(segments, people, meeting_day), "built in rules"
