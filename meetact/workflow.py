"""From a recording or transcript to tasks in the project tool, and follow ups on overdue tasks."""
import os
import queue
import smtplib
import threading
import traceback
from datetime import date, datetime, timedelta
from email.message import EmailMessage
from urllib.parse import quote

from . import config, db, extract, tools, transcript
from .transcribe import transcribe

JOBS = {}
_QUEUE = queue.Queue()
_WORKER = None
_LOCK = threading.Lock()


class Job:
    def __init__(self, key, title):
        self.key, self.title = key, title
        self.state, self.share, self.step, self.error, self.meeting_id, self.log = "waiting", 0.0, "Waiting", None, None, []

    def view(self):
        return {k: getattr(self, k) for k in ("key", "title", "state", "share", "step", "error", "meeting_id")} | {"log": self.log[-5:]}


def extract_meeting(mid, choice=None, log=print):
    m = db.meeting(mid)
    found, name = extract.run(m["segments"], db.people(), date.fromisoformat(m["day"]),
                              choice or os.environ.get("EXTRACTOR", "auto"), log)
    db.replace_items(mid, found)
    db.set_meeting(mid, status="review", extractor=name)
    if os.environ.get("AUTO_PUSH") == "1":
        for it in db.items(mid, kinds=("action",), statuses=("proposed",)):
            if it["owner_id"] and it["deadline"]:
                db.update_item(it["id"], status="approved")
        push(mid, log=log)
    return {"items": len(found), "extractor": name}


def process(title, day, text=None, audio=None, engine="groq", language="auto", log=print, progress=None):
    say = progress or (lambda share, step: None)
    if audio:
        say(0.02, "Preparing the audio")
        segs = transcribe(audio, engine, language, log, lambda s, t: say(0.05 + 0.75 * s, t))
        source = f"recording ({engine})"
    else:
        segs = transcript.parse_text(text)
        source = "transcript"
    if not segs:
        raise db.InputError("no speech or text was found")
    mid = db.add_meeting(title, day, segs, source, transcript.language(segs))
    say(0.85, "Finding decisions, owners and deadlines")
    result = extract_meeting(mid, log=log)
    say(1.0, "Ready for review")
    return mid, result


def _worker():
    while True:
        job, kwargs = _QUEUE.get()
        job.state, job.step = "running", "Starting"
        try:
            mid, _ = process(**kwargs, log=job.log.append, progress=lambda s, t: setattr(job, "share", s) or setattr(job, "step", t))
            job.meeting_id, job.state, job.share, job.step = mid, "done", 1.0, "Ready for review"
        except Exception as error:                              # shown on the dashboard
            job.state, job.error = "failed", str(error)
            job.log.append(traceback.format_exc(limit=2))
        finally:
            _QUEUE.task_done()


def start(**kwargs):
    global _WORKER
    key = f"job{len(JOBS) + 1}"
    job = Job(key, kwargs.get("title", "Meeting"))
    JOBS[key] = job
    with _LOCK:
        if _WORKER is None or not _WORKER.is_alive():
            _WORKER = threading.Thread(target=_worker, daemon=True)
            _WORKER.start()
    _QUEUE.put((job, kwargs))
    return job


# ------------------------------------------------------------------ pushing to the project tool

def push(meeting_id=None, item_ids=None, log=print):
    """Approved actions go to the active tool. Returns (pushed, problems)."""
    tool = tools.active()
    con = tools.connector(tool)
    todo = db.items(meeting_id, kinds=("action",), statuses=("approved",))
    if item_ids:
        todo = [i for i in todo if i["id"] in set(item_ids)]
    pushed, problems = 0, []
    for it in todo:
        try:
            if con is None:
                db.update_item(it["id"], status="pushed", tool="board")
            else:
                rid, url = con.create(it)
                db.update_item(it["id"], status="pushed", tool=tool, remote_id=str(rid), remote_url=url or "")
            pushed += 1
        except (tools.ToolError, KeyError) as error:
            problems.append(f"{it['title']}: {error}")
            log(f"push failed: {error}")
    return pushed, problems


# ------------------------------------------------------------------ follow ups

