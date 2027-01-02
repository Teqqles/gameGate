import tomllib
from dataclasses import dataclass

from gamegate.hours import parse_hours


@dataclass(frozen=True)
class Config:
    kid_user: str = "kid"
    weekday_minutes: int = 120
    weekend_minutes: int = 180
    weekday_hours: tuple = ("06:00-12:00", "17:00-20:30")
    weekend_hours: tuple = ("06:00-12:00", "17:00-20:30")
    day_start_hour: int = 4
    warn_minutes: tuple = (15, 5, 1)
    games: tuple = ("mcpelauncher-client", "org.vinegarhq.Sober")
    sites: tuple = ("YouTube", "TikTok", "Instagram")


def load_config(path):
    with open(path, "rb") as f:
        raw = tomllib.load(f)
    known = {k: raw[k] for k in Config.__dataclass_fields__ if k in raw}
    # Report a typing mistake at start-up, not when the hours are first needed.
    ranges = [parse_hours(known.get(key, getattr(Config, key)))
              for key in ("weekday_hours", "weekend_hours")]
    if not any(ranges):
        raise ValueError("weekday_hours and weekend_hours cannot both be empty")
    for key in ("warn_minutes", "games", "sites", "weekday_hours", "weekend_hours"):
        if key in known:
            known[key] = tuple(known[key])
    # Setting used before other sites were added
    if raw.get("count_youtube") is False and "sites" not in raw:
        known["sites"] = tuple(s for s in Config.sites if s != "YouTube")
    return Config(**known)
