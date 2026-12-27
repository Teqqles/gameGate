import datetime

import pytest

from gamegate.config import Config, load_config
from gamegate.games import Proc
from gamegate.gate import EndSession, Gate
from gamegate.hours import closes_at, old_hours, opens_at, parse_hours
from gamegate.web import render, render_confirm

CFG = Config(kid_user="sam")
SHELL = Proc(10, 1, 1, exe="/usr/bin/plasmashell")


def at(text, day=7):  # 7 August 2026 is a Friday
    return datetime.datetime.fromisoformat(f"2026-08-{day:02d} {text}")


@pytest.mark.parametrize("time,is_open", [
    ("05:59:59", False), ("06:00", True), ("11:59:59", True), ("12:00", False),
    ("16:59", False), ("17:00", True), ("20:29:59", True), ("20:30", False), ("00:00", False)])
@pytest.mark.parametrize("day", [7, 8, 9])
def test_old_hours_hold_every_day(time, is_open, day):
    assert Gate(CFG).is_blocked(at(time, day)) is not is_open


def test_next_opening():
    assert opens_at(at("05:00"), CFG) == at("06:00")
    assert opens_at(at("13:00"), CFG) == at("17:00")
    assert opens_at(at("21:00"), CFG) == at("06:00", 8)
    school_days = Config(weekend_hours=())
    assert opens_at(at("21:00"), school_days) == at("06:00", 10)
    only_weekends = Config(weekday_hours=(), weekend_hours=("09:00-10:00",))
    assert opens_at(at("10:00", 9), only_weekends) == at("09:00", 15)


def test_weekdays_and_weekends_can_differ():
    cfg = Config(weekend_hours=("08:00-21:00",))
    assert closes_at(at("13:00", 7), cfg) is None
    assert closes_at(at("13:00", 8), cfg) == at("21:00", 8)


def test_hours_parsing():
    assert parse_hours(["17:00-20:30", "06:00-12:00"]) == ((360, 720), (1020, 1230))
    assert parse_hours(["06:00-12:00", "11:00-13:00", "13:00-14:00"]) == ((360, 840),)
    assert parse_hours(["00:00-24:00"]) == ((0, 1440),)
    for bad in ("6-12", "12:00-06:00", "06:00-06:00", "06:60-07:00", "20:00-24:01", ""):
        with pytest.raises(ValueError):
            parse_hours([bad])
    with pytest.raises(ValueError):
        parse_hours("06:00-12:00")


def test_bad_settings_are_reported_at_start(tmp_path):
    path = tmp_path / "config.toml"
    for text in ('weekday_hours = ["9-5"]', "weekday_hours = []\nweekend_hours = []"):
        path.write_text(text)
        with pytest.raises(ValueError):
            load_config(path)


def test_always_open_never_closes():
    gate = Gate(Config(weekday_hours=("00:00-24:00",), weekend_hours=("00:00-24:00",)))
    assert not gate.is_blocked(at("03:00")) and gate.closes_at(at("23:00")) is None


def test_warned_then_logged_out_at_closing_time():
    gate, titles, ended = Gate(CFG), [], []
    start = at("20:10")
    for t in range(0, 25 * 60, 2):
        now = start + datetime.timedelta(seconds=t)
        for action in gate.step(now, t, [SHELL]):
            (ended if isinstance(action, EndSession) else titles).append((now, action))
    assert [f"{n:%H:%M}" for n, _ in titles] == ["20:15", "20:25", "20:29", "20:30"]
    assert titles[0][1].title == "The computer closes at 20:30"
    assert titles[-1][1].title == "The computer is closed until 06:00"
    assert ended[0] == (at("20:31"), EndSession(force=False))


def test_login_just_before_closing_is_warned():
    gate = Gate(CFG)
    assert gate.step(at("20:20"), 0, []) == []
    assert len(gate.step(at("20:20:02"), 2, [SHELL])) == 1
    assert gate.step(at("20:20:04"), 4, [SHELL]) == []


def test_parent_can_open_a_closed_computer():
    gate = Gate(CFG)
    gate.admin("grant", 30, at("21:00"))
    assert not gate.is_blocked(at("21:29")) and gate.is_blocked(at("21:30"))
    assert gate.remaining(at("21:00")) == 150 * 60
    gate.admin("grant", 30, at("21:10"))
    assert gate.closes_at(at("21:10")) == at("22:00")
    assert not Gate(CFG, **gate.snapshot()).is_blocked(at("21:59"))
    gate.admin("ban", 60, at("21:20"))
    assert gate.is_blocked(at("21:20"))


def test_opening_at_any_fraction_of_a_second():
    for us in range(0, 1_000_000, 997):
        gate, now = Gate(CFG), at("21:00").replace(microsecond=us)
        gate.admin("grant", 30, now)
        assert gate.closes_at(now) == at("21:30")


def test_opening_runs_on_into_normal_hours():
    gate = Gate(CFG)
    gate.admin("grant", 60, at("16:30"))
    assert gate.closes_at(at("16:30")) == at("20:30")


def test_extra_time_does_not_move_closing_time():
    gate = Gate(CFG)
    gate.admin("grant", 60, at("20:00"))
    assert gate.is_blocked(at("20:30"))


def test_suspension_ending_outside_hours():
    gate = Gate(CFG)
    gate.admin("ban", 180, at("19:00"))
    assert gate.back_at(at("19:00")) == at("06:00", 8)
    gate.admin("ban", 60, at("17:00"))
    assert gate.back_at(at("17:00")) == at("18:00")
    assert gate.is_blocked(at("17:59")) and not gate.is_blocked(at("18:00"))


def page(gate, now):
    return {**gate.status(now), "updated": 0, "pin_set": True}


def test_status_page():
    closed = render(page(Gate(CFG), at("21:00")), 0)
    assert "Outside Sam\u2019s computer hours" in closed and "9h 00m" in closed
    assert "Saturday 08 August at 06:00" in closed
    assert "Open the computer for" in closed and "/remove/" not in closed
    assert "Computer closes at 20:30" in render(page(Gate(CFG), at("18:00")), 0)
    assert "Open the computer for 30 minutes?" in render_confirm(
        "add", 30, page(Gate(CFG), at("21:00")), 0)
    assert "still closes at 20:30" in render_confirm("add", 30, page(Gate(CFG), at("20:00")), 0)


def test_old_settings_are_read(tmp_path):
    path = tmp_path / "config.toml.old"
    assert old_hours(str(path)) is None
    path.write_text('birth_year = 2017\n[[window]]\nname = "a"\nstart = "07:30"\nend = "09:00"\n'
                    'base_minutes = 60\n[[window]]\nname = "b"\nstart = "16:00"\nend = "19:15"\n')
    assert old_hours(str(path)) == ["07:30-09:00", "16:00-19:15"]
    for bad in ("birth_year = 2017\n", '[[window]]\nstart = "9"\nend = "10"\n', "bad ["):
        path.write_text(bad)
        assert old_hours(str(path)) is None
