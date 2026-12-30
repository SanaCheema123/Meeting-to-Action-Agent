import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
SETTINGS = ROOT / ".env"


def ensure_dirs():
    for d in (DATA, DATA / "audio", DATA / "chunks"):
        d.mkdir(parents=True, exist_ok=True)


def db_file():
    return DATA / "meetings.db"


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def load_settings():
    if SETTINGS.exists():
        for line in SETTINGS.read_text(encoding="utf-8").splitlines():
            key, sep, value = line.partition("=")
            if sep and key.strip() and not key.strip().startswith("#"):
                os.environ.setdefault(key.strip(), value.strip())


def save_setting(key, value):
    lines = SETTINGS.read_text(encoding="utf-8").splitlines() if SETTINGS.exists() else []
    lines = [x for x in lines if x.partition("=")[0].strip() != key]
    if value not in (None, ""):
        lines.append(f"{key}={value}")
        os.environ[key] = str(value)
    else:
        os.environ.pop(key, None)
    SETTINGS.write_text("\n".join(lines) + "\n", encoding="utf-8")


def setting(key, default=""):
    return os.environ.get(key, default)
