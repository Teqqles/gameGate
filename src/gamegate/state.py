import json
import logging
import os
from dataclasses import asdict

from gamegate.budget import DayUsage

log = logging.getLogger("gamegate")


def save_state(path, snapshot):
    """Save what Gate.snapshot() returns."""
    data = {**snapshot, "days": {k: asdict(v) for k, v in snapshot["days"].items()}}
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f)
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
    """Return the saved values as arguments for Gate. Missing ones use its defaults."""
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
        saved = {"days": {k: DayUsage(**v) for k, v in raw.get("days", {}).items()}}
        for key, kind in (("banned_until", float), ("pin_failures", int),
                          ("pin_locked_until", float), ("open_until", int)):
            if key in raw:
                saved[key] = kind(raw[key])
        return saved
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, TypeError, AttributeError) as e:
        log.error("state file %s unreadable, starting afresh: %s", path, e)
        return {}
