"""The daily limit itself. No clocks, signals or files: the daemon passes in the
time and process list, then carries out the actions returned."""
import datetime
from dataclasses import dataclass, replace

from gamegate.budget import (
    DayUsage, adjust, allowance_seconds, budget_day, prune, remaining_seconds,
)
from gamegate.games import find_games
from gamegate.hours import closes_at, opens_at
from gamegate.pin import PinGuard

KILL_AFTER_SECONDS = 10    # time a game gets to exit before it is forced
MAX_STEP_SECONDS = 30      # most a single stalled step may charge
REMIND_EVERY_SECONDS = 30  # so repeated relaunching does not spam
LOGOUT_GRACE_SECONDS = 60  # time to save before the child is logged out
END_SESSION_EVERY_SECONDS = 15
# Changes the status page offers, in minutes
PAGE_CHOICES = {"add": (15, 30, 60), "remove": (15, 30, 60), "suspend": (30, 60, 120)}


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
    def __init__(self, cfg, days=None, banned_until=0, pin_failures=0,
                 pin_locked_until=0, open_until=0):
        self.cfg = cfg
        self.days = dict(days or {})
        self.banned_until = banned_until  # seconds since 1970
        self.open_until = open_until  # a parent opened the computer outside its hours
        self.guard = PinGuard(pin_failures, pin_locked_until)
        self.playing = ()
        self._last_mono = None
        self._blocked_at = None
        self._ended_at = None
        self._open_left = None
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

    def back_at(self, now):
        """When the child can next log in: `now` itself if they already can."""
        at = now
        if self.ban_left(now):
            at = datetime.datetime.fromtimestamp(self.banned_until)
        return at if at.timestamp() < self.open_until else opens_at(at, self.cfg)

    def is_blocked(self, now):
        return self.back_at(now) > now

    def closes_at(self, now):
        """When the computer next closes, or None if that is over a day away."""
        at = now
        while at < now + datetime.timedelta(days=1):
            end = closes_at(at, self.cfg)
            if at.timestamp() < self.open_until:
                opened = datetime.datetime.fromtimestamp(self.open_until)
                end = max(end, opened) if end else opened
            if end is None:
                return at
            at = end
        return None

    def _suspend(self, minutes, start):
        self.banned_until = start + minutes * 60
        self.open_until = 0

    def page_request(self, action, minutes, pin, check_pin, now):
        """Handle a change asked for on the status page.

        `check_pin` tests a PIN, or is None if none is set. Only the changes the
        page offers are accepted, and nothing happens without the right PIN.
        """
        wall = now.timestamp()
        if minutes not in PAGE_CHOICES.get(action, ()):
            return {"result": "refused"}
        if check_pin is None:
            return {"result": "no_pin"}
        if self.guard.wait(wall):
            return {"result": "locked", "wait": self.guard.wait(wall)}
        if not check_pin(pin):
            self.guard.failed(wall)
            return {"result": "wrong_pin", "wait": self.guard.wait(wall),
                    "tries": self.guard.tries_left()}
        self.guard.clear()
        if action == "suspend":
            self._suspend(minutes, max(wall, self.banned_until))
        else:
            self.admin("grant" if action == "add" else "revoke", minutes, now)
        return {"result": "ok"}

    def snapshot(self):
        """Everything that must survive a restart; matches __init__."""
        return {"days": dict(self.days), "banned_until": self.banned_until,
                "pin_failures": self.guard.failures,
                "pin_locked_until": self.guard.locked_until,
                "open_until": self.open_until}

    def step(self, now, mono, procs, sites=None):
        elapsed = 0 if self._last_mono is None else mono - self._last_mono
        elapsed = min(max(elapsed, 0), MAX_STEP_SECONDS)
        self._last_mono = mono

        if self.is_blocked(now):
            self.playing = ()
            self._open_left = None
            return self._log_out(now, mono, procs)
        self._blocked_at = self._ended_at = None
        return self._warn_closing(now, procs) + self._count(now, mono, elapsed, procs, sites)

    def _warn_closing(self, now, procs):
        closes = self.closes_at(now)
        before, self._open_left = self._open_left, None
        if not procs or not closes:
            return []
        self._open_left = (closes - now).total_seconds()
        # Logging in shortly before closing time counts as reaching the warning.
        minutes = self._reached(float("inf") if before is None else before, self._open_left)
        if minutes is None:
            return []
        return [Notify(f"The computer closes at {closes:%H:%M}",
                       "Save your work. You will be logged out then.")]

    def _count(self, now, mono, elapsed, procs, sites):

        games = find_games(procs, self.cfg.games)
        games.update({p: sites[p.pid] for p in procs if p.pid in (sites or {})})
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

    def _log_out(self, now, mono, procs):
        actions = []
        if self._blocked_at is None:
            self._blocked_at = mono
            if procs:
                actions.append(Notify(
                    f"Suspended for {format_time(self.ban_left(now))}" if self.ban_left(now)
                    else f"The computer is closed until {self.back_at(now):%H:%M}",
                    "Save your work. You will be logged out in 1 minute."))
        elapsed = mono - self._blocked_at
        if (procs and elapsed >= LOGOUT_GRACE_SECONDS
                and (self._ended_at is None
                     or mono - self._ended_at >= END_SESSION_EVERY_SECONDS)):
            # Ask first; force only if something survived the first attempt.
            actions.append(EndSession(force=self._ended_at is not None))
            self._ended_at = mono
        elif not procs:
            self._ended_at = None
        return actions

    def _reached(self, before, left):
        """The warning point passed since the last step, in minutes, or None."""
        return min((m for m in self.cfg.warn_minutes if left <= m * 60 < before), default=None)

    def _warn(self, before, left):
        minutes = self._reached(before, left)
        if minutes is None:
            return []
        unit = "minute" if minutes == 1 else "minutes"
        return [Notify(f"{minutes} {unit} of game time left",
                       "Save your game. Games and video sites stop when time runs out.")]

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
            actions.append(Notify("Game time is up", "No more games or video sites today."))
        actions += [Stop(pid, force=True) for (pid, _), since in self._closing.items()
                    if mono - since >= KILL_AFTER_SECONDS]
        for p in new:
            self._closing[p.key] = mono
            actions.append(Stop(p.pid, force=False))
        return actions

    def status(self, now):
        day, usage = self._today(now)
        back, closes = self.back_at(now), self.closes_at(now)
        return {
            "name": self.cfg.kid_user.capitalize(),
            "left": self.remaining(now),
            "used": usage.used_seconds,
            "allowance": allowance_seconds(day, self.cfg),
            "bonus": usage.bonus_seconds,
            "playing": list(self.playing),
            "day_start_hour": self.cfg.day_start_hour,
            "ban_left": self.ban_left(now),
            "pin_failures": self.guard.failures,
            "pin_wait": self.guard.wait(now.timestamp()),
            "back_left": (back - now).total_seconds(),
            "back_at": f"{back:%A %d %B at %H:%M}",
            "closes": f"{closes:%H:%M}" if closes else "",
        }

    def admin(self, action, minutes, now):
        """Handle a gamegate-admin command. Returns (ok, message)."""
        day, usage = self._today(now)
        if action == "grant":
            self._store(day, adjust(day, usage, minutes, self.cfg))
            if closes_at(now, self.cfg) is None:
                # Extra time is no use on a closed computer, so open it as well.
                # Whole seconds, so converting it to a date and back cannot round it.
                self.open_until = int(max(now.timestamp(), self.open_until)) + minutes * 60
        elif action == "revoke":
            self._store(day, adjust(day, usage, -minutes, self.cfg))
        elif action == "reset":
            self._store(day, DayUsage())
        elif action == "ban" and minutes > 0:
            self._suspend(minutes, now.timestamp())
        elif action == "unban":
            self.banned_until = 0
        elif action == "clear-pin-lock":
            self.guard.clear()
        elif action != "status":
            return False, f"unknown action: {action}"
        day, usage = self._today(now)
        back, closes = self.back_at(now), self.closes_at(now)
        if self.ban_left(now):
            access = [f"SUSPENDED: can log in again {back:%A %d %B at %H:%M}"]
        elif back > now:
            access = [f"CLOSED: outside computer hours until {back:%A %d %B at %H:%M}"]
        else:
            access = [f"computer closes at {closes:%H:%M}"] if closes else []
        return True, "\n".join(access + [
            f"{day:%A %d %B}: {format_time(self.remaining(now))} left",
            f"used {format_time(usage.used_seconds)} of "
            f"{format_time(allowance_seconds(day, self.cfg))}, "
            f"adjusted by {usage.bonus_seconds / 60:+.0f}m",
            f"playing now: {', '.join(self.playing) or 'nothing'}",
        ])
