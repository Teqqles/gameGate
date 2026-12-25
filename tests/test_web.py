import datetime
import json

from gamegate.budget import DayUsage
from gamegate.config import Config
from gamegate.gate import Gate
from gamegate.state import write_status
from gamegate.web import read_status, render

FRI = datetime.datetime(2026, 8, 7, 17, 0)
NOW = 1_000_000.0


def page(used=0, bonus=0, playing=(), age=0, name="sam"):
    gate = Gate(Config(kid_user=name), {"2026-08-07": DayUsage(used, bonus)})
    gate.playing = playing
    return render({**gate.status(FRI), "updated": NOW - age}, NOW)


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
