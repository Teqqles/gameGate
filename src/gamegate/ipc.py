import json


def encode(msg: dict) -> bytes:
    return (json.dumps(msg) + "\n").encode("utf-8")


def decode(line: bytes) -> dict:
    return json.loads(line.decode("utf-8"))


def req_status() -> dict:
    return {"type": "status"}


def req_quiz_pass(kind: str, attempts: dict = None, correct: dict = None) -> dict:
    # attempts/correct: per-subject tallies ({"maths": n, "english": n}) the
    # daemon folds into adaptive difficulty. Omitted for callers that don't
    # track them (treated as no performance data).
    return {
        "type": "quiz_pass",
        "kind": kind,
        "attempts": attempts or {},
        "correct": correct or {},
    }


def req_pin(pin: str) -> dict:
    return {"type": "pin", "pin": pin}


def resp_status(mode, remaining_seconds, can_extend, band, reason="",
                maths_tier=None, english_tier=None) -> dict:
    return {
        "type": "status",
        "mode": mode,
        "remaining_seconds": remaining_seconds,
        "can_extend": can_extend,
        "band": band,
        # Human-readable explanation of the current mode — in particular WHY the
        # countdown is not running (admin pause, homework, outside hours, ...).
        # Surfaced in the HUD and by `gamegate-admin status`.
        "reason": reason,
        # Adaptive per-subject difficulty tiers the UI should build the quiz at.
        # None means "use the age baseline" (older clients / no adaptation yet).
        "maths_tier": maths_tier,
        "english_tier": english_tier,
    }


def resp_result(ok, message) -> dict:
    return {"type": "result", "ok": ok, "message": message}


# --- admin protocol (root-only socket) ---

def req_admin(action: str, minutes: int = 0, pin: str = "", subject: str = "") -> dict:
    return {"type": "admin", "action": action, "minutes": minutes,
            "pin": pin, "subject": subject}
