import datetime
import subprocess

import pytest

from gamegate.account import set_login_blocked
from gamegate.budget import DayUsage
from gamegate.config import Config
from gamegate.games import Proc
from gamegate.gate import EndSession, Gate, Notify, format_time
from gamegate.web import render

FRI = datetime.datetime(2026, 8, 7, 17, 0)
SHELL = Proc(10, 1, 1, exe="/usr/bin/plasmashell")
GAME = Proc(100, 1, 5, argv=("/x/reaper", "SteamLaunch", "AppId=1"))


def after(**kw):
    return FRI + datetime.timedelta(**kw)


def banned(minutes=180):
    gate = Gate(Config())
    assert gate.admin("ban", minutes, FRI)[0]
    return gate


def test_ban_length_and_end():
    gate = banned()
    assert gate.ban_left(FRI) == 3 * 3600
    assert gate.ban_left(after(hours=2)) == 3600
    assert gate.ban_left(after(hours=3)) == 0
    assert "can log in again Friday 07 August at 20:00" in gate.admin("status", 0, FRI)[1]


def test_warned_then_logged_out_then_forced():
    gate = banned()
    first = gate.step(FRI, 0, [SHELL, GAME])
    assert len(first) == 1 and isinstance(first[0], Notify)
    assert first[0].title == "Suspended for 3h 00m"
    assert gate.step(FRI, 58, [SHELL]) == []
    assert gate.step(FRI, 60, [SHELL]) == [EndSession(force=False)]
    assert gate.step(FRI, 62, [SHELL]) == []
    assert gate.step(FRI, 75, [SHELL]) == [EndSession(force=True)]
    assert gate.step(FRI, 90, []) == []


def test_no_time_is_used_while_suspended():
    gate = banned()
    for t in range(0, 40, 2):
        gate.step(FRI, t, [GAME])
    assert gate.remaining(FRI) == 7200


def test_play_resumes_by_itself():
    gate = banned()
    gate.step(FRI, 0, [SHELL])
    later = after(hours=3)
    assert gate.step(later, 10800, [SHELL]) == []
    assert gate.step(later, 10802, [GAME])[0].title == "Game time"


def test_unban_and_replace():
    gate = banned()
    gate.admin("ban", 60, FRI)
    assert gate.ban_left(FRI) == 3600
    gate.admin("unban", 0, FRI)
    assert gate.ban_left(FRI) == 0
    assert gate.admin("ban", 0, FRI)[0] is False


def test_ban_survives_restart():
    gate = banned()
    assert Gate(Config(), gate.days, gate.banned_until).ban_left(FRI) == 3 * 3600


@pytest.mark.parametrize("seconds,text", [(86399, "23h 59m"), (86400, "1d 0h"), (187200, "2d 4h")])
def test_long_times(seconds, text):
    assert format_time(seconds) == text


def test_page_shows_suspension_instead_of_allowance():
    gate = Gate(Config(kid_user="sam"), {"2026-08-07": DayUsage(60)})
    gate.admin("ban", 2 * 24 * 60, FRI)
    text = render({**gate.status(after(hours=1)), "updated": 0, "pin_set": True}, 0)
    assert "Sam is suspended" in text and "1d 23h" in text
    assert "Sunday 09 August at 17:00" in text
    assert "used of" not in text


@pytest.mark.parametrize("expiry,blocked,expected", [
    ("", True, [("chage", "-E", "1", "sam")]),
    ("1", True, []),
    ("1", False, [("chage", "-E", "-1", "sam"),
                   ("faillock", "--user", "sam", "--reset")]),
    ("", False, []),
    ("30000", False, []),  # an expiry someone else set is not ours to clear
])
def test_login_block(tmp_path, expiry, blocked, expected):
    shadow = tmp_path / "shadow"
    shadow.write_text(f"root:x:1::::::\nsam:x:1:0:99999:7::{expiry}:\n")
    calls = []
    assert set_login_blocked("sam", blocked, str(shadow), lambda *c: calls.append(c))
    assert calls == expected


def test_logins_are_allowed_even_if_failed_attempts_cannot_be_cleared(tmp_path):
    shadow = tmp_path / "shadow"
    shadow.write_text("sam:x:1:0:99999:7::1:\n")

    def no_faillock(*command):
        if command[0] == "faillock":
            raise FileNotFoundError(command[0])
    assert set_login_blocked("sam", False, str(shadow), no_faillock)


def test_failed_login_block_is_reported(tmp_path):
    shadow = tmp_path / "shadow"
    shadow.write_text("sam:x:1:0:99999:7:::\n")

    def fail(*command):
        raise subprocess.CalledProcessError(1, command)
    assert not set_login_blocked("sam", True, str(shadow), fail)
    assert not set_login_blocked("nobody", True, str(shadow), fail)
