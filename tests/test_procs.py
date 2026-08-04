import signal
import pytest
import gamegate.procs as procs
from gamegate.procs import (
    select_targets, suspend, resume, list_user_processes, SAFELIST_COMMS,
)


def test_freezes_ordinary_game_process():
    procs = [(2000, "steam", "/usr/bin/steam"),
             (2001, "Minecraft", "java -jar minecraft.jar")]
    assert set(select_targets(procs)) == {2000, 2001}


def test_never_freezes_safelisted_session_processes():
    procs = [(10, "kwin_wayland", "kwin_wayland"),
             (11, "plasmashell", "plasmashell"),
             (12, "dbus-daemon", "dbus-daemon --session"),
             (13, "pipewire", "pipewire"),
             (14, "Xwayland", "Xwayland :0"),
             (15, "systemd", "/usr/lib/systemd/systemd --user")]
    assert select_targets(procs) == []


def test_never_freezes_gamegate_own_ui():
    procs = [(3000, "python3", "/usr/bin/python3 -m gamegate.ui.app"),
             (3001, "firefox", "/usr/lib/firefox/firefox")]
    # The GameGate UI must stay alive so the child can unlock; firefox is fair game.
    assert select_targets(procs) == [3001]


def test_excludes_explicit_pids_and_init():
    procs = [(1, "init", "/sbin/init"),
             (999, "daemon", "gamegate daemon"),
             (4000, "game", "somegame")]
    # pid 1 always excluded; 999 excluded explicitly (and by cmdline marker).
    assert select_targets(procs, exclude_pids=(999,)) == [4000]


def test_case_insensitive_self_marker():
    procs = [(5000, "python3", "/usr/bin/python3 -m GameGate.ui.app")]
    assert select_targets(procs) == []


def test_safelist_covers_truncated_comm_names():
    # /proc/<pid>/comm truncates to 15 chars; the safelist must match those.
    assert "xdg-desktop-por" in SAFELIST_COMMS
    plist = [(6000, "xdg-desktop-por", "/usr/lib/xdg-desktop-portal")]
    assert select_targets(plist) == []


def test_empty_process_list_selects_nothing():
    assert select_targets([]) == []


HAS_JOB_SIGNALS = hasattr(signal, "SIGSTOP") and hasattr(signal, "SIGCONT")


@pytest.mark.skipif(not HAS_JOB_SIGNALS,
                    reason="SIGSTOP/SIGCONT are Unix-only")
def test_suspend_resume_send_correct_signals(monkeypatch):
    """suspend/resume must send SIGSTOP/SIGCONT and skip pids that have died,
    returning only the pids actually signalled (asymmetry guard)."""
    calls = []

    def fake_kill(pid, sig):
        if pid == 42:                      # simulate a process that exited
            raise ProcessLookupError
        calls.append((pid, sig))

    monkeypatch.setattr(procs.os, "kill", fake_kill)

    sent = suspend([10, 42, 11])
    assert sent == [10, 11]                # 42 dropped, not reported
    assert calls == [(10, signal.SIGSTOP), (11, signal.SIGSTOP)]

    calls.clear()
    sent = resume([10, 42, 11])
    assert sent == [10, 11]
    assert calls == [(10, signal.SIGCONT), (11, signal.SIGCONT)]


def test_signal_all_is_noop_when_signal_unavailable(monkeypatch):
    # On a platform without job-control signals, suspend/resume must degrade to
    # a no-op — never crash and never call os.kill.
    monkeypatch.setattr(procs, "_SIGSTOP", None)
    monkeypatch.setattr(procs, "_SIGCONT", None)
    monkeypatch.setattr(procs.os, "kill",
                        lambda *a: (_ for _ in ()).throw(AssertionError("killed")))
    assert suspend([1, 2, 3]) == []
    assert resume([1, 2, 3]) == []


def test_signal_swallows_permission_and_os_errors(monkeypatch):
    # Force a live signal even on a non-Unix host so the error-swallowing path
    # is exercised regardless of platform.
    monkeypatch.setattr(procs, "_SIGSTOP", 19)

    def fake_kill(pid, sig):
        raise PermissionError

    monkeypatch.setattr(procs.os, "kill", fake_kill)
    # Must not raise; returns empty since nothing was signalled.
    assert suspend([1, 2, 3]) == []


def test_list_user_processes_non_linux_returns_empty(monkeypatch):
    # No /proc (dev host / non-Linux): must degrade to empty, never raise.
    def boom(_):
        raise OSError

    monkeypatch.setattr(procs.os, "listdir", boom)
    assert list_user_processes(1000) == []


def test_read_swallows_oserror(monkeypatch):
    # A /proc file that vanishes mid-read (process exited) must read as "".
    def boom(*a, **k):
        raise OSError

    monkeypatch.setattr("builtins.open", boom)
    assert procs._read("/proc/999/comm") == ""


def test_list_user_processes_filters_by_uid(monkeypatch):
    # Simulate a /proc with entries for two users plus noise; only the target
    # uid's real pids come back, with comm/cmdline parsed and NULs normalised.
    monkeypatch.setattr(procs.os, "listdir",
                        lambda p: ["1", "2000", "2001", "3999", "self", "cpuinfo"])

    owners = {"/proc/1": 0, "/proc/2000": 1000, "/proc/2001": 1001}

    class FakeStat:
        def __init__(self, uid):
            self.st_uid = uid

    def fake_stat(path):
        if path not in owners:
            raise OSError                       # entry raced away
        return FakeStat(owners[path])

    monkeypatch.setattr(procs.os, "stat", fake_stat)

    contents = {
        "/proc/1/comm": "systemd\n", "/proc/1/cmdline": "/sbin/init\x00",
        "/proc/2000/comm": "steam\n",
        "/proc/2000/cmdline": "steam\x00-tenfoot\x00",
        "/proc/2001/comm": "other\n", "/proc/2001/cmdline": "other\x00",
    }
    monkeypatch.setattr(procs, "_read", lambda path: contents.get(path, ""))

    result = list_user_processes(1000)
    assert result == [(2000, "steam", "steam -tenfoot")]
