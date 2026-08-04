import datetime
import pytest
from gamegate.daemon import (
    handle_admin, status_reason, _as_int, _as_dict, next_applied_mode,
    fold_quiz_performance,
)
from gamegate import skill as skillmod
from gamegate.config import Config
from gamegate.schedule import default_windows
from gamegate.budget import open_window


def _cfg(birth_year=2017):
    return Config(
        birth_year=birth_year, english_region="UK", accept_both=False,
        extend_minutes=15, extend_cap_minutes=30, weekend_pool_minutes=120,
        pin_salt="s", pin_hash="", kid_user="kid", windows=default_windows(),
    )


NOW = datetime.datetime(2026, 8, 4, 10, 0)


def test_status_reports_without_change():
    cfg = _cfg()
    led = open_window("k", 30, wall=0.0, mono=0.0)   # 1800s
    led2, mode2, resp = handle_admin("status", 0, cfg, led, "play", NOW)
    assert led2 is led and mode2 == "play"
    assert resp["ok"] and "remaining=1800s" in resp["message"]


def test_grant_adds_time_and_unlocks():
    cfg = _cfg()
    led = open_window("k", 0, wall=0.0, mono=0.0)    # expired
    led2, mode2, resp = handle_admin("grant", 20, cfg, led, "locked", NOW)
    assert led2.remaining_seconds == 1200
    assert mode2 == "play"
    assert resp["ok"]


def test_grant_with_no_ledger_seeds_window():
    cfg = _cfg()
    led2, mode2, resp = handle_admin("grant", 10, cfg, None, "locked", NOW)
    assert led2 is not None
    assert led2.remaining_seconds == 600
    assert mode2 == "play"


def test_revoke_clamps_and_locks_when_emptied():
    cfg = _cfg()
    led = open_window("k", 10, wall=0.0, mono=0.0)   # 600s
    led2, mode2, resp = handle_admin("revoke", 20, cfg, led, "play", NOW)
    assert led2.remaining_seconds == 0
    assert mode2 == "locked"


def test_revoke_partial_keeps_playing():
    cfg = _cfg()
    led = open_window("k", 30, wall=0.0, mono=0.0)   # 1800s
    led2, mode2, _ = handle_admin("revoke", 10, cfg, led, "play", NOW)
    assert led2.remaining_seconds == 1200
    assert mode2 == "play"


def test_lock_keeps_remaining_time():
    cfg = _cfg()
    led = open_window("k", 30, wall=0.0, mono=0.0)
    led2, mode2, _ = handle_admin("lock", 0, cfg, led, "play", NOW)
    assert mode2 == "locked"
    assert led2.remaining_seconds == 1800   # time preserved, just re-gated


def test_reset_wipes_budget():
    cfg = _cfg()
    led = open_window("k", 30, wall=0.0, mono=0.0)
    led2, mode2, _ = handle_admin("reset", 0, cfg, led, "play", NOW)
    assert led2 is None
    assert mode2 == "locked"


def test_unknown_action_reports_failure():
    cfg = _cfg()
    led = open_window("k", 30, wall=0.0, mono=0.0)
    led2, mode2, resp = handle_admin("frobnicate", 0, cfg, led, "play", NOW)
    assert not resp["ok"]
    assert led2 is led and mode2 == "play"   # no change on unknown


def test_pause_freezes_and_keeps_time():
    cfg = _cfg()
    led = open_window("k", 30, wall=0.0, mono=0.0)   # 1800s
    led2, mode2, resp = handle_admin("pause", 0, cfg, led, "play", NOW)
    assert mode2 == "paused"
    assert led2.remaining_seconds == 1800            # nothing consumed
    assert resp["ok"]


def test_pause_refuses_with_no_time():
    cfg = _cfg()
    led2, mode2, resp = handle_admin("pause", 0, cfg, None, "locked", NOW)
    assert not resp["ok"] and mode2 == "locked"


def test_resume_returns_to_play_without_burning_frozen_span():
    cfg = _cfg()
    # Ledger paused with an OLD last_mono; resume must refresh it so the next
    # tick() doesn't charge the whole paused interval.
    led = open_window("k", 30, wall=0.0, mono=0.0)   # last_mono = 0.0
    led2, mode2, resp = handle_admin("resume", 0, cfg, led, "paused", NOW)
    assert mode2 == "play"
    assert led2.remaining_seconds == 1800            # unchanged by resume
    assert led2.last_mono > led.last_mono            # refreshed to now
    assert resp["ok"]


