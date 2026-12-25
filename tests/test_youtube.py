import datetime
import subprocess

import pytest

from gamegate.budget import DayUsage
from gamegate.config import Config
from gamegate.games import Proc
from gamegate.gate import Gate, Stop
from gamegate.youtube import browser_running, is_youtube_title, playing_browser_pids, set_blocked

FRI = datetime.datetime(2026, 8, 7, 17, 0)
BROWSER = Proc(50, 1, 9, exe="/usr/lib/chromium/chromium")


@pytest.mark.parametrize("title,expected", [
    ("Funny cats - YouTube - Chromium", True),
    ("(3) Funny cats - YouTube \u2014 Mozilla Firefox", True),
    ("YouTube - Chromium", True),
    ("(2) YouTube - Chromium", True),
    ("youtube - Google Search - Chromium", False),
    ("Is YouTube good for homework? - BBC - Chromium", False),
    ("BBC Bitesize - Chromium", False),
])
def test_titles(title, expected):
    assert is_youtube_title(title) is expected


def desktop(status="Playing", title="Cats - YouTube - Chromium",
            player="chromium.instance50"):
    def query(verb, *args):
        if verb == "list":
            return [{"name": ":1.1", "pid": 50},
                    {"name": "org.mpris.MediaPlayer2." + player, "pid": 50}]
        if verb == "get-property":
            return {"type": "s", "data": status}
        return {"type": "a(sssida{sv})", "data": [[["0_x", title, "icon", 100, 0.8, {}]]]}
    return query


def test_playing_youtube_is_found():
    assert playing_browser_pids(desktop()) == {50}


@pytest.mark.parametrize("query", [
    desktop(status="Paused"),
    desktop(title="BBC Bitesize - Chromium"),
    desktop(player="spotify"),
])
def test_other_things_are_not_youtube(query):
    assert playing_browser_pids(query) == frozenset()


def test_desktop_not_answering_counts_as_nothing():
    def query(*args):
        raise subprocess.TimeoutExpired("busctl", 3)
    assert playing_browser_pids(query) == frozenset()


def test_youtube_uses_time_but_plain_browsing_does_not():
    gate = Gate(Config())
    for t in range(0, 11, 2):
        gate.step(FRI, t, [BROWSER], {50})
    assert gate.remaining(FRI) == 7190
    gate.step(FRI, 20, [BROWSER], ())
    assert gate.remaining(FRI) == 7190


def test_browser_closed_at_limit_only_if_playing_youtube():
    gate = Gate(Config(), {"2026-08-07": DayUsage(7200)})
    assert gate.step(FRI, 0, [BROWSER], ()) == []
    assert Stop(50, False) in gate.step(FRI, 2, [BROWSER], {50})


def test_block_and_unblock_leave_other_policies_alone(tmp_path):
    ours, theirs = tmp_path / "a" / "ours.json", tmp_path / "theirs.json"
    theirs.write_text("someone else's")
    policies = {str(ours): "X", str(theirs): "X"}
    set_blocked(True, policies)
    assert ours.read_text() == "X"
    set_blocked(False, policies)
    assert not ours.exists()
    assert theirs.read_text() == "someone else's"


@pytest.mark.parametrize("proc,expected", [
    (BROWSER, True),
    # Path unreadable, and Chromium joins its arguments into one string
    (Proc(50, 1, 9, argv=("/usr/lib/chromium/chromium --flag page.html",)), True),
    (Proc(50, 1, 9, exe="/usr/bin/kate", argv=("kate",)), False),
    (Proc(50, 1, 9), False),
])
def test_browser_running(proc, expected):
    assert browser_running([proc]) is expected
