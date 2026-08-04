"""Arg-parsing tests for the admin CLI (gamegate.admin.main), with the socket
layer stubbed so nothing actually connects."""

import socket
import gamegate.admin as admin
from gamegate import ipc


def _capture(monkeypatch):
    sent = {}

    def fake_send(action, minutes=0, pin="", subject="", sock_path=admin.ADMIN_SOCK):
        sent.update(action=action, minutes=minutes, pin=pin, subject=subject)
        return {"ok": True, "message": "ok"}

    monkeypatch.setattr(admin, "_send", fake_send)
    return sent


def test_skill_reset_defaults_to_both(monkeypatch):
    sent = _capture(monkeypatch)
    rc = admin.main(["skill-reset"])
    assert rc == 0
    assert sent["action"] == "skill-reset" and sent["subject"] == "both"


def test_skill_reset_accepts_subject(monkeypatch):
    sent = _capture(monkeypatch)
    assert admin.main(["skill-reset", "maths"]) == 0
    assert sent["subject"] == "maths"


def test_skill_reset_rejects_bad_subject(monkeypatch):
    _capture(monkeypatch)
    # Bad subject fails before any send; exit code 2 (usage error).
    assert admin.main(["skill-reset", "history"]) == 2


def test_grant_requires_minutes(monkeypatch):
    _capture(monkeypatch)
    assert admin.main(["grant"]) == 2


def test_unknown_action_usage_error(monkeypatch):
    _capture(monkeypatch)
    assert admin.main(["frobnicate"]) == 2


def test_status_passes_through(monkeypatch):
    sent = _capture(monkeypatch)
    assert admin.main(["status"]) == 0
    assert sent["action"] == "status"


def test_grant_forwards_absolute_minutes(monkeypatch):
    sent = _capture(monkeypatch)
    # A signed value is normalised to its magnitude before sending.
    assert admin.main(["grant", "-30"]) == 0
    assert sent["action"] == "grant" and sent["minutes"] == 30


def test_no_args_is_usage_error(monkeypatch):
    _capture(monkeypatch)
    assert admin.main([]) == 2


def test_nonzero_exit_when_daemon_reports_failure(monkeypatch):
    def fake_send(*a, **k):
        return {"ok": False, "message": "cap reached"}

    monkeypatch.setattr(admin, "_send", fake_send)
    assert admin.main(["revoke", "5"]) == 1


def test_permission_denied_maps_to_exit_1(monkeypatch):
    def boom(*a, **k):
        raise PermissionError

    monkeypatch.setattr(admin, "_send", boom)
    assert admin.main(["status"]) == 1


def test_daemon_unreachable_maps_to_exit_1(monkeypatch):
    def boom(*a, **k):
        raise ConnectionRefusedError

    monkeypatch.setattr(admin, "_send", boom)
    assert admin.main(["status"]) == 1


# --- set-pin: PIN read from the terminal, never argv ------------------------

def test_set_pin_prompts_and_forwards(monkeypatch):
    sent = _capture(monkeypatch)
    prompts = iter(["1234", "1234"])
    monkeypatch.setattr(admin.getpass, "getpass", lambda _: next(prompts))
    assert admin.main(["set-pin"]) == 0
    assert sent["action"] == "set-pin" and sent["pin"] == "1234"


def test_set_pin_mismatch_aborts_before_send(monkeypatch):
    def no_send(*a, **k):
        raise AssertionError("must not send on mismatch")

    monkeypatch.setattr(admin, "_send", no_send)
    prompts = iter(["1234", "9999"])
    monkeypatch.setattr(admin.getpass, "getpass", lambda _: next(prompts))
    assert admin.main(["set-pin"]) == 2


def test_set_pin_empty_aborts(monkeypatch):
    monkeypatch.setattr(admin.getpass, "getpass", lambda _: "")
    assert admin.main(["set-pin"]) == 2


# --- _send: the socket round-trip itself, with AF_UNIX stubbed --------------

def test_send_round_trips_over_socket(monkeypatch):
    class FakeSock:
        def __init__(self, *a):
            self.sent = None
            self.closed = False

        def connect(self, path):
            self.path = path

        def sendall(self, data):
            self.sent = data

        def recv(self, n):
            return ipc.encode(ipc.resp_result(True, "pong"))

        def close(self):
            self.closed = True

    holder = {}

    def make(*a):
        holder["sock"] = FakeSock(*a)
        return holder["sock"]

    # win32 has no AF_UNIX; stub the constants the call references.
    monkeypatch.setattr(admin.socket, "AF_UNIX", 1, raising=False)
    monkeypatch.setattr(admin.socket, "SOCK_STREAM", 1, raising=False)
    monkeypatch.setattr(admin.socket, "socket", make)
    resp = admin._send("pause", sock_path="/tmp/x.sock")
    assert resp["ok"] and resp["message"] == "pong"
    assert holder["sock"].closed            # socket always closed
    assert holder["sock"].path == "/tmp/x.sock"
