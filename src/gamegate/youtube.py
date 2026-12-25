"""Notice YouTube playing in a browser, and block it once time is up.

A web page is not a process, so this asks the child's desktop two questions:
is a browser playing media (MPRIS), and does a window title say YouTube (KWin)?
"""
import json
import logging
import os
import re
import subprocess

log = logging.getLogger("gamegate")

BROWSERS = ("chromium", "chrome", "firefox", "brave", "vivaldi", "opera", "edge",
            "librewolf", "cachy")
MPRIS = "org.mpris.MediaPlayer2."
# "Some video - YouTube - Chromium", not "youtube - Google Search - Chromium".
_TITLE = re.compile(r"(?:^|^\(\d+\) | - )YouTube(?: [-\u2014] |$)")

SITES = ("youtube.com", "youtu.be", "youtube-nocookie.com")
_CHROMIUM_POLICY = json.dumps({"URLBlocklist": list(SITES)}, indent=2) + "\n"
_FIREFOX_POLICY = json.dumps({"policies": {"WebsiteFilter": {
    "Block": [f"*://*.{site}/*" for site in SITES]}}}, indent=2) + "\n"
POLICIES = {
    "/etc/chromium/policies/managed/gamegate-youtube.json": _CHROMIUM_POLICY,
    "/etc/opt/chrome/policies/managed/gamegate-youtube.json": _CHROMIUM_POLICY,
    "/etc/firefox/policies/policies.json": _FIREFOX_POLICY,
}


def is_youtube_title(title):
    return bool(_TITLE.search(title))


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


def playing_browser_pids(query):
    """Pids of browsers playing media while a YouTube window is open."""
    try:
        players = [(n["name"], n["pid"]) for n in query("list")
                   if n["name"].startswith(MPRIS) and n.get("pid")
                   and is_browser(n["name"][len(MPRIS):])]
        playing = {pid for name, pid in players if query(
            "get-property", name, "/org/mpris/MediaPlayer2",
            "org.mpris.MediaPlayer2.Player", "PlaybackStatus")["data"] == "Playing"}
        if not playing:
            return frozenset()
        # KWin's window search, the one behind Plasma's own search box.
        windows = query("call", "org.kde.KWin", "/WindowsRunner",
                        "org.kde.krunner1", "Match", "s", "YouTube")["data"][0]
        if any(is_youtube_title(w[1]) for w in windows):
            return frozenset(playing)
    except (OSError, ValueError, KeyError, IndexError, TypeError,
            subprocess.SubprocessError) as e:
        # Normal while the child is logging in or out, or a browser is closing.
        log.debug("YouTube check failed: %s", e)
    return frozenset()


def set_blocked(blocked, policies=POLICIES):
    """Add or remove the browser policies. Another owner's file is left alone."""
    for path, content in policies.items():
        try:
            current = None
            if os.path.exists(path):
                with open(path, encoding="utf-8") as f:
                    current = f.read()
            if blocked and current is None:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w", encoding="utf-8") as f:
                    f.write(content)
                os.chmod(path, 0o644)
            elif not blocked and current == content:
                os.unlink(path)
        except OSError as e:
            log.warning("could not update %s: %s", path, e)
