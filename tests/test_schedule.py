import datetime
from gamegate.schedule import default_windows, current_window, scaled_minutes

WD = datetime.datetime(2026, 8, 3, 7, 0)    # Monday 07:00
WD_EVE = datetime.datetime(2026, 8, 3, 18, 0) # Monday 18:00
WD_OUT = datetime.datetime(2026, 8, 3, 14, 0) # Monday 14:00
SAT = datetime.datetime(2026, 8, 1, 10, 0)   # Saturday 10:00

def test_weekday_morning_window():
    assert current_window(WD, default_windows()) == ("morning", 60)

def test_weekday_evening_window():
    assert current_window(WD_EVE, default_windows()) == ("evening", 30)

def test_outside_windows_is_none():
    assert current_window(WD_OUT, default_windows()) is None

def test_weekend_single_pool():
    assert current_window(SAT, default_windows()) == ("weekend", 120)

def test_teen_doubles_budget():
    assert scaled_minutes(60, "teen") == 120
    assert scaled_minutes(60, "child") == 60
