"""Adaptive difficulty.

The age tier (age - 4) sets a baseline; this module tracks how the child is
actually performing and nudges a per-subject OFFSET on top of it, so questions
drift toward their real skill level rather than their birthday.

Design goals:
  * Slow. One tier step at a time, and only after a meaningful sample of
    questions (STEP_MIN_SAMPLE) — never a jump off a single lucky/unlucky quiz.
  * Sustained. Ramp UP only on consistently high accuracy; ramp DOWN when
    they're clearly struggling, so a hard patch eases back automatically.
  * Bounded. The offset is clamped so it can never wander absurdly far from the
    age baseline in either direction.
  * Tamper-proof by placement: the state lives in the daemon's root-owned
    state.json. The child's UI only reports raw (attempts, correct) counts; the
    daemon owns the decision.

The accuracy signal is attempts-vs-correct within a subject, accumulated ACROSS
quizzes in the daemon until STEP_MIN_SAMPLE is reached, then a single step is
taken and the window resets.
"""

from dataclasses import dataclass, replace, asdict

# Minimum attempts in a subject before we allow a tier step. Larger = slower,
# steadier adaptation; this is the main "ramp slowly" lever.
STEP_MIN_SAMPLE = 8

# Accuracy thresholds over the accumulated window.
UP_ACCURACY = 0.9      # crushing it -> make it harder
DOWN_ACCURACY = 0.5    # struggling -> ease off

# How far the offset may stray from the age baseline, in tiers.
OFFSET_MIN = -3
OFFSET_MAX = 4


@dataclass(frozen=True)
class SkillState:
    """Per-subject adaptive state.

    offset:    tiers added to the age baseline (may be negative).
    seen:      attempts accumulated since the last tier step.
    correct:   of those attempts, how many were right.
    """
    offset: int = 0
    seen: int = 0
    correct: int = 0


def record(state: SkillState, attempts: int, correct: int) -> SkillState:
    """Fold one quiz's (attempts, correct) for a subject into the state and, once
    enough data has accumulated, take at most one tier step and reset the window.

    Stepping resets seen/correct so each decision is made on fresh evidence and
    a single great (or poor) run can't compound into multiple jumps at once.
    """
    seen = state.seen + max(0, attempts)
    got = state.correct + max(0, min(correct, attempts))
    if seen < STEP_MIN_SAMPLE:
        return replace(state, seen=seen, correct=got)
    accuracy = got / seen if seen else 0.0
    offset = state.offset
    if accuracy >= UP_ACCURACY:
        offset = min(OFFSET_MAX, offset + 1)
    elif accuracy <= DOWN_ACCURACY:
        offset = max(OFFSET_MIN, offset - 1)
    # Window consumed — reset regardless of whether we stepped, so borderline
    # accuracy doesn't sit forever re-triggering on every new attempt.
    return SkillState(offset=offset, seen=0, correct=0)


def to_dict(state: SkillState) -> dict:
    return asdict(state)


def from_dict(d) -> SkillState:
    if not d:
        return SkillState()
    return SkillState(
        offset=int(d.get("offset", 0)),
        seen=int(d.get("seen", 0)),
        correct=int(d.get("correct", 0)),
    )
