import json
import logging
import os
from dataclasses import asdict

from gamegate.budget import DayUsage

log = logging.getLogger("gamegate")


def save_state(path, days, banned_until=0):
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"days": {k: asdict(v) for k, v in days.items()},
                   "banned_until": banned_until}, f)
        f.flush()
        # Pulling the plug must not lose today's usage.
        os.fsync(f.fileno())
    os.replace(tmp, path)


def write_status(path, status):
    """Publish the current status for the web page. Lives in memory, not on disk."""
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(status, f)
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except OSError as e:
        # The page is a convenience; failing to update it must not stop the limit.
        log.warning("could not write %s: %s", path, e)


def load_state(path):
    """Return (days, banned_until)."""
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
        days = {k: DayUsage(**v) for k, v in raw.get("days", {}).items()}
        return days, float(raw.get("banned_until", 0))
    except FileNotFoundError:
        return {}, 0
    except (OSError, ValueError, TypeError, AttributeError) as e:
        log.error("state file %s unreadable, starting afresh: %s", path, e)
        return {}, 0
