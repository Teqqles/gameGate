"""Find the child's running games from /proc."""
import os
import re
from dataclasses import dataclass

# Steam wraps every game it starts in: reaper SteamLaunch AppId=<id> -- <game>
STEAM_LAUNCH = "SteamLaunch"
# Tools that live beside games in steamapps/common but are not games.
STEAM_TOOLS = ("proton", "steamlinuxruntime", "steamworks")
# Friendlier names for the status page and `gamegate-admin status`.
LABELS = {"mcpelauncher-client": "Minecraft", "org.vinegarhq.sober": "Roblox"}
_COMMON = re.compile(r"/steamapps/common/([^/]+)/", re.IGNORECASE)
_FLATPAK = re.compile(r"app-flatpak-(.+)-\d+\.scope")


@dataclass(frozen=True)
class Proc:
    pid: int
    ppid: int
    start: int
    exe: str = ""
    argv: tuple = ()
    flatpak: str = ""

    @property
    def key(self):
        # A pid can be reused; a pid plus its start time cannot.
        return self.pid, self.start


def _paths(proc):
    argv0 = proc.argv[0] if proc.argv else ""
    return [p.replace("\\", "/") for p in (proc.exe, argv0) if p]


def _steam_folder(path):
    match = _COMMON.search(path.replace("\\", "/"))
    if match and not match[1].lower().replace(" ", "").startswith(STEAM_TOOLS):
        return match[1]
    return None


def game_name(proc, extra_games):
    """Name of the game this process is, or None. Looks only at the program
    itself, so opening a game's folder or files does not count as playing."""
    if STEAM_LAUNCH in proc.argv[1:3]:
        app = next((a for a in proc.argv if a.startswith("AppId=")), "AppId=?")
        # The game's own path follows, after any Proton paths.
        folders = [f for arg in proc.argv if (f := _steam_folder(arg))]
        return folders[-1] if folders else f"Steam {app}"
    names = {p.rsplit("/", 1)[-1].lower() for p in _paths(proc)}
    names.add(proc.flatpak.lower())
    for game in extra_games:
        if game.lower() in names:
            return LABELS.get(game.lower(), game)
    for path in _paths(proc):
        if folder := _steam_folder(path):
            return folder
    return None


def find_games(procs, extra_games):
    """Map each game process, and everything it started, to the game's name."""
    children = {}
    for p in procs:
        children.setdefault(p.ppid, []).append(p)
    found = {}
    pending = [(p, n) for p in procs if (n := game_name(p, extra_games))]
    while pending:
        proc, name = pending.pop()
        if proc in found:
            continue
        found[proc] = name
        pending += [(c, name) for c in children.get(proc.pid, [])]
    return found


def _read(path):
    try:
        with open(path, "rb") as f:
            return f.read().decode("utf-8", "replace")
    except OSError:
        return ""


def _exe(base):
    try:
        return os.readlink(f"{base}/exe").removesuffix(" (deleted)")
    except OSError:
        return ""


def list_processes(uid, proc_root="/proc"):
    out = []
    for pid in filter(str.isdigit, os.listdir(proc_root)):
        base = f"{proc_root}/{pid}"
        # Not the owner of /proc/<pid>: that is root for some sandboxed programs.
        owner = re.search(r"^Uid:\s+(\d+)", _read(f"{base}/status"), re.MULTILINE)
        if not owner or int(owner[1]) != uid:
            continue
        # The name field may contain spaces and brackets; parse after the last one.
        stat = _read(f"{base}/stat").rpartition(")")[2].split()
        if len(stat) < 20 or stat[0] == "Z":
            continue
        flatpak = _FLATPAK.search(_read(f"{base}/cgroup"))
        out.append(Proc(
            pid=int(pid), ppid=int(stat[1]), start=int(stat[19]), exe=_exe(base),
            argv=tuple(_read(f"{base}/cmdline").rstrip("\0").split("\0")),
            flatpak=flatpak[1] if flatpak else "",
        ))
    return out
