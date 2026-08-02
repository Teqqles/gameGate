import datetime
from gamegate.age import compute_age, age_band, difficulty_tier

def test_compute_age_by_year():
    assert compute_age(2017, datetime.date(2026, 8, 2)) == 9

def test_band_child_teen_off_boundaries():
    assert age_band(12) == "child"
    assert age_band(13) == "teen"
    assert age_band(15) == "teen"
    assert age_band(16) == "off"

def test_difficulty_ramps_with_age_and_clamps():
    assert difficulty_tier(5) == 1
    assert difficulty_tier(9) == 5
    assert difficulty_tier(4) == 1     # floor
    assert difficulty_tier(30) == 12   # ceiling
    assert difficulty_tier(9) < difficulty_tier(13)  # harder each year
