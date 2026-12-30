import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

KEYS = ("GROQ_API_KEY", "GEMINI_API_KEY", "TASK_TOOL", "AUTO_PUSH", "SMTP_HOST", "EXTRACTOR", "TRELLO_KEY", "TRELLO_TOKEN",
        "TRELLO_LIST_ID", "ASANA_TOKEN", "ASANA_PROJECT_ID", "JIRA_SITE", "JIRA_EMAIL", "JIRA_TOKEN", "JIRA_PROJECT_KEY",
        "FOLLOWUP_LANGUAGE", "FOLLOWUP_HOURS")


@pytest.fixture()
def home(tmp_path, monkeypatch):
    from meetact import config, db
    monkeypatch.setattr(config, "DATA", tmp_path / "data")
    monkeypatch.setattr(config, "SETTINGS", tmp_path / ".env")
    for k in KEYS:
        monkeypatch.delenv(k, raising=False)
    config.ensure_dirs()
    db.init()
    return tmp_path


@pytest.fixture()
def demo_ids(home):
    from datetime import date
    from meetact import demo
    return demo.build(force=True, today=date(2026, 12, 30))
