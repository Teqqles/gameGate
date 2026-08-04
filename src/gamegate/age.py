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


def effective_tier(age: int, offset: int = 0) -> int:
    """Age baseline plus an adaptive skill offset, clamped to the valid 1..12
    tier range. Used so questions track measured performance, not just age."""
    return max(1, min(12, difficulty_tier(age) + offset))
