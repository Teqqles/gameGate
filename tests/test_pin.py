import datetime
import hashlib

import pytest

from gamegate.budget import DayUsage
from gamegate.config import Config
from gamegate.gate import PAGE_CHOICES, Gate
from gamegate.pin import import_old_pin, load_pin, save_pin

FRI = datetime.datetime(2026, 8, 7, 17, 0)


def right(pin):
    return pin == "2468"


def ask(gate, action="add", minutes=30, pin="2468", check=right, now=FRI):
    return gate.page_request(action, minutes, pin, check, now)


def test_right_pin_makes_each_change():
    gate = Gate(Config())
    assert ask(gate, "add", 30) == {"result": "ok"}
    assert gate.remaining(FRI) == 150 * 60
    ask(gate, "remove", 60)
    assert gate.remaining(FRI) == 90 * 60
    ask(gate, "suspend", 30)
    ask(gate, "suspend", 120)
    assert gate.ban_left(FRI) == 150 * 60


@pytest.mark.parametrize("action,minutes", [(a, m) for a in PAGE_CHOICES for m in PAGE_CHOICES[a]])
@pytest.mark.parametrize("pin,check,result", [("1111", right, "wrong_pin"), ("", right, "wrong_pin"),
                                              ("2468", None, "no_pin")])
def test_nothing_changes_without_the_right_pin(action, minutes, pin, check, result):
    gate = Gate(Config(), {"2026-08-07": DayUsage(600)}, FRI.timestamp() + 60)
    assert ask(gate, action, minutes, pin, check)["result"] == result
    assert gate.remaining(FRI) == 6600 and gate.ban_left(FRI) == 60


@pytest.mark.parametrize("action,minutes", [
    ("add", 45), ("add", -30), ("remove", -30), ("suspend", 0), ("suspend", 15),
    ("unban", 0), ("reset", 0), ("grant", 30), ("clear-pin-lock", 0), ("add", "30"), ("add", None)])
def test_other_changes_are_refused_even_with_the_pin(action, minutes):
    gate = Gate(Config())
    assert ask(gate, action, minutes) == {"result": "refused"}
    assert gate.remaining(FRI) == 7200 and gate.ban_left(FRI) == 0


def test_guessing_is_slowed_down():
    gate, now, waits = Gate(Config()), FRI, []
    for _ in range(13):
        reply = ask(gate, pin="0000", now=now)
        waits.append(reply["wait"] / 60)
        now += datetime.timedelta(seconds=reply["wait"])
    assert waits == [0, 0, 0, 0, 1, 2, 4, 8, 16, 32, 60, 60, 60]


def test_right_pin_is_refused_during_a_wait_then_clears_it():
    gate = Gate(Config(), pin_failures=4)
    assert ask(gate, pin="0000") == {"result": "wrong_pin", "wait": 60, "tries": 0}
    assert ask(gate) == {"result": "locked", "wait": 60}
    assert gate.remaining(FRI) == 7200
    assert gate.guard.failures == 5  # trying during a wait does not lengthen it
    assert ask(gate, now=FRI + datetime.timedelta(seconds=60)) == {"result": "ok"}
    assert gate.guard.failures == 0


def test_restart_does_not_give_fresh_guesses():
    gate = Gate(Config(), pin_failures=4)
    ask(gate, pin="0000")
    assert ask(Gate(Config(), **gate.snapshot()))["result"] == "locked"


def test_new_pin_ends_a_wait():
    gate = Gate(Config(), pin_failures=9, pin_locked_until=FRI.timestamp() + 999)
    assert gate.admin("clear-pin-lock", 0, FRI)[0]
    assert ask(gate) == {"result": "ok"}


def test_pin_file(tmp_path):
    path = tmp_path / "pin"
    assert load_pin(str(path)) is None
    save_pin("2468", str(path))
    check = load_pin(str(path))
    assert check("2468") and not check("2469") and not check("")
    assert "2468" not in path.read_text()
    path.write_text("{bad")
    assert load_pin(str(path)) is None


def test_old_pin_is_kept(tmp_path):
    old, new = tmp_path / "config.toml.old", tmp_path / "pin"
    digest = hashlib.pbkdf2_hmac("sha256", b"1357", b"abcd", 100_000).hex()
    old.write_text(f'birth_year = 2017\npin_salt = "abcd"\npin_hash = "{digest}"\n')
    assert import_old_pin(str(old), str(new))
    assert load_pin(str(new))("1357") and not load_pin(str(new))("2468")


@pytest.mark.parametrize("text", [None, "", 'pin_salt = "CHANGE_ME"\npin_hash = ""\n', "bad toml ["])
def test_no_old_pin(tmp_path, text):
    old, new = tmp_path / "config.toml.old", tmp_path / "pin"
    if text is not None:
        old.write_text(text)
    assert not import_old_pin(str(old), str(new))
    assert not new.exists()
