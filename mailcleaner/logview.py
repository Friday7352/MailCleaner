"""Read the newest lines of mailcleaner.log for the dashboard's Logs page."""
from __future__ import annotations

import re
from pathlib import Path

LOG_NAME = "mailcleaner.log"
MAX_LINES = 2000
# The file rotates at 2 MB; reading the last 512 KB is plenty for 2000 lines and keeps each poll cheap.
READ_BYTES = 512 * 1024
# "2026-12-05 20:41:07,123 WARNING mailcleaner.classifier: message"
LINE = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)(?:,\d+)? (DEBUG|INFO|WARNING|ERROR|CRITICAL) ([\w.]+): ?(.*)$")
PROBLEMS = {"WARNING", "ERROR", "CRITICAL"}


def log_file(log_dir: Path) -> Path:
    return Path(log_dir) / LOG_NAME


def _parse(raw: list[str]) -> list[dict]:
    """Turn raw lines into entries. Lines without a header (tracebacks) join the entry above them."""
    entries: list[dict] = []
    for text in raw:
        m = LINE.match(text)
        if m:
            entries.append({"time": m.group(1), "level": m.group(2), "source": m.group(3).removeprefix("mailcleaner."),
                            "message": m.group(4)})
        elif entries:
            entries[-1]["message"] += "\n" + text
        elif text.strip():
            # The read started mid-traceback; keep it rather than dropping it silently.
            entries.append({"time": "", "level": "INFO", "source": "", "message": text})
    return entries


def tail(log_dir: Path, lines: int = 300, problems_only: bool = False) -> dict:
    """Newest entries first-to-last (oldest at top), capped at `lines`."""
    lines = max(1, min(int(lines), MAX_LINES))
    path = log_file(log_dir)
    if not path.exists():
        return {"entries": [], "size": 0, "path": str(path), "exists": False}
    size = path.stat().st_size
    with open(path, "rb") as f:
        if size > READ_BYTES:
            f.seek(size - READ_BYTES)
            f.readline()  # drop the partial first line
        data = f.read()
    raw = data.decode("utf-8", errors="replace").splitlines()
    entries = _parse(raw)
    if problems_only:
        entries = [e for e in entries if e["level"] in PROBLEMS]
    return {"entries": entries[-lines:], "size": size, "path": str(path), "exists": True}
