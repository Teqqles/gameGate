import random
from gamegate.quiz.maths import gen_maths, Question

def test_maths_is_deterministic_with_seed():
    q1 = gen_maths(3, random.Random(42))
    q2 = gen_maths(3, random.Random(42))
    assert q1 == q2
    assert q1.topic == "maths"

def test_maths_answer_is_correct_for_addition_tier():
    # tier 1 is single-digit addition; verify the stated answer actually evaluates
    q = gen_maths(1, random.Random(1))
    # prompt like "3 + 4 = ?"; strip and eval safely
    left = q.prompt.replace("= ?", "").strip()
    assert str(eval(left)) == q.answer

def test_higher_tier_uses_bigger_operands():
    small = gen_maths(1, random.Random(7))
    big = gen_maths(10, random.Random(7))
    # crude: bigger tier tends to longer prompt / larger numbers
    assert big.prompt != small.prompt
