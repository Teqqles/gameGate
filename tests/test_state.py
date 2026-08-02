from gamegate.state import save_state, load_state
from gamegate.budget import open_window

def test_state_roundtrip(tmp_path):
    p = str(tmp_path / "state.json")
    led = open_window("2026-08-03:morning", 60, wall=1000.0, mono=5.0)
    save_state(p, led, mode="play")
    loaded, mode = load_state(p)
    assert mode == "play"
    assert loaded.window_key == "2026-08-03:morning"
    assert loaded.remaining_seconds == 3600

def test_missing_file_defaults_locked(tmp_path):
    loaded, mode = load_state(str(tmp_path / "nope.json"))
    assert loaded is None and mode == "locked"
