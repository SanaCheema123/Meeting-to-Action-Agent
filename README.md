# Meeting to Action Agent


https://github.com/user-attachments/assets/e7eaa435-0e17-4e63-a8b4-5efffddd384b


Meetings in Urdu, English or a mix of both are transcribed, and the decisions, tasks (with owner and deadline) and
open questions are pulled out. After a quick review the tasks go to the team's project tool (Trello, Asana, Jira, or
the built in board), and overdue tasks get a daily follow up.

## How it works

1. **Transcription.** A recording (mp3, wav, m4a, mp4 and more) is cut into 10 minute pieces and transcribed with
   Whisper large v3 on Groq (free key), or offline on this computer with faster-whisper. A short mixed Urdu and English
   prompt keeps Urdu in Urdu script and English words in English. Finished pieces are saved, so a stopped transcription
   continues where it was. Transcripts can also be pasted or uploaded (txt, vtt, srt).
2. **Reading the meeting.** An AI model (Groq or Gemini) lists decisions, tasks and open questions as JSON. Every item
   must quote the transcript word for word; items whose quote is not in the transcript are dropped. Owners must be
   people of the team (matched by name and by other spellings such as the Urdu spelling) and deadlines are checked.
   Without a key, built in rules read common English, Urdu and Roman Urdu phrasings ("Bilal will ... by Friday",
   "کل تک کر دوں گی", "Usman, shortlist kal tak share kar dein") and skip confirmations such as "theek hai, kar dunga".
3. **Deadlines.** Said deadlines are turned into dates relative to the meeting day: Friday, جمعہ تک, kal tak,
   next week, اگلے ہفتے, 15 January, end of month, within 3 days.
4. **Review and push.** Tasks are proposals until approved (or sent automatically when they have an owner and a
   deadline, if that setting is on). Each task in the tool carries the meeting, the date and the quote.
5. **Follow ups.** Once a day after a set hour, each overdue task gets one reminder, in English or Urdu: a comment in
   the project tool, an email when SMTP is set, and a ready WhatsApp link on the dashboard. Tasks closed in the tool are
   marked done first, so finished work is never chased.

## Run

```
python run.py demo                   # demo team and three meetings (English, Urdu, mixed)
python run.py dashboard --port 8120  # http://127.0.0.1:8120
python run.py demo-audio             # demo recordings with neural voices, to try transcription (needs internet)
python run.py process data/audio/demo_english_meeting.mp3 --title "Product sync" --day 2026-12-21
python run.py followup               # send follow ups now
python run.py check                  # quick offline self test
python -m pytest -q
```

Keys and tool settings are entered under Settings and kept in the local `.env` file.

| Tool | Settings |
|---|---|
| Trello | API key, token, list id |
| Asana | personal access token, project id (assignee by email) |
| Jira Cloud | site, email, API token, project key |

## Layout

```
meetact/
  transcribe.py   Whisper on Groq or faster-whisper, in resumable pieces
  transcript.py   text, VTT and SRT transcripts
  dates.py        deadlines in English, Urdu and Roman Urdu
  extract.py      AI reading with quote checks, and the built in rules
  tools.py        Trello, Asana and Jira
  workflow.py     processing, pushing and follow ups
  db.py           meetings, people and items (SQLite)
  server.py       dashboard API
  web/            dashboard (fonts under the SIL Open Font License)
run.py
tests/
```
