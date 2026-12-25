"""The daily limit itself. No clocks, signals or files: the daemon passes in the
time and process list, then carries out the actions returned."""
import datetime
from dataclasses import dataclass, replace

from gamegate.budget import (
    DayUsage, adjust, allowance_seconds, budget_day, prune, remaining_seconds,
)
from gamegate.games import find_games

KILL_AFTER_SECONDS = 10    # time a game gets to exit before it is forced
MAX_STEP_SECONDS = 30      # most a single stalled step may charge
REMIND_EVERY_SECONDS = 30  # so repeated relaunching does not spam
SUSPEND_GRACE_SECONDS = 60  # time to save before a suspension logs the child out
END_SESSION_EVERY_SECONDS = 15


@dataclass(frozen=True)
class Notify:
    title: str
    body: str
    urgent: bool = True


@dataclass(frozen=True)
class Stop:
    pid: int
    force: bool


@dataclass(frozen=True)
class EndSession:
    force: bool


def format_time(seconds):
    if 0 < seconds < 60:
        return "under 1m"
    minutes = int(seconds) // 60
    hours, minutes = divmod(minutes, 60)
    if hours >= 24:
        return f"{hours // 24}d {hours % 24}h"
    return f"{hours}h {minutes:02d}m" if hours else f"{minutes}m"


class Gate:
    def __init__(self, cfg, days=None, banned_until=0):
        self.cfg = cfg
        self.days = dict(days or {})
        self.banned_until = banned_until  # seconds since 1970
        self.playing = ()
        self._last_mono = None
        self._suspended_at = None
        self._ended_at = None
        self._closing = {}
        self._last_reminder = None

    def _today(self, now):
        day = budget_day(now, self.cfg.day_start_hour)
        return day, self.days.get(day.isoformat(), DayUsage())

    def _store(self, day, usage):
        self.days = prune({**self.days, day.isoformat(): usage})

    def remaining(self, now):
        return remaining_seconds(*self._today(now), self.cfg)

    def ban_left(self, now):
        return max(0, self.banned_until - now.timestamp())

    def step(self, now, mono, procs, youtube_pids=()):
        elapsed = 0 if self._last_mono is None else mono - self._last_mono
        elapsed = min(max(elapsed, 0), MAX_STEP_SECONDS)
        self._last_mono = mono

        if self.ban_left(now) > 0:
            self.playing = ()
            return self._suspend(now, mono, procs)
        self._suspended_at = self._ended_at = None

        games = find_games(procs, self.cfg.games)
        games.update({p: "YouTube" for p in procs if p.pid in youtube_pids})
        was_playing = bool(self.playing)
        self.playing = tuple(sorted(set(games.values())))
        before = self.remaining(now)

        if games and before > 0:
            day, usage = self._today(now)
            self._store(day, replace(usage, used_seconds=usage.used_seconds + elapsed))
        left = self.remaining(now)

        if left <= 0:
            return self._close(mono, procs, games)
        self._closing = {}
        if not games:
            return []
        if not was_playing:
            return [Notify("Game time", f"{format_time(left)} left today.", urgent=False)]
        return self._warn(before, left)

    def _suspend(self, now, mono, procs):
        actions = []
        if self._suspended_at is None:
            self._suspended_at = mono
            if procs:
                actions.append(Notify(
                    f"Suspended for {format_time(self.ban_left(now))}",
                    "Save your work. You will be logged out in 1 minute."))
        elapsed = mono - self._suspended_at
        if (procs and elapsed >= SUSPEND_GRACE_SECONDS
                and (self._ended_at is None
                     or mono - self._ended_at >= END_SESSION_EVERY_SECONDS)):
            # Ask first; force only if something survived the first attempt.
            actions.append(EndSession(force=self._ended_at is not None))
            self._ended_at = mono
        elif not procs:
            self._ended_at = None
        return actions

    def _ban_ends(self):
        return f"{datetime.datetime.fromtimestamp(self.banned_until):%A %d %B at %H:%M}"

    def _warn(self, before, left):
        crossed = [m for m in self.cfg.warn_minutes if left <= m * 60 < before]
        if not crossed:
            return []
        minutes = min(crossed)
        unit = "minute" if minutes == 1 else "minutes"
        return [Notify(f"{minutes} {unit} of game time left",
                       "Save your game. Games and YouTube stop when time runs out.")]

    def _close(self, mono, procs, games):
        # Keep following processes already told to stop: once a game's launcher
        # exits, its leftovers are no longer recognisable as part of the game.
        alive = {p.key for p in procs}
        self._closing = {k: t for k, t in self._closing.items() if k in alive}
        actions = []
        new = [p for p in games if p.key not in self._closing]
        if new and (self._last_reminder is None
                    or mono - self._last_reminder >= REMIND_EVERY_SECONDS):
            self._last_reminder = mono
            actions.append(Notify("Game time is up", "No more games or YouTube today."))
        actions += [Stop(pid, force=True) for (pid, _), since in self._closing.items()
                    if mono - since >= KILL_AFTER_SECONDS]
        for p in new:
            self._closing[p.key] = mono
            actions.append(Stop(p.pid, force=False))
        return actions

    def status(self, now):
        day, usage = self._today(now)
        return {
            "name": self.cfg.kid_user.capitalize(),
            "left": self.remaining(now),
            "used": usage.used_seconds,
            "allowance": allowance_seconds(day, self.cfg),
            "bonus": usage.bonus_seconds,
            "playing": list(self.playing),
            "day_start_hour": self.cfg.day_start_hour,
            "ban_left": self.ban_left(now),
            "ban_ends": self._ban_ends() if self.ban_left(now) else "",
        }

    def admin(self, action, minutes, now):
        """Handle a gamegate-admin command. Returns (ok, message)."""
        day, usage = self._today(now)
        if action == "grant":
            self._store(day, adjust(day, usage, minutes, self.cfg))
        elif action == "revoke":
            self._store(day, adjust(day, usage, -minutes, self.cfg))
        elif action == "reset":
            self._store(day, DayUsage())
        elif action == "ban" and minutes > 0:
            self.banned_until = now.timestamp() + minutes * 60
        elif action == "unban":
            self.banned_until = 0
        elif action != "status":
            return False, f"unknown action: {action}"
        day, usage = self._today(now)
        banned = [f"SUSPENDED for {format_time(self.ban_left(now))}, "
                  f"until {self._ban_ends()}"] if self.ban_left(now) else []
        return True, "\n".join(banned + [
            f"{day:%A %d %B}: {format_time(self.remaining(now))} left",
            f"used {format_time(usage.used_seconds)} of "
            f"{format_time(allowance_seconds(day, self.cfg))}, "
            f"adjusted by {usage.bonus_seconds / 60:+.0f}m",
            f"playing now: {', '.join(self.playing) or 'nothing'}",
        ])
