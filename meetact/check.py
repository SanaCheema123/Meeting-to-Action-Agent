"""Offline self check of every part on the demo meetings, in a temporary folder."""
import os
import shutil
import tempfile
from datetime import date
from pathlib import Path


def run(log=print):
    from . import config
    saved = (config.DATA, config.SETTINGS)
    tmp = Path(tempfile.mkdtemp(prefix="meetact_check_"))
    keep = {k: os.environ.pop(k) for k in list(os.environ) if k in ("GROQ_API_KEY", "GEMINI_API_KEY", "TASK_TOOL", "AUTO_PUSH",
                                                                     "SMTP_HOST", "EXTRACTOR")}
    results = []

    def step(name, fn):
        try:
            detail = fn() or ""
            results.append(True)
            log(f"GREEN {name} {detail}")
        except Exception as error:                              # report and continue
            results.append(False)
            log(f"RED   {name}: {error}")

    try:
        config.DATA, config.SETTINGS = tmp / "data", tmp / ".env"
        config.ensure_dirs()
        from . import db, demo, transcribe, workflow
        db.init()
        step("audio tools", lambda: f"(ffmpeg at {transcribe.ffmpeg()})")
        ids = []
        step("demo meetings", lambda: ids.extend(demo.build(force=True, today=date.today())) or f"({len(ids)} meetings)")

        def reading():
            names = {p["id"]: p["name"] for p in db.people()}
            counts = []
            for mid in ids:
                workflow.extract_meeting(mid, "rules", log=lambda m: None)
                acts = db.items(mid, kinds=("action",))
                assert acts and all(a["owner_id"] for a in acts), "a task has no owner"
                counts.append(len(acts))
            urdu = db.items(ids[1], kinds=("action",))
            assert {names[a["owner_id"]] for a in urdu} == {"Zara Qureshi", "Bilal Ahmed"}
            return f"({sum(counts)} tasks with owners, Urdu owners matched)"
        step("finding tasks in English, Urdu and mixed", reading)

        def push_and_follow():
            for it in db.items(ids[0], kinds=("action",)):
                db.update_item(it["id"], status="approved")
            pushed, problems = workflow.push(ids[0])
            assert pushed and not problems
            r = workflow.follow_up(force=True)
            return f"({pushed} tasks on the board, {len(r['sent'])} follow ups for overdue tasks)"
        step("board and follow ups", push_and_follow)

        def dashboard():
            from .server import create_app
            app = create_app(scheduler=False).test_client()
            st = app.get("/api/state").get_json()
            assert len(st["meetings"]) == 3
            r = app.post("/api/meetings", data={"title": "Quick", "day": date.today().isoformat(),
                                                "text": "Ali: Hira, please send the invoice by Friday."})
            assert r.status_code == 200, r.get_json()
            assert app.get("/api/export.csv").status_code == 200
            return "(pages, new meeting and CSV export work)"
        step("dashboard", dashboard)
    finally:
        config.DATA, config.SETTINGS = saved
        os.environ.update(keep)
        shutil.rmtree(tmp, ignore_errors=True)
    log(f"{sum(results)} of {len(results)} checks passed")
    return all(results)
