import datetime
import json
import subprocess

import pytest

from gamegate.budget import DayUsage
from gamegate.config import Config
from gamegate.games import Proc
from gamegate.gate import Gate, Stop
from gamegate.sites import SITES, browser_running, playing_sites, set_blocked, site_of

FRI = datetime.datetime(2026, 8, 7, 17, 0)
BROWSER = Proc(50, 1, 9, exe="/usr/lib/chromium/chromium")


ALL = Config().sites


@pytest.mark.parametrize("title,site", [
    ("Funny cats - YouTube - Chromium", "YouTube"),
    ("(3) Funny cats - YouTube \u2014 Mozilla Firefox", "YouTube"),
    ("YouTube - Chromium", "YouTube"),
    ("TikTok - Make Your Day - Chromium", "TikTok"),
    ("Funny cats #cats #fyp | TikTok - Chromium", "TikTok"),
    ("Cat Lady (@catlady) | TikTok \u2014 Mozilla Firefox", "TikTok"),
    ("Explore - Find your favourite videos on TikTok - Chromium", "TikTok"),
    ("Instagram - Chromium", "Instagram"),
    ("(2) Instagram - Chromium", "Instagram"),
    ("Cat (@cat) \u2022 Instagram photos and videos - Chromium", "Instagram"),
    ("Instagram \u2022 Messages - Chromium", "Instagram"),
    ('Cat on Instagram: "Hello - world" - Chromium', "Instagram"),
    ("youtube - Google Search - Chromium", None),
    ("tiktok - Google Search - Chromium", None),
    ("instagram - Google Search - Chromium", None),
    ("Is YouTube good for homework? - BBC - Chromium", None),
    ("Should schools ban TikTok? - BBC News - Chromium", None),
    ("How Instagram changed photos - Wikipedia - Chromium", None),
    ("BBC Bitesize - Chromium", None),
])
def test_titles(title, site):
    assert site_of(title, ALL) == site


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


def test_playing_sites_are_found():
    assert playing_sites(desktop(), ALL) == {50: "YouTube"}
    assert playing_sites(desktop(title="x | TikTok - Chromium"), ALL) == {50: "TikTok"}
    assert playing_sites(desktop(title="Instagram - Chromium"), ALL) == {50: "Instagram"}
    assert playing_sites(desktop(), ("TikTok",)) == {}


@pytest.mark.parametrize("query", [
    desktop(status="Paused"),
    desktop(title="BBC Bitesize - Chromium"),
    desktop(player="spotify"),
])
def test_other_things_do_not_count(query):
    assert playing_sites(query, ALL) == {}


def test_desktop_not_answering_counts_as_nothing():
    def query(*args):
        raise subprocess.TimeoutExpired("busctl", 3)
    assert playing_sites(query, ALL) == {}


def test_sites_use_time_but_plain_browsing_does_not():
    gate = Gate(Config())
    for t in range(0, 11, 2):
        gate.step(FRI, t, [BROWSER], {50: "TikTok"})
    assert gate.remaining(FRI) == 7190 and gate.playing == ("TikTok",)
    gate.step(FRI, 20, [BROWSER], {})
    assert gate.remaining(FRI) == 7190


def test_browser_closed_at_limit_only_if_playing_a_site():
    gate = Gate(Config(), {"2026-08-07": DayUsage(7200)})
    assert gate.step(FRI, 0, [BROWSER], {}) == []
    assert Stop(50, False) in gate.step(FRI, 2, [BROWSER], {50: "Instagram"})


def test_block_and_unblock(tmp_path):
    chromium, firefox = tmp_path / "c" / "gamegate.json", tmp_path / "f" / "policies.json"
    paths = {"chromium": (str(chromium),), "firefox": str(firefox)}
    set_blocked(True, ALL, **paths)
    blocked = json.loads(chromium.read_text())["URLBlocklist"]
    assert {"youtube.com", "tiktok.com", "instagram.com"} <= set(blocked)
    assert "*://*.tiktok.com/*" in firefox.read_text()
    set_blocked(True, ("TikTok",), **paths)
    assert json.loads(chromium.read_text()) == {"URLBlocklist": ["tiktok.com"]}
    set_blocked(False, ALL, **paths)
    assert not chromium.exists() and not firefox.exists()


def test_other_firefox_policies_are_left_alone(tmp_path):
    firefox = tmp_path / "policies.json"
    firefox.write_text('{"policies": {}}')
    for blocked in (True, False):
        set_blocked(blocked, ALL, chromium=(), firefox=str(firefox))
        assert firefox.read_text() == '{"policies": {}}'


def test_shipped_sites_are_all_known():
    assert set(ALL) == set(SITES)


@pytest.mark.parametrize("proc,expected", [
    (BROWSER, True),
    # Path unreadable, and Chromium joins its arguments into one string
    (Proc(50, 1, 9, argv=("/usr/lib/chromium/chromium --flag page.html",)), True),
    (Proc(50, 1, 9, exe="/usr/bin/kate", argv=("kate",)), False),
    (Proc(50, 1, 9), False),
])
def test_browser_running(proc, expected):
    assert browser_running([proc]) is expected
