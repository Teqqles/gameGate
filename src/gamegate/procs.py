"""Freeze/thaw the child's foreground apps on lockout.

Asking the compositor to minimise a game that holds an exclusive-fullscreen
surface with a pointer grab does not work reliably — KWin ignores it while the
game is actively driving the display. The only thing that reliably yields the
screen is stopping the game's PROCESSES: a SIGSTOP'd process cannot re-assert
fullscreen or grab input, so the lock screen, once raised, stays on top. On
unlock we SIGCONT them and the game resumes exactly where it was — no state lost
(the choice made for a child who shouldn't be punished with lost progress).

This runs in the daemon (root), so it can signal the child's processes
regardless of ownership, and it sees every mode transition centrally.

SAFETY: freezing the wrong process would wedge the desktop or the very UI the
child needs to unlock. So selection is deny-by-default for a fixed SAFELIST of
session-critical programs (compositor, shell, dbus, audio, portals, the systemd
user manager) and ALWAYS excludes GameGate's own processes. Everything else
owned by the child — games, browsers, launchers — is fair game to freeze.
"""

import os
import signal

# SIGSTOP/SIGCONT are Unix-only. Production is Linux, so they're always present
# there; resolving them defensively keeps the module importable and callable on
# a non-Linux dev host (where the freeze is simply a no-op).
_SIGSTOP = getattr(signal, "SIGSTOP", None)
_SIGCONT = getattr(signal, "SIGCONT", None)

# Session/desktop infrastructure that must keep running: freezing any of these
# would black out or wedge the session (and our lock renders THROUGH the
# compositor), or break the unlock path. Matched against /proc/<pid>/comm.
SAFELIST_COMMS = frozenset({
    "systemd",              # the child's `systemd --user` manager
    "kwin_wayland", "kwin_x11", "kwinft",
    "plasmashell",
    "Xwayland", "Xorg",
    "dbus-daemon", "dbus-broker", "dbus-run-sessi",
    "pipewire", "pipewire-pulse", "wireplumber",
    "kglobalacceld", "kglobalaccel5",
    "kded5", "kded6",
    "ksmserver", "kactivitymanage",
    "kwalletd5", "kwalletd6",
    "xdg-desktop-por",      # xdg-desktop-portal (comm truncated to 15 chars)
    "xdg-document-po", "xdg-permission-",
    "gvfsd", "gvfsd-fuse",
    "polkit-kde-auth",
    "gmenudbusmenup",
    "at-spi-bus-laun", "at-spi2-registr",
})

# Any process whose command line contains one of these is GameGate's own and
# must never be frozen (chiefly the lock UI the child unlocks with).
SELF_CMDLINE_MARKERS = ("gamegate",)


def _read(path):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def list_user_processes(uid):
    """Yield (pid, comm, cmdline) for every process owned by `uid`.

    Best-effort: races with process exit are ignored. Linux-only (/proc); on a
    non-Linux dev host this simply yields nothing.
    """
    out = []
    try:
        pids = [d for d in os.listdir("/proc") if d.isdigit()]
    except OSError:
        return out
    for d in pids:
        base = f"/proc/{d}"
        try:
            if os.stat(base).st_uid != uid:
                continue
        except OSError:
            continue
        comm = _read(f"{base}/comm").strip()
        cmdline = _read(f"{base}/cmdline").replace("\x00", " ").strip()
        out.append((int(d), comm, cmdline))
    return out


def select_targets(procs, exclude_pids=(), safelist=SAFELIST_COMMS,
                   self_markers=SELF_CMDLINE_MARKERS):
    """Pure: from `procs` [(pid, comm, cmdline)], return the pids to freeze.

    Excludes: safelisted comms, GameGate's own processes (by cmdline marker),
    explicit exclude_pids (e.g. the daemon/UI), and pid<=1.
    """
    exclude = set(exclude_pids)
    targets = []
    for pid, comm, cmdline in procs:
        if pid <= 1 or pid in exclude:
            continue
        if comm in safelist:
            continue
        low = cmdline.lower()
        if any(m in low for m in self_markers):
            continue
        targets.append(pid)
    return targets


def _signal_all(pids, sig):
    sent = []
    if sig is None:              # platform lacks this signal — nothing to do
        return sent
    for pid in pids:
        try:
            os.kill(pid, sig)
            sent.append(pid)
        except (ProcessLookupError, PermissionError, OSError):
            continue
    return sent


def suspend(pids):
    """SIGSTOP each pid. Returns the pids actually signalled."""
    return _signal_all(pids, _SIGSTOP)


def resume(pids):
    """SIGCONT each pid. Returns the pids actually signalled.

    PID recycling is a non-issue here: a SIGSTOP'd process stays alive (merely
    stopped), so a frozen pid cannot exit and be reused on its own. If an
    external kill (root/OOM) frees it while stopped, the worst case is a SIGCONT
    landing on an unrelated process — a harmless no-op. We never SIGSTOP a stale
    pid: suspend() only ever receives targets from a fresh /proc scan. So no
    (pid, starttime) identity check is warranted.
    """
    return _signal_all(pids, _SIGCONT)
