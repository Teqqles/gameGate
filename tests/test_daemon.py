import datetime
from gamegate.daemon import decide_open, handle_extend
from gamegate.config import Config
from gamegate.schedule import default_windows
from gamegate.budget import open_window, is_expired

def _cfg(birth_year):
    return Config(
        birth_year=birth_year, english_region="UK", accept_both=False,
        extend_minutes=15, extend_cap_minutes=30, weekend_pool_minutes=120,
        pin_salt="s", pin_hash="", kid_user="kid", windows=default_windows(),
    )

MON_AM = datetime.datetime(2026, 8, 3, 7, 0)   # Monday morning
MON_PM = datetime.datetime(2026, 8, 3, 18, 0)  # Monday evening window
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


def test_leftover_carries_into_next_window():
    """Unused time from the previous window is added to the next window's base."""
    cfg = _cfg(2017)  # child: morning base 60m, evening base 30m
    # Morning opened, 15 min (900s) left unused when evening arrives.
    from dataclasses import replace
    morning = open_window("2026-08-03:morning", 60, wall=0.0, mono=0.0)
    morning = replace(morning, remaining_seconds=900)
    led, mode, _ = decide_open(MON_PM, cfg, morning)
    assert mode == "play"
    assert led.window_key == "2026-08-03:evening"
    assert led.remaining_seconds == 30 * 60 + 900   # 30m base + 15m carried = 2700


def test_carryover_capped_at_double_base():
    """Carried leftover cannot push a window above 2x its own base."""
    cfg = _cfg(2017)  # evening base 30m -> cap 60m
    from dataclasses import replace
    # Huge leftover from morning (nearly a full 60m).
    morning = open_window("2026-08-03:morning", 60, wall=0.0, mono=0.0)
    morning = replace(morning, remaining_seconds=3600)
    led, mode, _ = decide_open(MON_PM, cfg, morning)
    assert led.remaining_seconds == 2 * 30 * 60      # capped at 60m, not 90m


def test_expired_prior_window_carries_nothing():
    """An expired previous window contributes 0 carryover (no refarm exploit)."""
    cfg = _cfg(2017)
    from dataclasses import replace
    spent_morning = open_window("2026-08-03:morning", 60, wall=0.0, mono=0.0)
    spent_morning = replace(spent_morning, remaining_seconds=0)
    led, mode, _ = decide_open(MON_PM, cfg, spent_morning)
    assert led.remaining_seconds == 30 * 60          # evening base only, no bonus
