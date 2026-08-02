import random
from gamegate.quiz.engine import QuizSession, next_question, grade


def test_correct_answer_advances_passed_count():
    s = QuizSession(tier=1, region="UK", accept_both=False, rng=random.Random(3), needed=5)
    q = s.current()
    ok = s.answer(q.answer)          # answer correctly
    assert ok is True
    assert s.passed == 1


def test_wrong_answer_keeps_same_topic_and_does_not_advance():
    s = QuizSession(tier=1, region="UK", accept_both=False, rng=random.Random(3), needed=5)
    topic_before = s.current().topic
    ok = s.answer("definitely-wrong-xyz")
    assert ok is False
    assert s.passed == 0
    assert s.current().topic == topic_before   # replacement same topic


def test_five_correct_completes():
    s = QuizSession(tier=1, region="UK", accept_both=False, rng=random.Random(9), needed=5)
    while not s.is_complete():
        s.answer(s.current().answer)
    assert s.passed == 5 and s.is_complete()
