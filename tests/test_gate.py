import datetime

import pytest

from gamegate.budget import DayUsage
from gamegate.config import Config
from gamegate.games import Proc
from gamegate.gate import Gate, Notify, Stop, format_time

FRI = datetime.datetime(2026, 8, 7, 17, 0)
SAT = datetime.datetime(2026, 8, 8, 10, 0)
SUN = datetime.datetime(2026, 8, 9, 10, 0)
MON = datetime.datetime(2026, 8, 10, 17, 0)
GAME = Proc(100, 1, 5, argv=("/x/reaper", "SteamLaunch", "AppId=3527290", "--", "game"))
CHILD = Proc(101, 100, 6, exe="/usr/bin/wineserver")
BROWSER = Proc(200, 1, 7, exe="/usr/lib/chromium/chromium")


def used(now, seconds):
    return {now.date().isoformat(): DayUsage(seconds)}


def play(gate, now, seconds, mono=0.0, procs=(GAME,), step=2):
    """Run the gate for `seconds`, returning every action it asked for."""
    actions = []
    for t in range(0, seconds + 1, step):
        actions += gate.step(now + datetime.timedelta(seconds=t), mono + t, list(procs))
    return actions


@pytest.mark.parametrize("now,hours", [(FRI, 2), (SAT, 3), (SUN, 3), (MON, 2)])
def test_allowance_by_day(now, hours):
    assert Gate(Config()).remaining(now) == hours * 3600


def test_clock_runs_only_while_a_game_runs():
    gate = Gate(Config())
    play(gate, FRI, 600, procs=[BROWSER])
    assert gate.remaining(FRI) == 7200
    play(gate, FRI, 600, mono=600)
    assert gate.remaining(FRI) == 6600


def test_fractions_of_a_second_are_counted():
    gate = Gate(Config())
    for i in range(101):
        gate.step(FRI, i * 0.5, [GAME])
    assert gate.remaining(FRI) == 7150


def test_full_weekday_ends_with_the_game_closed():
    gate = Gate(Config())
    actions = play(gate, FRI, 7200, procs=[GAME, CHILD, BROWSER])
    titles = [a.title for a in actions if isinstance(a, Notify)]
    assert titles == ["Game time", "15 minutes of game time left",
                      "5 minutes of game time left", "1 minute of game time left",
                      "Game time is up"]
    assert {a for a in actions if isinstance(a, Stop)} == {Stop(100, False), Stop(101, False)}


def test_game_that_ignores_the_request_is_forced():
    gate = Gate(Config(), used(FRI, 7200))
    assert Stop(100, False) in gate.step(FRI, 0, [GAME])
    assert gate.step(FRI, 8, [GAME]) == []
    assert gate.step(FRI, 10, [GAME]) == [Stop(100, True)]


def test_leftovers_are_forced_after_their_launcher_exits():
    gate = Gate(Config(), used(FRI, 7200))
    gate.step(FRI, 0, [GAME, CHILD])
    orphan = Proc(101, 1, 6, exe="/usr/bin/wineserver")
    assert gate.step(FRI, 10, [orphan]) == [Stop(101, True)]


def test_reused_pid_is_left_alone():
    gate = Gate(Config(), used(FRI, 7200))
    gate.step(FRI, 0, [GAME])
    assert gate.step(FRI, 20, [Proc(100, 1, 999, exe="/usr/bin/kate")]) == []


def test_relaunch_is_closed_again_without_spamming():
    gate = Gate(Config(), used(FRI, 7200))
    gate.step(FRI, 0, [GAME])
    gate.step(FRI, 2, [])
    again = Proc(300, 1, 50, argv=GAME.argv)
    assert gate.step(FRI, 4, [again]) == [Stop(300, False)]


def test_restart_keeps_usage():
    first = Gate(Config())
    play(first, FRI, 600)
    assert Gate(Config(), first.days).remaining(FRI) == 6600


def test_late_night_does_not_refill_until_day_start():
    gate = Gate(Config(), used(FRI, 7200))
    assert gate.remaining(datetime.datetime(2026, 8, 8, 0, 30)) == 0
    assert gate.remaining(datetime.datetime(2026, 8, 8, 4, 0)) == 3 * 3600


def test_wrong_clock_does_not_wipe_usage():
    gate = Gate(Config(), used(FRI, 7200))
    play(gate, datetime.datetime(2026, 1, 1, 12, 0), 10)
    assert gate.remaining(FRI) == 0


def test_stalled_step_is_capped_and_clock_never_refunds():
    gate = Gate(Config())
    gate.step(FRI, 1000, [GAME])
    gate.step(FRI, 5000, [GAME])
    assert gate.remaining(FRI) == 7170
    gate.step(FRI, 10, [GAME])
    assert gate.remaining(FRI) == 7170


def test_grant_is_for_today_only():
    gate = Gate(Config(), used(FRI, 7200))
    assert gate.admin("grant", 30, FRI)[0]
    assert gate.remaining(FRI) == 1800
    assert gate.remaining(MON) == 7200


def test_revoke_stops_at_zero_so_a_later_grant_counts_in_full():
    gate = Gate(Config())
    gate.admin("revoke", 500, FRI)
    assert gate.remaining(FRI) == 0
    gate.admin("grant", 10, FRI)
    assert gate.remaining(FRI) == 600


def test_reset_status_and_unknown():
    gate = Gate(Config(), used(FRI, 7200))
    gate.admin("reset", 0, FRI)
    gate.step(FRI, 0, [GAME])
    ok, text = gate.admin("status", 0, FRI)
    assert ok and "2h 00m left" in text and "AppId=3527290" in text
    assert gate.admin("quiz", 0, FRI)[0] is False


@pytest.mark.parametrize("seconds,text", [
    (0, "0m"), (59, "under 1m"), (60, "1m"), (3599, "59m"), (7200, "2h 00m")])
def test_format_time(seconds, text):
    assert format_time(seconds) == text
