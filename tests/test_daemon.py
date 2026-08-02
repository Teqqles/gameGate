import datetime
from gamegate.daemon import decide_open, handle_extend
from gamegate.config import Config
from gamegate.schedule import default_windows
from gamegate.budget import open_window, is_expired

def _cfg(birth_year):
    return Config(
        birth_year=birth_year, english_region="UK", accept_both=False,
        extend_minutes=15, extend_cap_minutes=30, weekend_pool_minutes=120,
        pin_salt="s", pin_hash="", windows=default_windows(),
    )

MON_AM = datetime.datetime(2026, 8, 3, 7, 0)   # Monday morning
MON_OUT = datetime.datetime(2026, 8, 3, 14, 0) # Monday afternoon (no window)

def test_off_band_disables_gating():
    cfg = _cfg(2008)  # age ~18 in 2026
    led, mode, _ = decide_open(MON_AM, cfg, None)
    assert mode == "off" and led is None

def test_child_opens_60_min_morning():
    cfg = _cfg(2017)  # age 9
    led, mode, _ = decide_open(MON_AM, cfg, None)
    assert mode == "play"
    assert led.remaining_seconds == 3600
    assert led.window_key == "2026-08-03:morning"

def test_teen_doubles_to_120_min():
    cfg = _cfg(2012)  # age 14
    led, mode, _ = decide_open(MON_AM, cfg, None)
    assert led.remaining_seconds == 7200

def test_outside_hours_locked():
    cfg = _cfg(2017)
    led, mode, _ = decide_open(MON_OUT, cfg, None)
    assert mode == "locked"

def test_extend_cap_doubles_for_teen():
    cfg = _cfg(2012)  # teen
    led = open_window("k", 120, wall=0.0, mono=0.0)
    led, ok1 = handle_extend(cfg, led, "teen")   # +15
    led, ok2 = handle_extend(cfg, led, "teen")   # +15 (30 total)
    led, ok3 = handle_extend(cfg, led, "teen")   # +15 (45 total)
    led, ok4 = handle_extend(cfg, led, "teen")   # +15 -> 60 = cap(30)*2
    led, ok5 = handle_extend(cfg, led, "teen")   # over
    assert ok1 and ok2 and ok3 and ok4 and not ok5

def test_expired_window_does_not_reopen():
    """Expired window with matching key stays locked; no fresh budget granted."""
    cfg = _cfg(2017)  # age 9, 60-min window
    # First open: fresh window
    led1, mode1, _ = decide_open(MON_AM, cfg, None)
    assert mode1 == "play"
    assert led1.remaining_seconds == 3600
    assert led1.window_key == "2026-08-03:morning"
    # Simulate expiry: same window_key, zero remaining
    from dataclasses import replace
    expired = replace(led1, remaining_seconds=0)
    assert is_expired(expired)
    # Attempt to reopen the same window -> should stay locked, no fresh budget
    led2, mode2, msg2 = decide_open(MON_AM, cfg, expired)
    assert mode2 == "locked"
    assert led2.remaining_seconds == 0  # NOT 3600
    assert "budget used" in msg2.lower()
