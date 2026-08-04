import datetime
import logging
import os
import select
import socket
import time
from dataclasses import replace
from gamegate.age import compute_age, age_band, effective_tier
from gamegate.schedule import current_window, scaled_minutes
from gamegate.budget import open_window, tick, extend, adjust, is_expired
from gamegate.config import load_config, verify_pin, set_pin_in_file
from gamegate.state import save_state, load_state
from gamegate import ipc, firewall, procs as proc_ctl
from gamegate import skill as skillmod

# systemd routes the daemon's stderr to journald, so a stderr StreamHandler is
# the journal. The daemon is root and enforces the network gate and app freeze;
# without logs, an operator can only guess why the gate or lock behaved as it
# did (which is exactly what happened debugging "lock stuck behind game").
log = logging.getLogger("gamegate")

# Only a hard lock freezes the child's apps; play/off/paused leave the machine
# usable and homework relies on the network gate. Module-level so it's shared
# with the freeze wiring and testable.
FREEZE_MODES = ("locked",)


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
    # Fresh window (new day or different window) — grant full budget, plus any
    # leftover carried from the PREVIOUS window, capped at 2x this window's base.
    # An expired prior window carries 0 (remaining is 0), so this cannot be used
    # to refarm time by logging out and back into the same window.
    minutes = scaled_minutes(base, band)
    base_seconds = minutes * 60
    carryover = ledger.remaining_seconds if ledger else 0
    total = min(base_seconds + carryover, 2 * base_seconds)
    fresh = open_window(window_key, 0, wall=time.time(), mono=time.monotonic())
    fresh = replace(fresh, remaining_seconds=total)
    return fresh, "play", "window opened"


def handle_extend(cfg, ledger, band):
    cap = cfg.extend_cap_minutes * 60 * (2 if band == "teen" else 1)
    return extend(ledger, cfg.extend_minutes * 60, cap)


def _as_int(value, default=0):
    """Coerce untrusted socket input to int, never raising. A malformed field
    (non-numeric string, list, None) from a client must not crash the daemon —
    the kid's UI shares the control socket's group, so payloads aren't trusted.
    """
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_dict(value):
    """Coerce an untrusted socket field to a dict, never raising."""
    return value if isinstance(value, dict) else {}


def fold_quiz_performance(skill, attempts, correct):
    """Return updated per-subject skill after folding one quiz's tallies.

    `attempts`/`correct` are untrusted client dicts keyed by subject. Every
    answered question is signal regardless of whether the quiz opened or
    extended a session; skillmod.record() only steps a tier once enough
    attempts accumulate, so the ramp stays slow.
    """
    attempts, correct = _as_dict(attempts), _as_dict(correct)
    return {
        subject: skillmod.record(
            state, _as_int(attempts.get(subject, 0)),
            _as_int(correct.get(subject, 0)))
        for subject, state in skill.items()
    }


def next_applied_mode(target, current_applied, apply_succeeded):
    """Return the network-gate mode to record after an apply() attempt.

    Advances to `target` only when the apply succeeded; on failure it keeps
    `current_applied` so the daemon's per-tick enforce() retries instead of
    recording a gate that was never installed. This is the fail-closed
    invariant for the security control: a failed tighten must never look done.
    """
    return target if apply_succeeded else current_applied


def status_reason(mode, ledger):
    """One-line, human explanation of the current mode — chiefly WHY the
    countdown is or isn't running. Shown in the HUD and `gamegate-admin status`.
    """
    rem = ledger.remaining_seconds if ledger else 0
    if mode == "play":
        return "playing — time counting down"
    if mode == "paused":
        return f"paused by admin — clock frozen ({rem // 60}m {rem % 60}s held)"
    if mode == "homework":
        return "homework mode — games blocked, clock frozen"
    if mode == "off":
        return "gating disabled for this age"
    if mode == "locked":
        if ledger and ledger.remaining_seconds <= 0:
            return "time's up — budget used"
        return "locked — pass the quiz to start"
    return mode


