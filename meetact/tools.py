"""Project tools the tasks go to. Each connector creates a task, adds a comment and reads whether it is done.

Settings (in the local .env, entered on the dashboard):
  Trello  TRELLO_KEY, TRELLO_TOKEN, TRELLO_LIST_ID
  Asana   ASANA_TOKEN, ASANA_PROJECT_ID
  Jira    JIRA_SITE (https://yourteam.atlassian.net), JIRA_EMAIL, JIRA_TOKEN, JIRA_PROJECT_KEY
The built in board needs nothing: tasks stay in this app and can be exported as CSV.
"""
import os

import requests

FIELDS = {
    "trello": ["TRELLO_KEY", "TRELLO_TOKEN", "TRELLO_LIST_ID"],
    "asana": ["ASANA_TOKEN", "ASANA_PROJECT_ID"],
    "jira": ["JIRA_SITE", "JIRA_EMAIL", "JIRA_TOKEN", "JIRA_PROJECT_KEY"],
}
TITLES = {"board": "Built in board", "trello": "Trello", "asana": "Asana", "jira": "Jira"}


class ToolError(Exception):
    pass


def ready(tool):
    return tool == "board" or all(os.environ.get(k) for k in FIELDS.get(tool, ["missing"]))


def active():
    tool = os.environ.get("TASK_TOOL", "board")
    return tool if tool in TITLES else "board"


def describe(item):
    lines = [item["title"], "", f"From the meeting \"{item['meeting']}\" on {item['meeting_day']}."]
    if item.get("evidence"):
        lines.append(f"Said in the meeting: \"{item['evidence']}\"")
    if item.get("owner"):
        lines.append(f"Owner: {item['owner']}")
    return "\n".join(lines)


def _check(r, name):
    if r.status_code in (401, 403):
        raise ToolError(f"{name} rejected the credentials")
    if not r.ok:
        raise ToolError(f"{name} answered {r.status_code}: {r.text[:200]}")
    return r.json() if r.content else {}


class Trello:
    name = "Trello"

    def __init__(self, session=None):
        self.s = session or requests.Session()
        self.auth = {"key": os.environ["TRELLO_KEY"], "token": os.environ["TRELLO_TOKEN"]}

    def create(self, item):
        params = {**self.auth, "idList": os.environ["TRELLO_LIST_ID"], "name": item["title"][:250], "desc": describe(item)}
        if item.get("deadline"):
            params["due"] = f"{item['deadline']}T17:00:00"
        js = _check(self.s.post("https://api.trello.com/1/cards", params=params, timeout=30), self.name)
        return js["id"], js.get("shortUrl") or js.get("url")

    def comment(self, remote_id, text):
        _check(self.s.post(f"https://api.trello.com/1/cards/{remote_id}/actions/comments",
                           params={**self.auth, "text": text}, timeout=30), self.name)

    def is_done(self, remote_id):
        js = _check(self.s.get(f"https://api.trello.com/1/cards/{remote_id}", params={**self.auth, "fields": "dueComplete,closed"},
                               timeout=30), self.name)
        return bool(js.get("dueComplete") or js.get("closed"))


class Asana:
    name = "Asana"

    def __init__(self, session=None):
        self.s = session or requests.Session()
        self.h = {"Authorization": f"Bearer {os.environ['ASANA_TOKEN']}"}

    def create(self, item):
        data = {"name": item["title"][:250], "notes": describe(item), "projects": [os.environ["ASANA_PROJECT_ID"]]}
        if item.get("deadline"):
            data["due_on"] = item["deadline"]
        if item.get("owner_email"):
            data["assignee"] = item["owner_email"]
        js = _check(self.s.post("https://app.asana.com/api/1.0/tasks", json={"data": data}, headers=self.h, timeout=30),
                    self.name)["data"]
        return js["gid"], js.get("permalink_url")

    def comment(self, remote_id, text):
        _check(self.s.post(f"https://app.asana.com/api/1.0/tasks/{remote_id}/stories", json={"data": {"text": text}},
                           headers=self.h, timeout=30), self.name)

    def is_done(self, remote_id):
        js = _check(self.s.get(f"https://app.asana.com/api/1.0/tasks/{remote_id}", params={"opt_fields": "completed"},
                               headers=self.h, timeout=30), self.name)
        return bool(js["data"].get("completed"))


class Jira:
    name = "Jira"

    def __init__(self, session=None):
        self.s = session or requests.Session()
        self.site = os.environ["JIRA_SITE"].rstrip("/")
        self.s.auth = (os.environ["JIRA_EMAIL"], os.environ["JIRA_TOKEN"])

    @staticmethod
    def _doc(text):
        return {"type": "doc", "version": 1, "content": [{"type": "paragraph", "content": [{"type": "text", "text": line}]}
                                                          for line in text.split("\n") if line.strip()]}

    def create(self, item):
        fields = {"project": {"key": os.environ["JIRA_PROJECT_KEY"]}, "summary": item["title"][:250],
                  "issuetype": {"name": os.environ.get("JIRA_ISSUE_TYPE", "Task")}, "description": self._doc(describe(item))}
        if item.get("deadline"):
            fields["duedate"] = item["deadline"]
        js = _check(self.s.post(f"{self.site}/rest/api/3/issue", json={"fields": fields}, timeout=30), self.name)
        return js["key"], f"{self.site}/browse/{js['key']}"

    def comment(self, remote_id, text):
        _check(self.s.post(f"{self.site}/rest/api/3/issue/{remote_id}/comment", json={"body": self._doc(text)}, timeout=30),
               self.name)

    def is_done(self, remote_id):
        js = _check(self.s.get(f"{self.site}/rest/api/3/issue/{remote_id}", params={"fields": "status"}, timeout=30), self.name)
        return js["fields"]["status"]["statusCategory"]["key"] == "done"


CONNECTORS = {"trello": Trello, "asana": Asana, "jira": Jira}


def connector(tool=None):
    tool = tool or active()
    if tool == "board":
        return None
    if not ready(tool):
        raise ToolError(f"{TITLES[tool]} is not connected yet: fill in its settings")
    return CONNECTORS[tool]()
