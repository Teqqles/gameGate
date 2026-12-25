"""Root service: counts game time, closes games once it is used, and enforces
suspensions."""
import datetime
import logging
import os
import pwd
import select
import signal
import socket
import subprocess
import sys
import time

from gamegate import ipc
from gamegate.account import end_session, set_login_blocked
from gamegate.config import load_config
from gamegate.games import list_processes
from gamegate.gate import EndSession, Gate, Notify, Stop
from gamegate.state import load_state, save_state, write_status
from gamegate.youtube import browser_running, playing_browser_pids, session_bus, set_blocked

CONFIG = "/etc/gamegate/config.toml"
STATE = "/var/lib/gamegate/state.json"
STATUS = "/run/gamegate/status.json"
ADMIN_SOCKET = "/run/gamegate-admin.sock"
STEP_SECONDS = 2
SAVE_SECONDS = 30
YOUTUBE_SECONDS = 6  # each check starts a few short-lived programs

log = logging.getLogger("gamegate")


def notify(user, uid, action):
    bus = f"/run/user/{uid}/bus"
    if not os.path.exists(bus):
        return
    try:
        subprocess.run(
            ["runuser", "-u", user, "--", "env",
             f"DBUS_SESSION_BUS_ADDRESS=unix:path={bus}",
             "notify-send", "-a", "GameGate",
             "-u", "critical" if action.urgent else "normal",
             action.title, action.body],
            timeout=3, check=True, capture_output=True)
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("notification failed: %s", e)


def stop(action):
    try:
        os.kill(action.pid, signal.SIGKILL if action.force else signal.SIGTERM)
        log.info("%s pid %d", "killed" if action.force else "asked to close", action.pid)
    except ProcessLookupError:
        pass


def open_admin_socket(path):
    """Only root can open this socket; that is the whole permission check."""
    if os.path.exists(path):
        os.unlink(path)
    old = os.umask(0o177)
    try:
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(path)
    finally:
        os.umask(old)
    server.listen(4)
    return server


def answer(server, gate):
    conn, _ = server.accept()
    with conn:
        conn.settimeout(2)
        try:
            req = ipc.decode(conn.recv(4096))
            ok, message = gate.admin(
                req["action"], int(req.get("minutes", 0)), datetime.datetime.now())
            conn.sendall(ipc.encode({"ok": ok, "message": message}))
        except (OSError, ValueError, KeyError, TypeError) as e:
            log.warning("bad admin request: %s", e)


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    cfg = load_config(CONFIG)
    uid = pwd.getpwnam(cfg.kid_user).pw_uid
    gate = Gate(cfg, *load_state(STATE))
    server = open_admin_socket(ADMIN_SOCKET)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    log.info("limiting %s: %dm weekdays, %dm weekends",
             cfg.kid_user, cfg.weekday_minutes, cfg.weekend_minutes)

    query = session_bus(cfg.kid_user, uid)
    youtube, blocked, login_blocked = frozenset(), None, None
    next_step = next_youtube = saved_at = time.monotonic()
    saved, playing = dict(gate.days), ()
    try:
        while True:
            wait = max(0, next_step - time.monotonic())
            if select.select([server], [], [], wait)[0]:
                answer(server, gate)
                save_state(STATE, gate.days, gate.banned_until)
            mono = time.monotonic()
            if mono < next_step:
                continue
            next_step = mono + STEP_SECONDS
            now, procs = datetime.datetime.now(), list_processes(uid)
            if cfg.count_youtube and mono >= next_youtube:
                next_youtube = mono + YOUTUBE_SECONDS
                youtube = playing_browser_pids(query) if browser_running(procs) else frozenset()
            banned = gate.ban_left(now) > 0
            # On failure this stays different, so the next step tries again.
            if banned != login_blocked and set_login_blocked(cfg.kid_user, banned):
                login_blocked = banned
            for action in gate.step(now, mono, procs, youtube):
                if isinstance(action, Stop):
                    stop(action)
                elif isinstance(action, Notify):
                    notify(cfg.kid_user, uid, action)
                elif isinstance(action, EndSession):
                    end_session(cfg.kid_user, action.force)
            write_status(STATUS, {**gate.status(now), "updated": time.time()})
            block = cfg.count_youtube and gate.remaining(now) <= 0
            if block != blocked:
                set_blocked(block)
                blocked = block
            if gate.playing != playing:
                playing = gate.playing
                log.info("playing: %s", ", ".join(playing) or "nothing")
            if gate.days != saved and mono - saved_at >= SAVE_SECONDS:
                save_state(STATE, gate.days, gate.banned_until)
                saved, saved_at = dict(gate.days), mono
    finally:
        set_blocked(False)
        save_state(STATE, gate.days, gate.banned_until)


if __name__ == "__main__":
    main()
