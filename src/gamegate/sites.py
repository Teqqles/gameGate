"""Notice YouTube, TikTok and Instagram playing in a browser, and block them once
time is up.

A web page is not a process, so this asks the child's desktop two questions:
is a browser playing media (MPRIS), and which site is a window showing (KWin)?
"""
import json
import logging
import os
import re
import subprocess
from dataclasses import dataclass

log = logging.getLogger("gamegate")

BROWSERS = ("chromium", "chrome", "firefox", "brave", "vivaldi", "opera", "edge",
            "librewolf", "cachy")
MPRIS = "org.mpris.MediaPlayer2."


@dataclass(frozen=True)
class Site:
    domains: tuple
    title: re.Pattern


# Titles must look like the site's own pages, so a search for "youtube" or a news
# story about TikTok does not count. Each may start with a count, as in "(3) ".
SITES = {
    # Funny cats - YouTube
    "YouTube": Site(("youtube.com", "youtu.be", "youtube-nocookie.com"), re.compile(
        r"(?:^|^\(\d+\) | - )YouTube(?: [-\u2014] |$)")),
    # Funny cats #cats | TikTok; TikTok - Make Your Day; ... videos on TikTok
    "TikTok": Site(("tiktok.com",), re.compile(
        r"(?:^|^\(\d+\) | \| | videos on )TikTok(?: [-\u2014] |$)")),
    # Instagram; Cat (@cat) \u2022 Instagram photos and videos; Cat on Instagram: "Hello"
    "Instagram": Site(("instagram.com",), re.compile(
        r"(?:^|^\(\d+\) | [\u2022|] )Instagram(?: photos and videos| \u2022 .+?)?(?: [-\u2014] |$)"
        r"| on Instagram: [\"\u201c]")),
}


def site_of(title, sites):
    """Name of the watched site a window title belongs to, or None."""
    return next((s for s in sites if s in SITES and SITES[s].title.search(title)), None)


def is_browser(name):
    return any(b in name.lower() for b in BROWSERS)


def browser_running(procs):
    """Cheap check that avoids querying the desktop when no browser is open."""
    # The program path can be unreadable, so fall back to the command line.
    return any(is_browser(p.exe or (p.argv[0] if p.argv else "")) for p in procs)


def session_bus(user, uid):
    """Return a function that runs busctl on the child's session bus, as them."""
    def query(*args):
        out = subprocess.run(
            ["runuser", "-u", user, "--", "env",
             f"DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/{uid}/bus",
             "busctl", "--user", "--json=short", "--timeout=2", *args],
            timeout=3, check=True, capture_output=True, text=True).stdout
        return json.loads(out)
    return query


def playing_sites(query, sites):
    """Map the pid of each browser playing media to the watched sites on screen."""
    try:
        players = [(n["name"], n["pid"]) for n in query("list")
                   if n["name"].startswith(MPRIS) and n.get("pid")
                   and is_browser(n["name"][len(MPRIS):])]
        playing = {pid for name, pid in players if query(
            "get-property", name, "/org/mpris/MediaPlayer2",
            "org.mpris.MediaPlayer2.Player", "PlaybackStatus")["data"] == "Playing"}
        if not playing:
            return {}
        # KWin's window search, the one behind Plasma's own search box.
        found = [site for site in sites if any(
            site_of(window[1], [site]) for window in query(
                "call", "org.kde.KWin", "/WindowsRunner",
                "org.kde.krunner1", "Match", "s", site)["data"][0])]
        return dict.fromkeys(playing, " and ".join(found)) if found else {}
    except (OSError, ValueError, KeyError, IndexError, TypeError,
            subprocess.SubprocessError) as e:
        # Normal while the child is logging in or out, or a browser is closing.
        log.debug("site check failed: %s", e)
    return {}


CHROMIUM_POLICIES = (
    "/etc/chromium/policies/managed/gamegate.json",
    "/etc/opt/chrome/policies/managed/gamegate.json",
)
FIREFOX_POLICY = "/etc/firefox/policies/policies.json"
_NOTE = "Added by GameGate while time is up"


def _is_ours(path):
    """The Firefox file is shared, so only touch one that we wrote."""
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f).get("gamegate") == _NOTE
    except (OSError, ValueError, AttributeError):
        return False


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.chmod(path, 0o644)


def set_blocked(blocked, sites, chromium=CHROMIUM_POLICIES, firefox=FIREFOX_POLICY):
    """Add or remove the browser policies that block the watched sites."""
    domains = [d for s in sites if s in SITES for d in SITES[s].domains]
    wanted = {path: {"URLBlocklist": domains} for path in chromium}
    if _is_ours(firefox) or not os.path.exists(firefox):
        wanted[firefox] = {"gamegate": _NOTE, "policies": {"WebsiteFilter": {
            "Block": [f"*://*.{d}/*" for d in domains]}}}
    for path, data in wanted.items():
        try:
            if blocked and domains:
                _write(path, data)
            elif os.path.exists(path):
                os.unlink(path)
        except OSError as e:
            log.warning("could not update %s: %s", path, e)
