"""Dashboard: python run.py dashboard"""
import csv
import io
import os
import re
import threading
import uuid
from datetime import date, timedelta
from pathlib import Path

from flask import Flask, Response, jsonify, request, send_from_directory

from . import config, db, llm, tools, transcript, workflow

WEB = Path(__file__).resolve().parent / "web"
AUDIO = {".mp3", ".wav", ".m4a", ".mp4", ".ogg", ".webm", ".flac", ".aac", ".mov", ".mkv", ".opus"}
TEXT = {".txt", ".vtt", ".srt"}
SETTING_KEYS = ["TASK_TOOL", "AUTO_PUSH", "EXTRACTOR", "FOLLOWUP_HOUR", "FOLLOWUP_LANGUAGE", "FOLLOWUP_HOURS",
                "TRELLO_LIST_ID", "ASANA_PROJECT_ID", "JIRA_SITE", "JIRA_EMAIL", "JIRA_PROJECT_KEY", "SMTP_HOST", "SMTP_PORT",
                "SMTP_USER", "SMTP_FROM"]
SECRET_KEYS = ["GROQ_API_KEY", "GEMINI_API_KEY", "TRELLO_KEY", "TRELLO_TOKEN", "ASANA_TOKEN", "JIRA_TOKEN", "SMTP_PASSWORD"]


