import json
import subprocess
from datetime import date, datetime

import pytest

from meetact import config, dates, db, extract, llm, tools, transcribe, transcript, workflow

WED = date(2026, 12, 30)


@pytest.mark.parametrize("text, expected", [
    ("send it by Friday", "2027-01-01"), ("kal tak bhej dena", "2026-12-31"), ("جمعہ تک تیار کر دوں گی", "2027-01-01"),
    ("اگلے ہفتے تک", "2027-01-08"), ("by 15 January", "2027-01-15"), ("end of month", "2026-12-31"),
    ("within 3 days", "2027-01-02"), ("2027-02-03", "2027-02-03"), ("پیر تک", "2027-01-04"), ("mahine ke aakhir tak", "2026-12-31"),
    ("next Monday", "2027-01-04"),
])
def test_deadlines_in_three_languages(text, expected):
    assert dates.resolve(text, WED)[0].isoformat() == expected


def test_no_deadline():
    assert dates.resolve("we talked about the plan", WED) == (None, None)


def test_transcript_formats():
    segs = transcript.parse_text("[00:05] Ali: hello\n[01:12] Sara: ok will do\nplain line")
    assert [s["speaker"] for s in segs] == ["Ali", "Sara", None] and segs[1]["start"] == 72
    vtt = transcript.parse_text("WEBVTT\n\n00:00:01.000 --> 00:00:04.000\n<v Ali>Hello all</v>\n\n00:01:05,500 --> 00:01:07,000\nSara: ok")
    assert vtt[0]["speaker"] == "Ali" and vtt[1]["start"] == 65.5 and vtt[1]["text"] == "ok"
    assert transcript.language(transcript.parse_text("عثمان: ہم کل بات کریں گے")) == "ur"
    assert transcript.language(transcript.parse_text("Hira: aap shortlist kal tak share kar dein")) == "mixed"


def test_rules_find_owners_deadlines_and_decisions(demo_ids):
    names = {p["id"]: p["name"] for p in db.people()}
    got = {}
    for mid in demo_ids:
        m = db.meeting(mid)
        got[m["title"]] = extract.rules(m["segments"], db.people(), date.fromisoformat(m["day"]))
    en = got["Weekly product sync"]
    acts = [(i["title"], names[i["owner_id"]], i["deadline"]) for i in en if i["kind"] == "action"]
    assert acts == [("Fix the Android crash and send a new build", "Bilal Ahmed", "2026-12-25"),
                    ("Update the app store screenshots", "Hira Khan", "2027-01-01"),
                    ("Write the payment FAQ", "Usman Raza", "2027-01-06")]
    assert sum(i["kind"] == "decision" for i in en) == 2 and any(i["kind"] == "question" for i in en)
    ur = [i for i in got["Sales review (Urdu)"] if i["kind"] == "action"]
    assert {(names[i["owner_id"]], i["deadline"]) for i in ur} == {("Zara Qureshi", "2026-12-25"), ("Bilal Ahmed", "2027-01-01")}
    mixed = [i for i in got["Hiring and office move (mixed)"] if i["kind"] == "action"]
    assert [names[i["owner_id"]] for i in mixed] == ["Usman Raza", "Zara Qureshi", "Bilal Ahmed"]
    assert len(mixed) == 3                                     # "Theek hai, kal tak bhej dunga" is a confirmation, not a task


def test_ai_items_need_real_evidence(demo_ids, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "g" * 30)
    m = db.meeting(demo_ids[0])
    reply = {"decisions": [{"text": "Delay launch to 20 January", "evidence": "we decided to delay the public launch to the 20th of January", "at": 31}],
             "actions": [{"task": "Fix the Android crash", "owner": "Bilal", "deadline": "2026-12-25",
                          "evidence": "I will fix the Android crash and send a new build by Friday.", "at": 46},
                         {"task": "Order pizza", "owner": "Hira", "deadline": "2026-12-01",
                          "evidence": "Hira will order pizza for everyone", "at": 99}],
             "questions": []}
    monkeypatch.setattr(llm.Chat, "model", lambda self: "test")
    monkeypatch.setattr(llm.Chat, "ask_json", lambda self, messages, **k: reply)
    found, name = extract.run(m["segments"], db.people(), date.fromisoformat(m["day"]), "auto", log=lambda x: None)
    assert name == "Groq test" and [i["title"] for i in found] == ["Delay launch to 20 January", "Fix the Android crash"]
    assert found[1]["deadline"] == "2026-12-25"