def handle_admin(action, minutes, cfg, ledger, mode, now):
    """Pure admin-command handler. Returns (ledger, mode, response_dict).

    Authorization is NOT checked here — it is enforced by the OS: the admin
    socket is root:root 0600, so only root (via sudo) can ever send these. This
    is deliberately separate from the parent-PIN path, which the child can see.

    Actions:
      status  — report current mode + remaining time (no change)
      grant   — add `minutes` of play time now (bypasses the extend cap); if the
                child was locked with time added, resume play
      revoke  — subtract `minutes`; if that empties the budget, lock
      lock    — force the lock screen (child must re-pass the quiz) but KEEP the
                remaining time — a "pause", not a reset
      reset   — discard the budget entirely; the next quiz opens a fresh full
                window for the current period
      pause   — freeze the countdown while letting the child keep playing (a
                "this doesn't count against you" reward). Network stays open.
      resume  — restart the countdown; refresh last_mono so the frozen span is
                NOT retroactively burned on the next tick
    """
    wall, mono = time.time(), time.monotonic()
    if action == "status":
        rem = ledger.remaining_seconds if ledger else 0
        return ledger, mode, ipc.resp_result(
            True, f"mode={mode} remaining={rem}s — {status_reason(mode, ledger)}")
    if action == "pause":
        if ledger is None or is_expired(ledger):
            return ledger, mode, ipc.resp_result(False, "nothing to pause — no active time")
        return ledger, "paused", ipc.resp_result(
            True, f"paused; clock frozen at {ledger.remaining_seconds}s")
    if action == "resume":
        if mode != "paused":
            return ledger, mode, ipc.resp_result(False, "not paused")
        if ledger is None or is_expired(ledger):
            return ledger, "locked", ipc.resp_result(False, "no time left to resume")
        # Refresh last_mono to now: the paused span must not be charged when the
        # next tick() measures elapsed from last_mono.
        ledger = replace(ledger, last_wall=wall, last_mono=mono)
        return ledger, "play", ipc.resp_result(
            True, f"resumed; {ledger.remaining_seconds}s remaining")
    if action == "grant":
        if ledger is None:
            # No active window: seed one so the grant has somewhere to live.
            ledger = open_window("admin", 0, wall=wall, mono=mono)
        ledger = adjust(ledger, minutes * 60, wall=wall, mono=mono)
        mode = "play" if not is_expired(ledger) else mode
        return ledger, mode, ipc.resp_result(True, f"granted {minutes}m; remaining={ledger.remaining_seconds}s")
    if action == "revoke":
        if ledger is None:
            return ledger, mode, ipc.resp_result(True, "no active budget")
        ledger = adjust(ledger, -minutes * 60, wall=wall, mono=mono)
        if is_expired(ledger):
            mode = "locked"
        return ledger, mode, ipc.resp_result(True, f"revoked {minutes}m; remaining={ledger.remaining_seconds}s")
    if action == "lock":
        return ledger, "locked", ipc.resp_result(True, "locked; quiz required")
    if action == "reset":
        return None, "locked", ipc.resp_result(True, "budget reset; fresh window on next quiz")
    return ledger, mode, ipc.resp_result(False, f"unknown admin action: {action}")


def _resolve_uid(username):
    try:
        import pwd
        return pwd.getpwnam(username).pw_uid
    except (KeyError, ImportError):
        return None


def _bind_unix(path, mode, gid=None):
    """Create a fresh AF_UNIX listening socket at `path` with the given perms."""
    if os.path.exists(path):
        os.unlink(path)
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.bind(path)
    os.chown(path, 0, gid if gid is not None else 0)
    os.chmod(path, mode)
    s.listen(4)
    return s


