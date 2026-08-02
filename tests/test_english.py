import random
from gamegate.quiz.english import gen_english, grade_english

def test_uk_spelling_expects_colour():
    rng = random.Random(0)
    # force tier 3 which has the colour/color clue; find a colour question
    for _ in range(50):
        q = gen_english(3, "UK", random.Random(_))
        if "colo" in q.prompt.lower() and "color" not in q.answer:
            assert q.answer == "colour"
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
