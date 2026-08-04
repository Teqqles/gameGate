import hashlib
import hmac
import re
import secrets
import tomllib
import datetime
from dataclasses import dataclass, field
from gamegate.schedule import WindowSpec

_DEFAULTS = {
    "birth_year": 2017,
    "english_region": "UK",
    "accept_both": False,
    "extend_minutes": 15,
    "extend_cap_minutes": 30,
    "weekend_pool_minutes": 120,
    "pin_salt": "CHANGE_ME",
    "pin_hash": "",
    "kid_user": "kid",
}


def hash_pin(pin: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac(
        "sha256", pin.encode("utf-8"), salt.encode("utf-8"), 100_000
    ).hex()


def verify_pin(pin: str, salt: str, expected_hex: str) -> bool:
    if not expected_hex:
        return False
    return hmac.compare_digest(hash_pin(pin, salt), expected_hex)


def set_pin_in_file(path: str, new_pin: str) -> tuple[str, str]:
    """Regenerate salt + hash for `new_pin` and rewrite pin_salt/pin_hash in the
    TOML file in place, preserving every other line. Returns (salt, hash).

    A fresh random salt is generated each time so the stored hash always matches
    the new PIN. Line-based rewrite (not a full TOML re-dump) keeps comments and
    window blocks intact.
    """
    salt = secrets.token_hex(16)
    h = hash_pin(new_pin, salt)
    with open(path, "r", encoding="utf-8") as f:
        text = f.read()
    text, n_salt = re.subn(r'^pin_salt = .*$', f'pin_salt = "{salt}"', text, flags=re.M)
    text, n_hash = re.subn(r'^pin_hash = .*$', f'pin_hash = "{h}"', text, flags=re.M)
    # If the keys were somehow absent, append them so the PIN still takes effect.
    if n_salt == 0:
        text += f'\npin_salt = "{salt}"\n'
    if n_hash == 0:
        text += f'pin_hash = "{h}"\n'
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return salt, h


def _parse_time(s: str) -> datetime.time:
    h, m = s.split(":")
    return datetime.time(int(h), int(m))


@dataclass
class Config:
    birth_year: int
    english_region: str
    accept_both: bool
    extend_minutes: int
    extend_cap_minutes: int
    weekend_pool_minutes: int
    pin_salt: str
    pin_hash: str
    kid_user: str
    windows: list = field(default_factory=list)


def load_config(path: str) -> Config:
    with open(path, "rb") as f:
        raw = tomllib.load(f)
    merged = {**_DEFAULTS, **{k: raw[k] for k in _DEFAULTS if k in raw}}
    windows = [
        WindowSpec(
            w["name"], _parse_time(w["start"]), _parse_time(w["end"]), int(w["base_minutes"])
        )
        for w in raw.get("window", [])
    ]
    return Config(windows=windows, **merged)
