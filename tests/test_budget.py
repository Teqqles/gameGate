from gamegate.budget import open_window, tick, extend, is_expired

def test_open_window_sets_remaining():
    l = open_window("2026-08-03:morning", 60, wall=1000.0, mono=5.0)
    assert l.remaining_seconds == 3600
    assert not is_expired(l)

def test_tick_uses_monotonic_delta():
    l = open_window("k", 1, wall=1000.0, mono=5.0)      # 60s
    l = tick(l, wall=1010.0, mono=15.0)                 # 10s elapsed
    assert l.remaining_seconds == 50

def test_backward_wall_clock_does_not_refund():
    l = open_window("k", 1, wall=1000.0, mono=5.0)      # 60s
    # attacker sets clock back an hour; monotonic still advances 10s
    l = tick(l, wall=1000.0 - 3600, mono=15.0)
    assert l.remaining_seconds == 50                    # only mono delta counted

def test_subsecond_ticks_do_not_leak_time():
    """Waking many times per second must still consume real elapsed time.

    Bug: tick() advanced last_mono to `mono` while subtracting int(elapsed), so
    sub-second wakes subtracted 0 but discarded the fraction -> huge undercount
    (an hour of play burned only ~15 min of budget)."""
    l = open_window("k", 60, wall=0.0, mono=0.0)   # 3600s
    # 3600 wakes at 0.5s spacing = 1800s of real time elapsed.
    for i in range(1, 3601):
        l = tick(l, wall=float(i) * 0.5, mono=float(i) * 0.5)
    assert l.remaining_seconds == 3600 - 1800   # exactly half consumed


def test_expiry_floors_at_zero():
    l = open_window("k", 1, wall=0.0, mono=0.0)         # 60s
    l = tick(l, wall=100.0, mono=120.0)                 # 120s elapsed
    assert l.remaining_seconds == 0
    assert is_expired(l)

def test_extend_respects_cap():
    l = open_window("k", 1, wall=0.0, mono=0.0)
    l, ok1 = extend(l, add_seconds=900, cap_seconds=1800)   # +15m, cap 30m
    assert ok1 and l.remaining_seconds == 60 + 900
    l, ok2 = extend(l, add_seconds=900, cap_seconds=1800)   # +15m -> at cap
    assert ok2
    l, ok3 = extend(l, add_seconds=900, cap_seconds=1800)   # over cap
    assert not ok3
