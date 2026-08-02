import json


def encode(msg: dict) -> bytes:
    return (json.dumps(msg) + "\n").encode("utf-8")


def decode(line: bytes) -> dict:
    return json.loads(line.decode("utf-8"))


def req_status() -> dict:
    return {"type": "status"}


def req_quiz_pass(kind: str) -> dict:
    return {"type": "quiz_pass", "kind": kind}


def req_pin(pin: str) -> dict:
    return {"type": "pin", "pin": pin}


def resp_status(mode, remaining_seconds, can_extend, band) -> dict:
    return {
        "type": "status",
        "mode": mode,
        "remaining_seconds": remaining_seconds,
        "can_extend": can_extend,
        "band": band,
    }


def resp_result(ok, message) -> dict:
    return {"type": "result", "ok": ok, "message": message}
