import datetime
import http.client
import json
import re
import socket
import threading
from http.server import ThreadingHTTPServer

import pytest

from gamegate.budget import DayUsage
from gamegate.config import Config
from gamegate.gate import Gate
from gamegate.state import write_status
from gamegate.web import (
    Handler, explain, is_from_our_page, read_status, render, render_confirm, request_change,
)

FRI = datetime.datetime(2026, 8, 7, 17, 0)
NOW = 1_000_000.0


def page(used=0, bonus=0, playing=(), age=0, name="sam"):
    gate = Gate(Config(kid_user=name), {"2026-08-07": DayUsage(used, bonus)})
    gate.playing = playing
    return render({**gate.status(FRI), "updated": NOW - age, "pin_set": True}, NOW)


def test_shows_time_and_game():
    text = page(used=2700, playing=("PEAK", "YouTube"))
    assert "Sam’s game time" in text
    assert "1h 15m left" in text
    assert "45m used of 2h 00m today" in text
    assert "Playing now: PEAK, YouTube" in text


def test_idle_and_out_of_time():
    text = page(used=7200)
    assert "0m left" in text and "Not playing right now" in text
    assert "by a parent" not in text


def test_parent_changes_are_shown():
    assert "2h 30m today" in page(bonus=1800)
    assert "30m added by a parent" in page(bonus=1800)
    assert "30m removed by a parent" in page(bonus=-1800)


def test_old_or_missing_status_is_not_shown_as_current():
    for text in (page(age=31), render(None, NOW)):
        assert "No update" in text and " left" not in text


def test_names_are_escaped():
    text = page(playing=("<script>x</script>",), name="<b>kid")
    assert "<script>" not in text and "<b>" not in text


def test_status_file_roundtrip(tmp_path):
    path = str(tmp_path / "status.json")
    assert read_status(path) is None
    write_status(path, {"left": 5})
    assert read_status(path) == {"left": 5}
    (tmp_path / "status.json").write_text("{bad")
    assert read_status(path) is None


def test_status_can_be_saved_as_json():
    assert json.dumps(Gate(Config()).status(FRI))


def status(ban_minutes=0, used=0, failures=0, pin_set=True, wait=0):
    gate = Gate(Config(kid_user="sam"), {"2026-08-07": DayUsage(used)},
                pin_failures=failures, pin_locked_until=FRI.timestamp() + wait)
    if ban_minutes:
        gate.admin("ban", ban_minutes, FRI)
    return {**gate.status(FRI), "updated": NOW, "pin_set": pin_set}


def links(text):
    return set(re.findall(r'href="(/[a-z]+/\d+)"', text))


SUSPEND = {"/suspend/30", "/suspend/60", "/suspend/120"}
TIME = {f"/{a}/{m}" for a in ("add", "remove") for m in (15, 30, 60)}


def test_what_is_offered():
    assert links(render(status(), NOW)) == TIME | SUSPEND
    assert links(render(status(ban_minutes=60), NOW)) == SUSPEND
    assert links(render(None, NOW)) == set()
    no_pin = render(status(pin_set=False), NOW)
    assert links(no_pin) == set() and "set-pin" in no_pin


def test_wrong_tries_are_shown_to_parents():
    assert "Wrong PIN" not in render(status(), NOW)
    assert "Wrong PIN entered 1 time since" in render(status(failures=1), NOW)
    assert "Wrong PIN entered 7 times since" in render(status(failures=7), NOW)


def test_confirmation_says_what_will_happen():
    def confirm(action, minutes, **kw):
        return render_confirm(action, minutes, status(**kw), NOW)
    assert "Sam will have 2h 30m left today." in confirm("add", 30)
    assert "Sam will have 1h 30m left today." in confirm("remove", 30)
    assert "no time left today. Any open game will close" in confirm("remove", 30, used=6000)
    assert "Suspend Sam for 60 minutes?" in confirm("suspend", 60)
    assert "Add 60 minutes to the suspension?" in confirm("suspend", 60, ban_minutes=60)
    text = confirm("add", 30)
    assert 'action="/add/30"' in text and 'type="password"' in text
    assert "http-equiv" not in text
    assert "Try again in 4 minutes" in confirm("add", 30, wait=240)
    assert "<form" not in confirm("add", 30, pin_set=False)
    assert "<form" not in render_confirm("add", 30, None, NOW)


@pytest.mark.parametrize("reply,text", [
    ({"result": "wrong_pin", "wait": 0, "tries": 1}, "Wrong PIN. 1 try left before a wait."),
    ({"result": "wrong_pin", "wait": 60, "tries": 0}, "Wrong PIN. Try again in 1 minute."),
    ({"result": "locked", "wait": 100}, "Too many wrong PINs. Try again in 2 minutes."),
    ({"result": "refused"}, "The change was not made."),
])
def test_refusals_are_explained(reply, text):
    assert explain(reply) == text


@pytest.mark.parametrize("origin,host,ok", [
    ("http://192.168.1.2:8765", "192.168.1.2:8765", True),
    ("http://games-pc:8765", "games-pc:8765", True),
    ("http://games-pc.local:8765", "games-pc.local:8765", True),
    ("http://evil.example", "192.168.1.2:8765", False),
    ("http://evil.example:8765", "evil.example:8765", False),
    ("null", "192.168.1.2:8765", False),
    (None, "192.168.1.2:8765", False),
    ("http://", "", False),
    (None, None, False),
])
def test_only_our_own_page_may_ask(origin, host, ok):
    assert is_from_our_page(origin, host) is ok


@pytest.fixture
def site():
    calls = []

    class Fake(Handler):
        reply = {"result": "ok"}
        change = staticmethod(lambda *args: calls.append(args) or Fake.reply)
        status = staticmethod(lambda: None)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    host = f"127.0.0.1:{server.server_port}"

    def request(method, path, body=None, origin=f"http://{host}"):
        conn = http.client.HTTPConnection(host, timeout=5)
        conn.request(method, path, body, {"Origin": origin})
        resp = conn.getresponse()
        resp.read()
        conn.close()
        return resp.status, resp.getheader("Location")
    yield request, calls, Fake
    server.shutdown()
    server.server_close()


def test_http_requests(site, capsys):
    request, calls, fake = site
    assert request("GET", "/")[0] == 200
    assert request("GET", "/add/30?pin=1")[0] == 404
    assert request("GET", "/add/30")[0] == 200
    assert request("POST", "/add/30", "pin=2468", origin="http://evil.example")[0] == 403
    assert request("POST", "/add/30", "pin=" + "1" * 600)[0] == 400
    for path in ("/", "/unban", "/suspend", "/add/45", "/remove/-30", "/reset/0"):
        assert request("POST", path, "pin=2468")[0] == 404
    assert calls == []  # looking, or asking for anything else, changes nothing
    assert request("POST", "/remove/15", "pin=2468") == (303, "/")
    assert request("POST", "/suspend/120", "") == (303, "/")
    assert calls == [("remove", 15, "2468"), ("suspend", 120, "")]
    fake.reply = {"result": "wrong_pin", "wait": 0, "tries": 3}
    assert request("POST", "/add/15", "pin=2468")[0] == 403
    fake.reply = None
    assert request("POST", "/add/15", "pin=2468")[0] == 503
    assert "2468" not in capsys.readouterr().out  # the PIN is never logged


@pytest.mark.skipif(not hasattr(socket, "AF_UNIX"), reason="needs Unix sockets")
def test_missing_service_is_reported(tmp_path):
    assert request_change("add", 15, "1", str(tmp_path / "none")) is None
