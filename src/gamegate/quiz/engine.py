import random
from gamegate.quiz.maths import gen_maths, Question
from gamegate.quiz.english import gen_english, grade_english


def next_question(tier: int, region: str, rng: random.Random) -> Question:
    if rng.random() < 0.5:
        return gen_maths(tier, rng)
    return gen_english(tier, region, rng)


def grade(question: Question, given: str, region: str, accept_both: bool) -> bool:
    if question.topic == "maths":
        return given.strip() == question.answer.strip()
    return grade_english(question, given, region, accept_both)


def _same_topic_question(topic: str, tier: int, region: str, rng: random.Random) -> Question:
    return gen_maths(tier, rng) if topic == "maths" else gen_english(tier, region, rng)


class QuizSession:
    def __init__(self, tier, region, accept_both, rng, needed=5):
        self.tier = tier
        self.region = region
        self.accept_both = accept_both
        self.rng = rng
        self.needed = needed
        self.passed = 0
        self._current = next_question(tier, region, rng)

    def current(self) -> Question:
        return self._current

    def answer(self, given: str) -> bool:
        ok = grade(self._current, given, self.region, self.accept_both)
        if ok:
            self.passed += 1
            self._current = next_question(self.tier, self.region, self.rng)
        else:
            self._current = _same_topic_question(
                self._current.topic, self.tier, self.region, self.rng
            )
        return ok

    def is_complete(self) -> bool:
        return self.passed >= self.needed