def test_resume_when_not_paused_is_rejected():
    cfg = _cfg()
    led = open_window("k", 30, wall=0.0, mono=0.0)
    led2, mode2, resp = handle_admin("resume", 0, cfg, led, "play", NOW)
    assert not resp["ok"] and mode2 == "play"


# --- status_reason: every mode yields a sensible, distinct explanation -------

@pytest.mark.parametrize("mode, seconds, expected_substrings", [
    ("play", 1800, ["counting down"]),
    ("paused", 1800, ["paused", "30m"]),               # 1800s = 30m held
    ("locked", 0, ["time's up"]),                      # expired budget
    ("locked", 1800, ["quiz"]),                        # fresh: gate, not time's-up
    ("homework", 1800, ["homework"]),
    ("off", 1800, ["disabled"]),
])
def test_status_reason_explains_each_mode(mode, seconds, expected_substrings):
    led = open_window("k", seconds // 60, wall=0.0, mono=0.0)
    reason = status_reason(mode, led).lower()
    for expected in expected_substrings:
        assert expected in reason


@pytest.mark.parametrize("mode, expected", [
    ("homework", "homework"),
    ("off", "disabled"),
    ("locked", "quiz"),          # no ledger must read as a gate, never time's-up
])
def test_status_reason_safe_with_no_ledger(mode, expected):
    assert expected in status_reason(mode, None).lower()


# --- _as_int: untrusted socket input must never crash the daemon ------------

@pytest.mark.parametrize("value, expected", [
    ("30", 30),
    ("-5", -5),
    (7, 7),
    ("abc", 0),
    (None, 0),
    (["not", "an", "int"], 0),
    ("1.5", 0),                  # int() rejects float strings — no crash
])
def test_as_int_coerces_or_defaults(value, expected):
    # The kid's UI shares the control socket's group, so these payloads are
    # untrusted; every case must return an int, never raise.
    assert _as_int(value) == expected


def test_as_int_honours_custom_default():
    assert _as_int({}, default=3) == 3


@pytest.mark.parametrize("value, expected", [
    ({"a": 1}, {"a": 1}),
    (None, {}),
    ("nope", {}),
    ([1, 2], {}),
])
def test_as_dict_coerces_non_dict_to_empty(value, expected):
    assert _as_dict(value) == expected


# --- next_applied_mode: the fail-closed invariant for the network gate ------

@pytest.mark.parametrize("target, current, apply_ok, expected", [
    ("locked", "play", True, "locked"),   # success records the new mode
    ("locked", "play", False, "play"),    # failure keeps stale mode -> retry
    ("locked", None, False, None),        # first-ever failure stays unset
])
def test_gate_advances_only_on_successful_apply(target, current, apply_ok, expected):
    # On apply failure the mode must NOT advance, or the child keeps open egress
    # behind a locked screen while the loop believes the gate is installed.
    assert next_applied_mode(target, current, apply_ok) == expected


# --- fold_quiz_performance: adaptive difficulty from untrusted tallies -------

def _fresh_skill():
    return {"maths": skillmod.SkillState(), "english": skillmod.SkillState()}


def test_fold_accumulates_tallies_per_subject():
    skill = fold_quiz_performance(
        _fresh_skill(), {"maths": 5, "english": 3}, {"maths": 5, "english": 3})
    # Below the step sample size, offsets hold but the tallies are banked.
    assert skill["maths"].seen == 5 and skill["maths"].correct == 5
    assert skill["english"].seen == 3 and skill["english"].correct == 3


@pytest.mark.parametrize("attempts, correct", [
    ({"history": 9}, {"history": 9}),     # unknown subject ignored
    ("garbage", None),                    # non-dict payloads
    ({"maths": "abc"}, {"maths": "xyz"}), # non-numeric tallies
])
def test_fold_survives_untrusted_payload(attempts, correct):
    # Malformed client input must not crash and must leave skill unchanged.
    skill = fold_quiz_performance(_fresh_skill(), attempts, correct)
    assert skill["maths"].seen == 0 and skill["english"].seen == 0
