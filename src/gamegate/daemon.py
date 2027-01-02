"""Root service: counts game time, closes games once it is used, and enforces
suspensions and computer hours."""
import datetime
import grp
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
from gamegate.pin import load_pin
from gamegate.sites import browser_running, playing_sites, session_bus, set_blocked
from gamegate.state import load_state, save_state, write_status

CONFIG = "/etc/gamegate/config.toml"
STATE = "/var/lib/gamegate/state.json"
STATUS = "/run/gamegate/status.json"
ADMIN_SOCKET = "/run/gamegate-admin.sock"
PAGE_SOCKET = "/run/gamegate/page.sock"
PAGE_GROUP = "gamegate-page"  # only the status page service is in it
STEP_SECONDS = 2
SAVE_SECONDS = 30
SITES_SECONDS = 6  # each check starts a few short-lived programs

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


def open_socket(path, mode):
    if os.path.exists(path):
        os.unlink(path)
    old = os.umask(0o777 & ~mode)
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


def answer_page(server, gate):
    """Handle a change from the status page. The PIN is checked here, as root."""
    conn, _ = server.accept()
    with conn:
        conn.settimeout(0.5)
        now = datetime.datetime.now()
        try:
            req = ipc.decode(conn.recv(1024))
            action, minutes = req["action"], req["minutes"]
            reply = gate.page_request(action, minutes, str(req["pin"]), load_pin(), now)
            log.info("status page: %s %sm: %s", action, minutes, reply["result"])
            # Before replying: a wrong try must count even if the power is cut,
            # and the page must show a change as soon as it reloads.
            save_state(STATE, gate.snapshot())
            publish(gate, now)
            conn.sendall(ipc.encode(reply))
        except (OSError, ValueError, KeyError, TypeError) as e:
            log.warning("bad status page request: %s", type(e).__name__)


def publish(gate, now):
    write_status(STATUS, {**gate.status(now), "updated": time.time(),
                          "pin_set": load_pin() is not None})


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    cfg = load_config(CONFIG)
    uid = pwd.getpwnam(cfg.kid_user).pw_uid
    gate = Gate(cfg, **load_state(STATE))
    # Only root can open this one; that is the whole permission check.
    server = open_socket(ADMIN_SOCKET, 0o600)
    page_server = open_socket(PAGE_SOCKET, 0o660)
    os.chown(PAGE_SOCKET, 0, grp.getgrnam(PAGE_GROUP).gr_gid)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    log.info("limiting %s: %dm weekdays, %dm weekends",
             cfg.kid_user, cfg.weekday_minutes, cfg.weekend_minutes)

    query = session_bus(cfg.kid_user, uid)
    sites, blocked, login_blocked = {}, None, None
    next_step = next_sites = saved_at = time.monotonic()
    saved, playing = dict(gate.days), ()
    try:
        while True:
            wait = max(0, next_step - time.monotonic())
            ready = select.select([server, page_server], [], [], wait)[0]
            if ready:
                if server in ready:
                    answer(server, gate)
                if page_server in ready:
                    answer_page(page_server, gate)
                save_state(STATE, gate.snapshot())
            mono = time.monotonic()
            if mono < next_step:
                continue
            next_step = mono + STEP_SECONDS
            now, procs = datetime.datetime.now(), list_processes(uid)
            if cfg.sites and mono >= next_sites:
                next_sites = mono + SITES_SECONDS
                sites = playing_sites(query, cfg.sites) if browser_running(procs) else {}
            no_login = gate.is_blocked(now)
            # On failure this stays different, so the next step tries again.
            if no_login != login_blocked and set_login_blocked(cfg.kid_user, no_login):
                login_blocked = no_login
            for action in gate.step(now, mono, procs, sites):
                if isinstance(action, Stop):
                    stop(action)
                elif isinstance(action, Notify):
                    notify(cfg.kid_user, uid, action)
                elif isinstance(action, EndSession):
                    end_session(cfg.kid_user, action.force)
            publish(gate, now)
            block = gate.remaining(now) <= 0
            if block != blocked:
                set_blocked(block, cfg.sites)
                blocked = block
            if gate.playing != playing:
                playing = gate.playing
                log.info("playing: %s", ", ".join(playing) or "nothing")
            if gate.days != saved and mono - saved_at >= SAVE_SECONDS:
                save_state(STATE, gate.snapshot())
                saved, saved_at = dict(gate.days), mono
    finally:
        set_blocked(False, cfg.sites)
        save_state(STATE, gate.snapshot())


if __name__ == "__main__":
    main()