def test_ai_failure_falls_back_to_rules(demo_ids, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "g" * 30)
    monkeypatch.setattr(llm.Chat, "model", lambda self: (_ for _ in ()).throw(llm.LLMError("offline")))
    m = db.meeting(demo_ids[0])
    _, name = extract.run(m["segments"], db.people(), date.fromisoformat(m["day"]), "auto", log=lambda x: None)
    assert name == "built in rules"


def test_transcription_cuts_pieces_and_resumes(home, monkeypatch):
    audio = home / "talk.wav"
    subprocess.run([transcribe.ffmpeg(), "-loglevel", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=300:duration=25",
                    str(audio)], check=True)
    monkeypatch.setattr(transcribe, "CHUNK_SECONDS", 10)
    calls = []

    def fake(piece, language):
        calls.append(piece.name)
        if len(calls) == 2:
            raise transcribe.TranscribeError("rate limit")
        return [{"start": 1.0, "end": 3.0, "text": f"part {piece.stem}"}]
    monkeypatch.setattr(transcribe, "_groq_piece", fake)
    with pytest.raises(transcribe.TranscribeError):
        transcribe.transcribe(audio, "groq", log=lambda m: None)
    segs = transcribe.transcribe(audio, "groq", log=lambda m: None)
    assert [s["start"] for s in segs] == [1.0, 11.0, 21.0] and calls == ["000.mp3", "001.mp3", "001.mp3", "002.mp3"]


class FakeResponse:
    def __init__(self, data, status=200):
        self.data, self.status_code, self.ok, self.content, self.text = data, status, status < 400, b"x", json.dumps(data)

    def json(self):
        return self.data


class FakeSession:
    def __init__(self, replies):
        self.replies, self.calls, self.auth = replies, [], None

    def post(self, url, **kw):
        self.calls.append(("POST", url, kw))
        return FakeResponse(self.replies.get(("POST", url.split("/")[-1]), {}))

    def get(self, url, **kw):
        self.calls.append(("GET", url, kw))
        return FakeResponse(self.replies.get(("GET", "status"), {}))


ITEM = {"title": "Fix crash", "deadline": "2027-01-05", "meeting": "Sync", "meeting_day": "2026-12-30", "evidence": "I will fix it",
        "owner": "Bilal Ahmed", "owner_email": "bilal@example.com"}


def test_connectors_send_the_right_requests(monkeypatch):
    monkeypatch.setenv("TRELLO_KEY", "k"); monkeypatch.setenv("TRELLO_TOKEN", "t"); monkeypatch.setenv("TRELLO_LIST_ID", "L1")
    s = FakeSession({("POST", "cards"): {"id": "c1", "shortUrl": "https://trello.com/c/c1"}})
    assert tools.Trello(s).create(ITEM) == ("c1", "https://trello.com/c/c1")
    assert s.calls[0][2]["params"]["due"].startswith("2027-01-05") and s.calls[0][2]["params"]["idList"] == "L1"
    monkeypatch.setenv("ASANA_TOKEN", "a"); monkeypatch.setenv("ASANA_PROJECT_ID", "P1")
    s = FakeSession({("POST", "tasks"): {"data": {"gid": "9", "permalink_url": "https://app.asana.com/0/9"}}})
    assert tools.Asana(s).create(ITEM)[0] == "9"
    data = s.calls[0][2]["json"]["data"]
    assert data["due_on"] == "2027-01-05" and data["assignee"] == "bilal@example.com" and data["projects"] == ["P1"]
    monkeypatch.setenv("JIRA_SITE", "https://team.atlassian.net"); monkeypatch.setenv("JIRA_EMAIL", "e@x.com")
    monkeypatch.setenv("JIRA_TOKEN", "j"); monkeypatch.setenv("JIRA_PROJECT_KEY", "OPS")
    s = FakeSession({("POST", "issue"): {"key": "OPS-7"}, ("GET", "status"): {"fields": {"status": {"statusCategory": {"key": "done"}}}}})
    j = tools.Jira(s)
    assert j.create(ITEM) == ("OPS-7", "https://team.atlassian.net/browse/OPS-7")
    assert s.calls[0][2]["json"]["fields"]["duedate"] == "2027-01-05" and j.is_done("OPS-7")