def create_app(scheduler=True):
    config.ensure_dirs()
    config.load_settings()
    db.init()
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = 500 * 1024 * 1024
    if scheduler:
        stop = threading.Event()
        threading.Thread(target=workflow.scheduler, args=(stop,), daemon=True).start()

    @app.errorhandler(db.InputError)
    @app.errorhandler(tools.ToolError)
    def bad(error):
        return jsonify(error=str(error)), 400

    @app.errorhandler(404)
    def missing(_):
        return jsonify(error="not found"), 404

    @app.errorhandler(405)
    def method(_):
        return jsonify(error="this address needs a different request method"), 405

    @app.errorhandler(413)
    def big(_):
        return jsonify(error="the file is larger than 500 MB"), 413

    def body():
        return request.get_json(silent=True) or {}

    @app.get("/")
    def index():
        return send_from_directory(WEB, "index.html")

    @app.get("/static/<path:name>")
    def static_file(name):
        return send_from_directory(WEB, name)

    @app.get("/api/state")
    def state():
        today = date.today()
        acts = db.items(kinds=("action",))
        live = [a for a in acts if a["status"] in ("approved", "pushed")]
        return jsonify(
            meetings=db.meetings(), people=db.people(), today=today.isoformat(),
            counts={"open": len(live), "overdue": sum(1 for a in live if a["deadline"] and a["deadline"] < today.isoformat()),
                    "week": sum(1 for a in live if a["deadline"] and today.isoformat() <= a["deadline"] <= (today + timedelta(days=7)).isoformat()),
                    "review": sum(1 for a in acts if a["status"] == "proposed"),
                    "done": sum(1 for a in acts if a["status"] == "done")},
            settings={k: os.environ.get(k, "") for k in SETTING_KEYS},
            secrets={k: bool(os.environ.get(k)) for k in SECRET_KEYS},
            tool={"active": tools.active(), "title": tools.TITLES[tools.active()], "ready": tools.ready(tools.active())},
            ai=llm.available(), jobs=[j.view() for j in workflow.JOBS.values()][-5:],
            last_followup=config.read_json(config.DATA / "last_followup.json"))

    @app.get("/api/meeting/<int:mid>")
    def meeting(mid):
        return jsonify(meeting=db.meeting(mid), items=db.items(mid))

    @app.post("/api/meetings")
    def new_meeting():
        title = request.form.get("title") or "Meeting"
        day = db.check_day(request.form.get("day") or date.today().isoformat())
        up = request.files.get("file")
        text = request.form.get("text", "")
        if up and up.filename:
            ext = Path(up.filename).suffix.lower()
            if ext in TEXT:
                text = up.read().decode("utf-8-sig", errors="replace")
            elif ext in AUDIO:
                target = config.DATA / "audio" / f"{uuid.uuid4().hex[:8]}_{re.sub(r'[^A-Za-z0-9_.]+', '_', up.filename)[-60:]}"
                up.save(target)
                engine = request.form.get("engine", "groq")
                if engine == "groq" and not os.environ.get("GROQ_API_KEY"):
                    raise db.InputError("transcribing a recording needs a free Groq key (Settings), or choose offline")
                job = workflow.start(title=title, day=day, audio=str(target), engine=engine,
                                     language=request.form.get("language", "auto"))
                return jsonify(ok=True, job=job.view())
            else:
                raise db.InputError("upload audio or video (mp3, wav, m4a, mp4...) or a transcript (txt, vtt, srt)")
        if not transcript.parse_text(text):
            raise db.InputError("paste a transcript or choose a file")
        mid, result = workflow.process(title, day, text=text)
        return jsonify(ok=True, meeting_id=mid, **result)

    @app.get("/api/job/<key>")
    def job(key):
        j = workflow.JOBS.get(key)
        if not j:
            raise db.InputError("no such job")
        return jsonify(j.view())

    @app.post("/api/meeting/<int:mid>/extract")
    def re_extract(mid):
        return jsonify(ok=True, **workflow.extract_meeting(mid, body().get("choice")))

    @app.post("/api/meeting/<int:mid>/delete")
    def delete_meeting(mid):
        db.delete_meeting(mid)
        return jsonify(ok=True)

    @app.post("/api/item/<int:iid>")
    def update_item(iid):
        return jsonify(ok=True, item=db.update_item(iid, **body()))

    @app.post("/api/items/add")
    def add_item():
        b = body()
        m = db.meeting(b.get("meeting_id"))
        db.replace_items(m["id"], [{"kind": b.get("kind", "action"), "title": str(b.get("title") or "New task"),
                                     "owner_id": None, "deadline": None, "evidence": "", "at": None}])
        return jsonify(ok=True)

    @app.post("/api/push")
    def push():
        b = body()
        ids = [int(i) for i in b.get("ids", [])]
        for i in ids:
            it = db.item(i)
            if it["status"] == "proposed":
                db.update_item(i, status="approved")
        pushed, problems = workflow.push(b.get("meeting_id"), ids or None)
        return jsonify(ok=True, pushed=pushed, problems=problems, tool=tools.TITLES[tools.active()])

    @app.get("/api/tasks")
    def tasks():
        return jsonify(items=db.items(kinds=("action",), statuses=("approved", "pushed", "done")))

    @app.post("/api/followup")
    def followup():
        return jsonify(ok=True, **workflow.follow_up(force=bool(body().get("force"))))

    @app.get("/api/followups")
    def followups():
        return jsonify(log=db.followup_log(), overdue=workflow.overdue())

    @app.post("/api/people")
    def people():
        b = body()
        aliases = [a.strip() for a in re.split(r"[,،]", b.get("aliases", "")) if a.strip()]
        return jsonify(ok=True, id=db.add_person(b.get("name"), b.get("email", "").strip(), b.get("phone", "").strip(), aliases))

    @app.post("/api/people/delete")
    def delete_person():
        db.delete_person(body().get("id"))
        return jsonify(ok=True)

    @app.post("/api/settings")
    def settings():
        b = body()
        for k in SETTING_KEYS:
            if k in b:
                v = str(b[k]).strip()
                if k == "TASK_TOOL" and v not in tools.TITLES:
                    raise db.InputError("unknown project tool")
                if k == "FOLLOWUP_HOUR" and v and not (v.isdigit() and 0 <= int(v) <= 23):
                    raise db.InputError("follow up hour must be 0 to 23")
                config.save_setting(k, v)
        for k in SECRET_KEYS:
            v = str(b.get(k) or "").strip()
            if v:
                config.save_setting(k, v)
        return jsonify(ok=True)

    @app.post("/api/test")
    def test():
        what = body().get("what")
        if what in llm.SERVICES:
            ok, msg = llm.test_key(what)
            return jsonify(ok=ok, message=msg)
        if what in tools.CONNECTORS:
            if not tools.ready(what):
                return jsonify(ok=False, message=f"fill in all {tools.TITLES[what]} settings first")
            try:
                tools.connector(what)
                return jsonify(ok=True, message=f"{tools.TITLES[what]} settings are complete; push one task to confirm")
            except tools.ToolError as error:
                return jsonify(ok=False, message=str(error))
        raise db.InputError("unknown test")

    @app.get("/api/export.csv")
    def export():
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(["task", "owner", "deadline", "priority", "status", "meeting", "meeting_day", "evidence", "link"])
        for it in db.items(kinds=("action",)):
            if it["status"] != "dismissed":
                w.writerow([it["title"], it["owner"] or "", it["deadline"] or "", it["priority"], it["status"], it["meeting"],
                            it["meeting_day"], it["evidence"] or "", it["remote_url"] or ""])
        return Response("\ufeff" + out.getvalue(), mimetype="text/csv",
                        headers={"Content-Disposition": "attachment; filename=meeting_tasks.csv"})

    return app


def serve(port=8120, log=print):
    from waitress import serve as run
    log(f"Dashboard ready at http://127.0.0.1:{port}  (press Ctrl+C to stop). Follow ups run daily while it is open.")
    run(create_app(), host="127.0.0.1", port=port, threads=6)
