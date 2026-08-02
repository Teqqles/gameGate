import datetime
import json
import os
import socket
import time
from gamegate.age import compute_age, age_band
from gamegate.schedule import current_window, scaled_minutes
from gamegate.budget import open_window, tick, extend, is_expired
from gamegate.config import load_config, verify_pin
from gamegate.state import save_state, load_state
from gamegate import ipc


def decide_open(now, cfg, ledger):
    age = compute_age(cfg.birth_year, now.date())
    band = age_band(age)
    if band == "off":
        return None, "off", "gating disabled"
    win = current_window(now, cfg.windows, cfg.weekend_pool_minutes)
    if win is None:
        return ledger, "locked", "outside allowed hours"
    name, base = win
    window_key = f"{now.date().isoformat()}:{name}"
    if ledger and ledger.window_key == window_key:
        # Same window as already opened — either resume or stay locked if expired
        if not is_expired(ledger):
            return ledger, "play", "resumed"
        else:
            # Window already consumed today; do not grant fresh budget
            return ledger, "locked", "budget used for this window"
    # Fresh window (new day or different window) — grant full budget
    minutes = scaled_minutes(base, band)
    fresh = open_window(window_key, minutes, wall=time.time(), mono=time.monotonic())
    return fresh, "play", "window opened"


def handle_extend(cfg, ledger, band):
    cap = cfg.extend_cap_minutes * 60 * (2 if band == "teen" else 1)
    return extend(ledger, cfg.extend_minutes * 60, cap)


def run(config_path, state_path, socket_path):  # pragma: no cover - integration
    cfg = load_config(config_path)
    ledger, mode = load_state(state_path)
    # Re-gate homework mode on reboot — parent must re-enter PIN
    if mode == "homework":
        mode = "locked"
    if os.path.exists(socket_path):
        os.unlink(socket_path)
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(socket_path)
    # Grant the shared "gamegate" group access so the kid's UI can connect
    # without giving world access to the control socket.
    try:
        import grp
        gid = grp.getgrnam("gamegate").gr_gid
        os.chown(socket_path, 0, gid)
    except (KeyError, OSError):
        pass  # group absent (e.g. dev host) — fall back to owner-only
    os.chmod(socket_path, 0o660)
    srv.listen(4)
    srv.settimeout(1.0)
    while True:
        # tick
        if mode == "play" and ledger:
            ledger = tick(ledger, wall=time.time(), mono=time.monotonic())
            if is_expired(ledger):
                mode = "locked"
        save_state(state_path, ledger, mode)
        try:
            conn, _ = srv.accept()
        except socket.timeout:
            continue
        with conn:
            data = conn.recv(4096)
            if not data:
                continue
            req = ipc.decode(data.splitlines()[0])
            age = compute_age(cfg.birth_year, datetime.date.today())
            band = age_band(age)
            if req["type"] == "status":
                conn.sendall(ipc.encode(ipc.resp_status(
                    mode, ledger.remaining_seconds if ledger else 0,
                    can_extend=bool(ledger) and
                    (ledger.extend_seconds_used < cfg.extend_cap_minutes * 60 *
                     (2 if band == "teen" else 1)),
                    band=band)))
            elif req["type"] == "quiz_pass":
                if req.get("kind") == "extend" and ledger:
                    ledger, ok = handle_extend(cfg, ledger, band)
                    mode = "play" if ok else mode
                    conn.sendall(ipc.encode(ipc.resp_result(ok, "extended" if ok else "cap reached")))
                else:
                    now = datetime.datetime.now()
                    ledger, mode, msg = decide_open(now, cfg, ledger)
                    conn.sendall(ipc.encode(ipc.resp_result(mode == "play", msg)))
            elif req["type"] == "pin":
                ok = verify_pin(req.get("pin", ""), cfg.pin_salt, cfg.pin_hash)
                if ok:
                    mode = "homework"
                conn.sendall(ipc.encode(ipc.resp_result(ok, "homework" if ok else "bad pin")))
            save_state(state_path, ledger, mode)
