"""The parent PIN for the status page, and the brake on guessing it."""
import hashlib
import hmac
import json
import os
import secrets
import sys
import tomllib
from dataclasses import dataclass

PIN_FILE = "/etc/gamegate/pin"
MIN_LENGTH = 4
FREE_TRIES = 5
MAX_LOCK_MINUTES = 60


def _hash(pin, salt):
    return hashlib.pbkdf2_hmac("sha256", pin.encode(), salt.encode(), 100_000).hex()


def _write(path, salt, digest):
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"salt": salt, "hash": digest}, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def save_pin(pin, path=PIN_FILE):
    salt = secrets.token_hex(16)
    _write(path, salt, _hash(pin, salt))


def load_pin(path=PIN_FILE):
    """Return a function that checks a PIN, or None if no PIN is set."""
    try:
        with open(path, encoding="utf-8") as f:
            saved = json.load(f)
        salt, digest = saved["salt"], saved["hash"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return lambda pin: hmac.compare_digest(_hash(pin, salt), digest)


def import_old_pin(config, path=PIN_FILE):
    """Carry over the PIN from the old quiz version's settings, if it had one."""
    try:
        with open(config, "rb") as f:
            old = tomllib.load(f)
    except (OSError, ValueError):
        return False
    if not old.get("pin_hash") or not old.get("pin_salt"):
        return False
    _write(path, old["pin_salt"], old["pin_hash"])
    return True


@dataclass
class PinGuard:
    """Counts wrong PINs since the last right one. After a few, each further
    wrong try doubles the wait, for everyone: guesses can come from any device."""
    failures: int = 0
    locked_until: float = 0

    def wait(self, wall):
        return max(0, self.locked_until - wall)

    def tries_left(self):
        return max(0, FREE_TRIES - self.failures)

    def failed(self, wall):
        self.failures += 1
        if self.failures >= FREE_TRIES:
            minutes = min(MAX_LOCK_MINUTES, 2 ** min(self.failures - FREE_TRIES, 10))
            self.locked_until = wall + minutes * 60

    def clear(self):
        self.failures, self.locked_until = 0, 0


if __name__ == "__main__":  # used by the installer
    sys.exit(0 if import_old_pin(sys.argv[1]) else 1)
