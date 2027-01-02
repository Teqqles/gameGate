"""The hours in which the computer may be used.

Ranges are pairs of minutes since midnight. Times are local wall-clock times.
"""
import datetime
import re
import sys
import tomllib

_RANGE = re.compile(r"(\d\d):(\d\d)-(\d\d):(\d\d)")


def parse_hours(texts):
    """Turn ["06:00-12:00", ...] into sorted, joined-up ranges."""
    if isinstance(texts, str):
        raise ValueError(f'hours must be a list, such as ["{texts}"]')
    ranges = []
    for text in texts:
        match = _RANGE.fullmatch(text)
        h1, m1, h2, m2 = map(int, match.groups()) if match else (0, 0, 0, 0)
        start, end = h1 * 60 + m1, h2 * 60 + m2
        if not start < end <= 24 * 60 or m1 > 59 or m2 > 59:
            raise ValueError(f'bad hours "{text}": use "17:00-20:30", or "00:00-24:00" for all day')
        ranges.append((start, end))
    joined = []
    for start, end in sorted(ranges):
        if joined and start <= joined[-1][1]:
            joined[-1] = (joined[-1][0], max(end, joined[-1][1]))
        else:
            joined.append((start, end))
    return tuple(joined)


def _ranges(day, cfg):
    """That day's (start, end) as datetimes."""
    midnight = datetime.datetime.combine(day, datetime.time())
    hours = cfg.weekend_hours if day.weekday() >= 5 else cfg.weekday_hours
    return [tuple(midnight + datetime.timedelta(minutes=m) for m in pair)
            for pair in parse_hours(hours)]


def closes_at(now, cfg):
    """When the range containing `now` ends, or None if `now` is outside hours."""
    return next((end for start, end in _ranges(now.date(), cfg) if start <= now < end), None)


def opens_at(now, cfg):
    """`now` if inside hours, otherwise the start of the next range."""
    if closes_at(now, cfg):
        return now
    return next(start for days in range(8)
                for start, _ in _ranges(now.date() + datetime.timedelta(days=days), cfg)
                if start > now)


def old_hours(path):
    """The play windows of the old quiz version, or None. They applied every day."""
    try:
        with open(path, "rb") as f:
            windows = tomllib.load(f)["window"]
        hours = [f"{w['start']}-{w['end']}" for w in windows]
        return hours if parse_hours(hours) else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


if __name__ == "__main__":
    # Used by the installer: print settings that keep the old version's hours.
    found = old_hours(sys.argv[1])
    if not found:
        sys.exit(1)
    listed = ", ".join(f'"{h}"' for h in found)
    print(f"weekday_hours = [{listed}]\nweekend_hours = [{listed}]")
