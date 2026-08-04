import random
from gamegate.quiz.english import (
    gen_english, grade_english, _SPELL_COMMON, _SPELL_REGIONAL,
)


def test_spelling_clues_never_reveal_the_answer():
    """A spelling clue must be a definition, not the word itself — otherwise
    the child just copies it. Guards the generative banks against that regression."""
    for clue, ans, _ in _SPELL_COMMON:
        assert ans.lower() not in clue.lower(), f"clue leaks answer: {clue!r} -> {ans}"
    for clue, uk, us, _ in _SPELL_REGIONAL:
        assert uk.lower() not in clue.lower(), f"clue leaks UK answer: {clue!r} -> {uk}"
        assert us.lower() not in clue.lower(), f"clue leaks US answer: {clue!r} -> {us}"


def test_ample_variety_at_child_tier():
    """A 9-year-old (tier 5) must see far more than the 5-question quiz size, so
    the same set can't recur every quiz. Generative banks should yield 100+."""
    seen = set()
    rng = random.Random(1)
    for _ in range(5000):
        seen.add(gen_english(5, "UK", rng).prompt)
    assert len(seen) >= 100


def test_regional_spelling_grades_per_region_and_accepts_both():
    rng = random.Random(3)
    for _ in range(500):
        q = gen_english(6, "UK", rng)
        if q.alt:  # a regional word: answer is UK spelling, alt is US
            assert grade_english(q, q.answer, "UK", accept_both=False) is True
            assert grade_english(q, q.alt[0], "UK", accept_both=False) is False
            assert grade_english(q, q.alt[0], "UK", accept_both=True) is True
            return
    raise AssertionError("no regional spelling question generated")

def test_uk_spelling_expects_colour():
    # tier 3 (and its band) contains the British-spelling colo_r clue; find it.
    # Match on the expected answer, not a loose 'colo' prompt substring, since
    # the band now also includes lower-tier clues like "Colour of the sky"->blue.
    for _ in range(200):
        q = gen_english(3, "UK", random.Random(_))
        if q.answer == "colour":
            assert grade_english(q, "colour", "UK", accept_both=False) is True
            assert grade_english(q, "color", "UK", accept_both=False) is False
            return
    raise AssertionError("no colour question generated")

def test_grading_is_case_insensitive_and_trimmed():
    rng = random.Random(1)
    q = gen_english(2, "US", rng)
    assert grade_english(q, f"  {q.answer.upper()}  ", "US", accept_both=False) is True

def test_accept_both_allows_cross_region_spelling():
    # a UK 'colour' question graded with accept_both should accept 'color'
    for _ in range(50):
        q = gen_english(3, "UK", random.Random(_))
        if q.answer == "colour":
            assert grade_english(q, "color", "UK", accept_both=True) is True
            return
    raise AssertionError("no colour question generated")