def run(config_path, state_path, socket_path,
        admin_socket_path="/run/gamegate-admin.sock"):  # pragma: no cover - integration
    # Log to stderr; systemd captures it into journald with its own timestamps.
    logging.basicConfig(
        level=logging.INFO,
        format="%(levelname)s %(name)s: %(message)s",
    )
    cfg = load_config(config_path)
    ledger, mode, skill_raw = load_state(state_path)
    log.info("daemon starting: config=%s state=%s kid_user=%s",
             config_path, state_path, cfg.kid_user)
    # Re-gate homework mode on reboot — parent must re-enter PIN
    if mode == "homework":
        mode = "locked"

    # Adaptive difficulty: per-subject skill offsets, owned here (root) so the
    # child's UI can't tamper. UI reports raw (attempts, correct) on quiz_pass.
    skill = {
        "maths": skillmod.from_dict(skill_raw.get("maths")),
        "english": skillmod.from_dict(skill_raw.get("english")),
    }

    def skill_dict():
        return {k: skillmod.to_dict(v) for k, v in skill.items()}

    def eff_tiers():
        a = compute_age(cfg.birth_year, datetime.date.today())
        return (effective_tier(a, skill["maths"].offset),
                effective_tier(a, skill["english"].offset))

    # Browser-agnostic network gate: enforce the current mode at the kernel so
    # the child cannot bypass it with an alternative browser. Re-applied on
    # every mode change below.
    kid_uid = _resolve_uid(cfg.kid_user)
    applied_mode = None
    warned_mode = None

    def enforce(m):
        nonlocal applied_mode, warned_mode
        if m == applied_mode or kid_uid is None:
            return
        # Advance applied_mode ONLY on success. If nft fails transiently while
        # tightening the gate (e.g. entering "locked"), leaving applied_mode
        # stale means the next tick retries rather than recording a gate that
        # was never installed — the child must not keep open egress while the
        # screen says locked. Fail closed, not open.
        ok = firewall.apply(m, kid_uid)
        applied_mode = next_applied_mode(m, applied_mode, ok)
        if ok:
            warned_mode = None
            log.info("network gate applied: mode=%s uid=%s", m, kid_uid)
        elif warned_mode != m:
            # Retry stays every tick (a cheap shutil.which), but warn once per
            # target mode so a dev host without nft doesn't flood the journal.
            warned_mode = m
            log.warning("network gate NOT applied (nft failed or absent): "
                        "mode=%s uid=%s — retrying each tick", m, kid_uid)

    # Foreground-app freeze on lockout. Asking KWin to minimise an actively-
    # played fullscreen game doesn't work (it keeps the surface + input grab and
    # covers the lock). SIGSTOP'ing the game's processes reliably yields the
    # screen; SIGCONT resumes them intact when the child unlocks. Only "locked"
    # freezes — play/off/paused let the child use the machine; homework leaves
    # apps running (the network gate handles restriction there).
    frozen_pids = []

    def freeze_apps(m):
        nonlocal frozen_pids
        if kid_uid is None:
            return
        if m in FREEZE_MODES:
            # Re-scan every call while locked: a game (or a launcher's child
            # process) started AFTER the initial freeze must also be stopped,
            # or it stays visible over the lock. SIGSTOP on an already-stopped
            # pid is a harmless no-op, so re-signalling the existing set is safe.
            targets = proc_ctl.select_targets(
                proc_ctl.list_user_processes(kid_uid), exclude_pids=(os.getpid(),))
            new = [p for p in targets if p not in frozen_pids]
            if new:
                stopped = proc_ctl.suspend(new)
                frozen_pids.extend(stopped)
                log.info("froze %d app pid(s) on lock: %s", len(stopped), stopped)
        elif frozen_pids:
            proc_ctl.resume(frozen_pids)
            log.info("thawed %d app pid(s) on unlock: %s",
                     len(frozen_pids), frozen_pids)
            frozen_pids = []

    # Crash recovery: a prior daemon crash in the narrow window between
    # persisting a thawed mode and actually SIGCONT'ing leaves the child's
    # processes stopped with no in-memory record to resume them — frozen
    # forever across a `systemctl restart`. SIGCONT is a no-op on a running
    # process, so thaw everything selectable once at startup before applying
    # the current mode's freeze.
    if kid_uid is not None:
        recovered = proc_ctl.resume(proc_ctl.select_targets(
            proc_ctl.list_user_processes(kid_uid), exclude_pids=(os.getpid(),)))
        if recovered:
            log.info("startup thaw: SIGCONT'd %d selectable pid(s) in case a "
                     "prior crash left them stopped", len(recovered))

    enforce(mode)
    freeze_apps(mode)

    # Persist throttling: the loop ticks every second, but writing state.json to
    # disk every second is needless I/O on a box that's meant to run games. We
    # flush on any mode change and otherwise at most every PERSIST_INTERVAL
    # seconds. A hard crash loses at most that many seconds of tracked time —
    # harmless, and the monotonic guard in tick() prevents any time refund.
    PERSIST_INTERVAL = 30.0
    last_saved_mode = None
    last_saved_mono = 0.0

    def persist(force=False):
        nonlocal last_saved_mode, last_saved_mono
        now_mono = time.monotonic()
        if force or mode != last_saved_mode or (now_mono - last_saved_mono) >= PERSIST_INTERVAL:
            save_state(state_path, ledger, mode, skill_dict())
            last_saved_mode = mode
            last_saved_mono = now_mono

    persist(force=True)

    # Kid/UI control socket: group-readable so the kid's UI (group "gamegate")
    # can connect. Never world-accessible.
    try:
        import grp
        gg_gid = grp.getgrnam("gamegate").gr_gid
    except (KeyError, OSError):
        gg_gid = None  # group absent (e.g. dev host) — fall back to owner-only
    srv = _bind_unix(socket_path, 0o660, gg_gid)

    # Admin socket: root:root 0600. The OS — not any app-level check — is the
    # authorization boundary. The kid is not root, so cannot open this; admin
    # actions are reachable ONLY via sudo. Deliberately separate from the
    # parent-PIN path, which the child can see on screen.
    admin_srv = _bind_unix(admin_socket_path, 0o600, 0)

    while True:
        # tick
        if mode == "play" and ledger:
            ledger = tick(ledger, wall=time.time(), mono=time.monotonic())
            if is_expired(ledger):
                mode = "locked"
        persist()          # throttled: real write only on change or interval
        enforce(mode)      # no-op unless mode changed
        freeze_apps(mode)  # SIGSTOP games on lockout, SIGCONT on unlock

        ready, _, _ = select.select([srv, admin_srv], [], [], 1.0)
        if not ready:
            continue
        age = compute_age(cfg.birth_year, datetime.date.today())
        band = age_band(age)
        for server in ready:
            conn, _ = server.accept()
            with conn:
                data = conn.recv(4096)
                if not data:
                    continue
                req = ipc.decode(data.splitlines()[0])
                state_changed = False
                if server is admin_srv:
                    # Reached here => sender is root (enforced by socket perms).
                    action = req.get("action", "")
                    if action == "set-pin":
                        # Side-effecting: rewrite the config file AND update the
                        # in-memory cfg so the new PIN works with no restart.
                        new_pin = req.get("pin", "")
                        if not new_pin:
                            resp = ipc.resp_result(False, "empty PIN rejected")
                        else:
                            salt, h = set_pin_in_file(config_path, new_pin)
                            cfg.pin_salt, cfg.pin_hash = salt, h
                            resp = ipc.resp_result(True, "PIN updated")
                        conn.sendall(ipc.encode(resp))
                    elif action == "status":
                        # Enriched status: base line + age and per-subject skill
                        # (offset and effective tier). Needs the loop's `skill`,
                        # so it's handled here, not in the pure handle_admin.
                        age = compute_age(cfg.birth_year, datetime.date.today())
                        mt, et = eff_tiers()
                        _, _, base = handle_admin(
                            "status", 0, cfg, ledger, mode, datetime.datetime.now())
                        lines = [
                            base["message"],
                            f"age={age} band={age_band(age)}",
                            f"maths:   offset={skill['maths'].offset:+d} tier={mt}",
                            f"english: offset={skill['english'].offset:+d} tier={et}",
                        ]
                        conn.sendall(ipc.encode(ipc.resp_result(True, "\n".join(lines))))
                    elif action == "skill-reset":
                        subj = req.get("subject", "both")
                        targets = ("maths", "english") if subj == "both" else (subj,)
                        if any(t not in ("maths", "english") for t in targets):
                            conn.sendall(ipc.encode(ipc.resp_result(
                                False, f"unknown subject: {subj}")))
                        else:
                            for t in targets:
                                skill[t] = skillmod.SkillState()
                            conn.sendall(ipc.encode(ipc.resp_result(
                                True, f"skill reset to age baseline for: {', '.join(targets)}")))
                    else:
                        now = datetime.datetime.now()
                        ledger, mode, resp = handle_admin(
                            action, _as_int(req.get("minutes", 0)),
                            cfg, ledger, mode, now,
                        )
                        conn.sendall(ipc.encode(resp))
                    state_changed = action != "status"
                elif req["type"] == "status":
                    # Read-only: the every-second HUD poll must not trigger a write.
                    mt, et = eff_tiers()
                    conn.sendall(ipc.encode(ipc.resp_status(
                        mode, ledger.remaining_seconds if ledger else 0,
                        can_extend=bool(ledger) and
                        (ledger.extend_seconds_used < cfg.extend_cap_minutes * 60 *
                         (2 if band == "teen" else 1)),
                        band=band, reason=status_reason(mode, ledger),
                        maths_tier=mt, english_tier=et)))
                elif req["type"] == "quiz_pass":
                    state_changed = True
                    skill = fold_quiz_performance(
                        skill, req.get("attempts"), req.get("correct"))
                    if req.get("kind") == "extend":
                        # Extend adds to an EXISTING budget. With no ledger
                        # (e.g. after an admin reset, or a fresh boot) there is
                        # nothing to extend — say so plainly instead of silently
                        # falling through to an open attempt, which then fails
                        # the allowed-hours check and confusingly reports
                        # "not allowed to play now".
                        if ledger is None:
                            conn.sendall(ipc.encode(ipc.resp_result(
                                False, "no active session to extend — start a new one")))
                        else:
                            ledger, ok = handle_extend(cfg, ledger, band)
                            mode = "play" if ok else mode
                            conn.sendall(ipc.encode(ipc.resp_result(
                                ok, "extended" if ok else "cap reached")))
                    else:
                        now = datetime.datetime.now()
                        ledger, mode, msg = decide_open(now, cfg, ledger)
                        conn.sendall(ipc.encode(ipc.resp_result(mode == "play", msg)))
                elif req["type"] == "pin":
                    state_changed = True
                    ok = verify_pin(req.get("pin", ""), cfg.pin_salt, cfg.pin_hash)
                    if ok:
                        mode = "homework"
                    conn.sendall(ipc.encode(ipc.resp_result(ok, "homework" if ok else "bad pin")))
                # Force a write only when a command mutated state; status polls skip it.
                persist(force=state_changed)
                enforce(mode)
                freeze_apps(mode)  # unlock (PIN/quiz) thaws; lock/expiry freezes
