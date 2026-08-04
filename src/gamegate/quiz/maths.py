import random
from dataclasses import dataclass


@dataclass(frozen=True)
class Question:
    prompt: str
    answer: str
    topic: str
    # Extra answers accepted only when accept_both is on (e.g. the other
    # region's spelling of the same word). Empty for most questions.
    alt: tuple = ()


def gen_maths(tier: int, rng: random.Random) -> Question:
    hi = 2 + tier * 3  # operand ceiling grows with tier
    if tier <= 2:
        ops = ["+", "-"]
    elif tier <= 6:
        ops = ["+", "-", "*"]
    else:
        ops = ["+", "-", "*", "/"]
    op = rng.choice(ops)
    a = rng.randint(1, hi)
    b = rng.randint(1, hi)
    if op == "-":
        a, b = max(a, b), min(a, b)          # no negatives
        result = a - b
    elif op == "+":
        result = a + b
    elif op == "*":
        result = a * b
    else:  # division: build from product so it divides evenly
        result = a
        a = a * b
        result = a // b
    prompt = f"{a} {op} {b} = ?"
    return Question(prompt=prompt, answer=str(result), topic="maths")
