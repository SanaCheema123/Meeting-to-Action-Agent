"""Meeting to action: transcribe meetings in Urdu, English or both, find decisions and tasks, send the tasks to
the project tool and follow up on overdue ones.

  python run.py dashboard  [--port 8120]
  python run.py demo       [--fresh]        demo team and three meetings (English, Urdu, mixed)
  python run.py demo-audio                  makes demo recordings with neural voices (needs internet)
  python run.py process FILE --title T --day YYYY-MM-DD [--engine groq|local] [--language auto|ur|en]
  python run.py followup                    send follow ups for overdue tasks now
  python run.py check                       quick offline self test
"""
import argparse
import sys
from datetime import date

from meetact import config


def main(argv=None):
    p = argparse.ArgumentParser(description="Meeting to action")
    p.add_argument("step", choices=["dashboard", "demo", "demo-audio", "process", "followup", "check"])
    p.add_argument("file", nargs="?")
    p.add_argument("--title", default="Meeting")
    p.add_argument("--day", default=date.today().isoformat())
    p.add_argument("--engine", default="groq", choices=["groq", "local"])
    p.add_argument("--language", default="auto", choices=["auto", "ur", "en"])
    p.add_argument("--port", type=int, default=8120)
    p.add_argument("--fresh", action="store_true")
    a = p.parse_args(argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    config.ensure_dirs()
    config.load_settings()
    from meetact import db, workflow
    db.init()
    try:
        if a.step == "check":
            from meetact import check
            return 0 if check.run() else 1
        if a.step == "dashboard":
            from meetact import server
            server.serve(a.port)
        elif a.step == "demo":
            from meetact import demo
            ids = demo.build(force=a.fresh)
            for mid in ids or []:
                r = workflow.extract_meeting(mid, log=print)
                print(f"meeting {mid}: {r['items']} items found by {r['extractor']}")
            if not ids:
                print("demo meetings already exist (use --fresh to make them again)")
        elif a.step == "demo-audio":
            from meetact import demo_audio
            for path in demo_audio.make():
                print(f"recording ready: {path}")
        elif a.step == "process":
            from pathlib import Path
            if not a.file:
                raise db.InputError("give an audio or transcript file")
            f = Path(a.file)
            if f.suffix.lower() in (".txt", ".vtt", ".srt"):
                mid, r = workflow.process(a.title, a.day, text=f.read_text(encoding="utf-8-sig"))
            else:
                mid, r = workflow.process(a.title, a.day, audio=str(f), engine=a.engine, language=a.language)
            items = db.items(mid)
            print(f"meeting {mid}: {r['items']} items found by {r['extractor']}")
            for it in items:
                print(f"  {it['kind']:9s} {it['title']}  |  {it['owner'] or '-'}  |  {it['deadline'] or '-'}")
        elif a.step == "followup":
            r = workflow.follow_up(force=True)
            print(f"{len(r['sent'])} reminders sent, {r['closed']} tasks found closed in the project tool")
    except Exception as error:                                # plain message on the command line
        from meetact import tools, transcribe
        if isinstance(error, (db.InputError, tools.ToolError, transcribe.TranscribeError)):
            print(f"RED {error}")
            return 1
        raise
    return 0


if __name__ == "__main__":
    sys.exit(main())
