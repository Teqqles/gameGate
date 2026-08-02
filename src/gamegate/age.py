import datetime


def compute_age(birth_year: int, today: datetime.date) -> int:
    return today.year - birth_year


def age_band(age: int) -> str:
    if age < 13:
        return "child"
    if age <= 15:
        return "teen"
    return "off"


def difficulty_tier(age: int) -> int:
    tier = age - 4
    return max(1, min(12, tier))
