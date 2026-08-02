import json
import os
from dataclasses import asdict
from gamegate.budget import BudgetLedger


def save_state(path: str, ledger, mode: str) -> None:
    payload = {"mode": mode, "ledger": asdict(ledger) if ledger else None}
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f)
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass  # non-POSIX dev host


def load_state(path: str):
    if not os.path.exists(path):
        return None, "locked"
    with open(path, "r", encoding="utf-8") as f:
        payload = json.load(f)
    led = payload.get("ledger")
    ledger = BudgetLedger(**led) if led else None
    return ledger, payload.get("mode", "locked")
