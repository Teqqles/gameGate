import tomllib
from dataclasses import dataclass


@dataclass(frozen=True)
class Config:
    kid_user: str = "kid"
    weekday_minutes: int = 120
    weekend_minutes: int = 180
    day_start_hour: int = 4
    warn_minutes: tuple = (15, 5, 1)
    games: tuple = ("mcpelauncher-client", "org.vinegarhq.Sober")
    count_youtube: bool = True


def load_config(path):
    with open(path, "rb") as f:
        raw = tomllib.load(f)
    known = {k: raw[k] for k in Config.__dataclass_fields__ if k in raw}
    for key in ("warn_minutes", "games"):
        if key in known:
            known[key] = tuple(known[key])
    return Config(**known)
