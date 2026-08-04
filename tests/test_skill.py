from gamegate.skill import (
    SkillState, record, from_dict, to_dict,
    STEP_MIN_SAMPLE, OFFSET_MAX, OFFSET_MIN,
)


def test_no_step_before_min_sample():
    s = SkillState()
    s = record(s, attempts=3, correct=3)   # < STEP_MIN_SAMPLE
    assert s.offset == 0
    assert s.seen == 3 and s.correct == 3


def test_high_accuracy_ramps_up_one_tier_and_resets():
    s = SkillState()
    s = record(s, attempts=STEP_MIN_SAMPLE, correct=STEP_MIN_SAMPLE)  # 100%
    assert s.offset == 1
    assert s.seen == 0 and s.correct == 0   # window reset after a step


def test_low_accuracy_ramps_down():
    s = SkillState(offset=2)
    s = record(s, attempts=STEP_MIN_SAMPLE, correct=0)   # 0%
    assert s.offset == 1


def test_mid_accuracy_holds_steady():
    s = SkillState(offset=1)
    # 70% — between DOWN(0.5) and UP(0.9): no change, but window resets.
    s = record(s, attempts=10, correct=7)
    assert s.offset == 1
    assert s.seen == 0


def test_ramp_is_slow_one_step_per_window():
    """Even a huge perfect sample only moves ONE tier per accumulated window."""
    s = SkillState()
    s = record(s, attempts=100, correct=100)
    assert s.offset == 1   # not +12


def test_offset_clamped_at_ceiling():
    s = SkillState(offset=OFFSET_MAX)
    s = record(s, attempts=STEP_MIN_SAMPLE, correct=STEP_MIN_SAMPLE)
    assert s.offset == OFFSET_MAX


def test_offset_clamped_at_floor():
    s = SkillState(offset=OFFSET_MIN)
    s = record(s, attempts=STEP_MIN_SAMPLE, correct=0)
    assert s.offset == OFFSET_MIN


def test_accumulates_across_small_quizzes_then_steps():
    """A 5-question quiz is below the sample floor; two of them cross it."""
    s = SkillState()
    s = record(s, attempts=5, correct=5)   # seen=5, no step
    assert s.offset == 0 and s.seen == 5
    s = record(s, attempts=5, correct=5)   # seen=10 >= 8 -> step up
    assert s.offset == 1


def test_dict_roundtrip():
    s = SkillState(offset=3, seen=4, correct=2)
    assert from_dict(to_dict(s)) == s
    assert from_dict(None) == SkillState()
