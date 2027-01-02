"""Daily allowance, keyed by date.

Usage is stored per day rather than as one running balance, so a wrong clock at
boot that later corrects itself cannot wipe or refill today's time.
"""
import datetime
from dataclasses import dataclass, replace

KEEP_DAYS = 30


@dataclass(frozen=True)
class DayUsage:
    used_seconds: float = 0.0
    bonus_seconds: int = 0


def budget_day(now, day_start_hour):
    return (now - datetime.timedelta(hours=day_start_hour)).date()


def allowance_seconds(day, cfg):
    minutes = cfg.weekend_minutes if day.weekday() >= 5 else cfg.weekday_minutes
    return minutes * 60


def remaining_seconds(day, usage, cfg):
    return max(0, allowance_seconds(day, cfg) + usage.bonus_seconds - usage.used_seconds)


def adjust(day, usage, minutes, cfg):
    """Add (or, if negative, remove) minutes for one day only."""
    floor = usage.used_seconds - allowance_seconds(day, cfg)
    # Never go below "nothing left", so a later grant is worth its full value.
    bonus = max(floor, usage.bonus_seconds + minutes * 60)
    return replace(usage, bonus_seconds=bonus)


def prune(days):
    return {k: days[k] for k in sorted(days)[-KEEP_DAYS:]}
