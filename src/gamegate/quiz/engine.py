import random
from gamegate.quiz.maths import gen_maths, Question
from gamegate.quiz.english import gen_english, grade_english


def next_question(tier: int, region: str, rng: random.Random,
                  english_tier: int = None) -> Question:
    # maths and english can sit at different tiers when adaptive difficulty has
    # pulled a child's subjects apart; english_tier defaults to `tier`.
    if rng.random() < 0.5:
        return gen_maths(tier, rng)
    return gen_english(english_tier if english_tier is not None else tier, region, rng)


def grade(question: Question, given: str, region: str, accept_both: bool) -> bool:
    if question.topic == "maths":
        return given.strip() == question.answer.strip()
    return grade_english(question, given, region, accept_both)


def _same_topic_question(topic: str, tier: int, region: str, rng: random.Random,
                         english_tier: int = None) -> Question:
    if topic == "maths":
        return gen_maths(tier, rng)
    return gen_english(english_tier if english_tier is not None else tier, region, rng)


class QuizSession:
    def __init__(self, tier, region, accept_both, rng, needed=5, english_tier=None):
        self.tier = tier
        # Per-subject tiers: maths uses `tier`, english uses `english_tier`
        # (falls back to `tier` for callers that don't split them).
        self.english_tier = english_tier if english_tier is not None else tier
        self.region = region
        self.accept_both = accept_both
        self.rng = rng
        self.needed = needed
        self.passed = 0
        self._seen = set()
        # Per-subject performance tally for adaptive difficulty. Each graded
        # answer counts once as an attempt; correct ones also bump `correct`.
        # Reported to the daemon on completion so it can ramp difficulty.
        self.attempts = {"maths": 0, "english": 0}
        self.correct = {"maths": 0, "english": 0}
        self._current = self._fresh(next_question)

    def _fresh(self, gen, *args) -> Question:
        """Draw a question whose prompt hasn't been shown this session.

        Bounded retries so a small question space can't loop forever; after the
        cap we accept a repeat rather than hang.
        """
        q = gen(*args) if args else gen(self.tier, self.region, self.rng, self.english_tier)
        for _ in range(20):
            if q.prompt not in self._seen:
                break
            q = gen(*args) if args else gen(self.tier, self.region, self.rng, self.english_tier)
        self._seen.add(q.prompt)
        return q

    def current(self) -> Question:
        return self._current

    def answer(self, given: str) -> bool:
        # Once the quiz is complete, ignore further answers so a rejected
        # grant (e.g. outside allowed hours) can't be inflated past `needed`.
        if self.is_complete():
            return True
        topic = self._current.topic
        ok = grade(self._current, given, self.region, self.accept_both)
        # Tally BEFORE regenerating, so the count reflects the question asked.
        self.attempts[topic] = self.attempts.get(topic, 0) + 1
        if ok:
            self.correct[topic] = self.correct.get(topic, 0) + 1
            self.passed += 1
            if not self.is_complete():
                self._current = self._fresh(next_question)
        else:
            self._current = self._fresh(
                _same_topic_question, topic, self.tier, self.region, self.rng,
                self.english_tier,
            )
        return ok

    def is_complete(self) -> bool:
        return self.passed >= self.needed