def test_push_follow_up_once_a_day_and_sync(demo_ids, monkeypatch):
    workflow.extract_meeting(demo_ids[0], "rules", log=lambda m: None)
    for it in db.items(demo_ids[0], kinds=("action",)):
        db.update_item(it["id"], status="approved")
    monkeypatch.setenv("TASK_TOOL", "jira")
    for k in ("JIRA_SITE", "JIRA_EMAIL", "JIRA_TOKEN", "JIRA_PROJECT_KEY"):
        monkeypatch.setenv(k, "https://x.atlassian.net" if k == "JIRA_SITE" else "v")
    made, comments, done = [], [], set()

    class FakeJira:
        name = "Jira"

        def create(self, item):
            made.append(item["title"])
            return f"OPS-{len(made)}", f"https://x/OPS-{len(made)}"

        def comment(self, rid, text):
            comments.append((rid, text))

        def is_done(self, rid):
            return rid in done
    monkeypatch.setitem(tools.CONNECTORS, "jira", FakeJira)
    pushed, problems = workflow.push(demo_ids[0])
    assert pushed == 3 and not problems
    now = datetime(2026, 12, 30, 11, 0)
    first = workflow.follow_up(now=now)
    assert [s["title"] for s in first["sent"]] == ["Fix the Android crash and send a new build"]
    assert comments and "was due on 2026-12-25" in comments[0][1] and first["sent"][0]["whatsapp"].startswith("https://wa.me/92")
    assert workflow.follow_up(now=now.replace(hour=15))["sent"] == []                 # not twice the same day
    done.add("OPS-1")
    second = workflow.follow_up(now=datetime(2026, 12, 31, 11, 0))
    assert second["closed"] == 1 and second["sent"] == []


def test_urdu_reminder(demo_ids):
    workflow.extract_meeting(demo_ids[1], "rules", log=lambda m: None)
    it = db.items(demo_ids[1], kinds=("action",))[0]
    assert "براہ کرم" in workflow.message(it, "ur")


def test_auto_push_needs_owner_and_deadline(demo_ids, monkeypatch):
    monkeypatch.setenv("AUTO_PUSH", "1")
    workflow.extract_meeting(demo_ids[2], "rules", log=lambda m: None)
    st = {i["title"]: i["status"] for i in db.items(demo_ids[2], kinds=("action",))}
    assert set(st.values()) == {"pushed"}


def test_dashboard_api(demo_ids):
    from meetact.server import create_app
    app = create_app(scheduler=False).test_client()
    st = app.get("/api/state").get_json()
    assert len(st["meetings"]) == 3 and st["tool"]["active"] == "board"
    r = app.post("/api/meetings", data={"title": "Call", "day": "2026-12-30", "text": "Ali: Bilal, please send the quote by Friday."})
    mid = r.get_json()["meeting_id"]
    acts = app.get(f"/api/meeting/{mid}").get_json()["items"]
    assert acts[0]["owner"] == "Bilal Ahmed" and acts[0]["deadline"] == "2027-01-01"
    from io import BytesIO
    bad = app.post("/api/meetings", data={"title": "x", "day": "2026-12-30", "file": (BytesIO(b"abc"), "rec.mp3")})
    assert bad.status_code == 400 and "Groq key" in bad.get_json()["error"]
    assert app.post(f"/api/item/{acts[0]['id']}", json={"deadline": "not a date"}).status_code == 400
    r = app.post("/api/push", json={"meeting_id": mid, "ids": [acts[0]["id"]]}).get_json()
    assert r["pushed"] == 1
    assert "Bilal Ahmed" in app.get("/api/export.csv").get_data(as_text=True)
    assert app.post("/api/settings", json={"TASK_TOOL": "monday"}).status_code == 400
