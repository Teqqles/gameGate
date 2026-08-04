import json
import os
from dataclasses import asdict
from gamegate.budget import BudgetLedger


def save_state(path: str, ledger, mode: str, skill: dict = None) -> None:
    payload = {
        "mode": mode,
        "ledger": asdict(ledger) if ledger else None,
        # Adaptive difficulty: {"maths": {...}, "english": {...}}. Root-owned
        # (this file is 0600) so the child cannot lower their own difficulty.
        "skill": skill or {},
    }
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f)
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass  # non-POSIX dev host


def load_state(path: str):
    """Return (ledger, mode, skill_dict). skill_dict is {} when absent so old
    state files (pre-adaptive-difficulty) load without migration."""
    if not os.path.exists(path):
        return None, "locked", {}
    with open(path, "r", encoding="utf-8") as f:
        payload = json.load(f)
    led = payload.get("ledger")
    ledger = BudgetLedger(**led) if led else None
    return ledger, payload.get("mode", "locked"), payload.get("skill", {})
