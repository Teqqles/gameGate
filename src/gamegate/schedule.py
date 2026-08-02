import datetime
from dataclasses import dataclass


@dataclass(frozen=True)
class WindowSpec:
    name: str
    start: datetime.time
    end: datetime.time
    base_minutes: int


def default_windows() -> list[WindowSpec]:
    return [
        WindowSpec("morning", datetime.time(6, 0), datetime.time(12, 0), 60),
        WindowSpec("evening", datetime.time(17, 0), datetime.time(20, 30), 30),
    ]


def _in_span(t: datetime.time, w: WindowSpec) -> bool:
    return w.start <= t < w.end


def current_window(now, windows, weekend_pool_minutes=120):
    t = now.time()
    is_weekend = now.weekday() >= 5  # Sat=5, Sun=6
    active = any(_in_span(t, w) for w in windows)
    if is_weekend:
        return ("weekend", weekend_pool_minutes) if active else None
    for w in windows:
        if _in_span(t, w):
            return (w.name, w.base_minutes)
    return None


def scaled_minutes(base_minutes: int, band: str) -> int:
    return base_minutes * 2 if band == "teen" else base_minutes
