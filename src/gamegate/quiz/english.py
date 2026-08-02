import random
from gamegate.quiz.maths import Question
from gamegate.quiz.banks import uk as _uk, us as _us


def _bank(region: str):
    return _us if region.upper() == "US" else _uk


def _pick(bank_map: dict, tier: int, rng: random.Random):
    t = tier
    while t > 0 and not bank_map.get(t):
        t -= 1
    entries = bank_map.get(t) or []
    if not entries:
        # fall back upward if nothing below
        for tt in sorted(bank_map):
            if bank_map[tt]:
                entries = bank_map[tt]
                break
    return rng.choice(entries)


def gen_english(tier: int, region: str, rng: random.Random) -> Question:
    bank = _bank(region)
    kind = rng.choice(["spelling", "grammar"])
    src = bank.SPELLING if kind == "spelling" else bank.GRAMMAR
    clue, answer = _pick(src, tier, rng)
    prompt = clue if clue.endswith("?") else f"{clue}?"
    return Question(prompt=prompt, answer=answer, topic="english")


def _norm(s: str) -> str:
    return s.strip().lower()


def _cross_region_answer(question_answer: str, current_region: str) -> str | None:
    """Find the cross-region answer by position lookup.

    Given an answer from one region, find its (tier, index) position in that region's
    SPELLING bank, then return the answer at the same (tier, index) in the OTHER
    region's SPELLING bank. This handles region-prefixed clues correctly.
    """
    current_bank = _bank(current_region)
    other_bank = _uk if current_region.upper() == "US" else _us

    # Find the answer's position in current region's SPELLING bank
    for tier, entries in current_bank.SPELLING.items():
        for idx, (clue, ans) in enumerate(entries):
            if _norm(ans) == _norm(question_answer):
                # Found it! Now get the answer at the same position in the other bank
                other_entries = other_bank.SPELLING.get(tier, [])
                if idx < len(other_entries):
                    return other_entries[idx][1]
    return None


def grade_english(question: Question, given: str, region: str, accept_both: bool) -> bool:
    if _norm(given) == _norm(question.answer):
        return True
    if accept_both:
        other = _cross_region_answer(question.answer, region)
        if other and _norm(given) == _norm(other):
            return True
    return False