def message(item, lang="en"):
    name = (item.get("owner") or "").split(" ")[0] or ("ٹیم" if lang == "ur" else "team")
    late = (date.today() - date.fromisoformat(item["deadline"])).days
    if lang == "ur":
        return (f"السلام علیکم {name}، میٹنگ \"{item['meeting']}\" ({item['meeting_day']}) کا کام \"{item['title']}\" "
                f"{item['deadline']} تک مکمل ہونا تھا ({late} دن گزر چکے ہیں)۔ براہ کرم اپ ڈیٹ دیں یا نئی تاریخ بتائیں۔")
    return (f"Hi {name}, a quick follow up from the meeting \"{item['meeting']}\" on {item['meeting_day']}: "
            f"\"{item['title']}\" was due on {item['deadline']} ({late} day{'s' if late != 1 else ''} ago). "
            f"Could you share an update or a new date?")


def whatsapp_link(item, text):
    phone = "".join(ch for ch in str(item.get("owner_phone") or "") if ch.isdigit())
    return f"https://wa.me/{phone}?text={quote(text)}" if phone else None


def send_email(to, subject, body):
    host = os.environ.get("SMTP_HOST")
    if not (host and to):
        return False
    msg = EmailMessage()
    msg["From"] = os.environ.get("SMTP_FROM") or os.environ.get("SMTP_USER")
    msg["To"], msg["Subject"] = to, subject
    msg.set_content(body)
    with smtplib.SMTP(host, int(os.environ.get("SMTP_PORT", "587")), timeout=30) as s:
        s.starttls()
        if os.environ.get("SMTP_USER"):
            s.login(os.environ["SMTP_USER"], os.environ.get("SMTP_PASSWORD", ""))
        s.send_message(msg)
    return True


def sync_done(log=print):
    """Tasks closed in the project tool are marked done here."""
    closed = 0
    for it in db.items(kinds=("action",), statuses=("pushed",)):
        if it["tool"] in tools.CONNECTORS and it["remote_id"]:
            try:
                if tools.connector(it["tool"]).is_done(it["remote_id"]):
                    db.update_item(it["id"], status="done")
                    closed += 1
            except tools.ToolError as error:
                log(f"sync: {error}")
    return closed


def overdue(today=None):
    today = (today or date.today()).isoformat()
    return [i for i in db.items(kinds=("action",), statuses=("approved", "pushed")) if i["deadline"] and i["deadline"] < today]


def follow_up(log=print, force=False, now=None):
    """One reminder per overdue task per day: a comment in the tool, an email when SMTP is set, and a WhatsApp link."""
    now = now or datetime.now()
    every = timedelta(hours=float(os.environ.get("FOLLOWUP_HOURS", "24")))
    lang = os.environ.get("FOLLOWUP_LANGUAGE", "en")
    closed = sync_done(log)
    sent = []
    for it in overdue(now.date()):
        if not force and it["last_followup"] and now - datetime.fromisoformat(it["last_followup"]) < every:
            continue
        text = message(it, lang)
        channels = []
        if it["tool"] in tools.CONNECTORS and it["remote_id"]:
            try:
                tools.connector(it["tool"]).comment(it["remote_id"], text)
                channels.append(tools.TITLES[it["tool"]])
                db.log_followup(it["id"], tools.TITLES[it["tool"]], text, True)
            except tools.ToolError as error:
                db.log_followup(it["id"], tools.TITLES[it["tool"]], f"{text} [{error}]", False)
        try:
            if send_email(it.get("owner_email"), f"Follow up: {it['title']}", text):
                channels.append("email")
                db.log_followup(it["id"], "email", text, True)
        except (smtplib.SMTPException, OSError) as error:
            db.log_followup(it["id"], "email", f"{text} [{error}]", False)
        if not channels:
            db.log_followup(it["id"], "dashboard", text, True)
            channels.append("dashboard")
        db.update_item(it["id"], last_followup=now.isoformat(timespec="seconds"), followups=it["followups"] + 1)
        sent.append({"id": it["id"], "title": it["title"], "owner": it["owner"], "channels": channels,
                     "whatsapp": whatsapp_link(it, text), "text": text})
    config.write_json(config.DATA / "last_followup.json", {"run": now.isoformat(timespec="seconds"), "sent": len(sent),
                                                           "closed": closed})
    return {"sent": sent, "closed": closed}


def scheduler(stop_event, log=print):
    """Runs the follow ups once a day after FOLLOWUP_HOUR (default 10:00) while the dashboard is open."""
    while not stop_event.wait(600):
        try:
            hour = int(os.environ.get("FOLLOWUP_HOUR", "10"))
            last = (config.read_json(config.DATA / "last_followup.json") or {}).get("run", "")
            if datetime.now().hour >= hour and not last.startswith(date.today().isoformat()):
                follow_up(log)
        except Exception as error:                              # never stop the loop
            log(f"follow up run failed: {error}")
