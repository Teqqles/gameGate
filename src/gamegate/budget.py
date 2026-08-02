from dataclasses import dataclass, replace


@dataclass(frozen=True)
class BudgetLedger:
    window_key: str
    remaining_seconds: int
    extend_seconds_used: int
    last_wall: float
    last_mono: float


def open_window(window_key: str, minutes: int, wall: float, mono: float) -> BudgetLedger:
    return BudgetLedger(window_key, minutes * 60, 0, wall, mono)


def tick(ledger: BudgetLedger, wall: float, mono: float) -> BudgetLedger:
    # Note: last_mono is per-boot; after reboot, last_mono from the previous boot
    # may be larger than the new boot's monotonic reference, yielding negative elapsed.
    # The guard clamps to 0, safely preventing time refunds on the first post-reboot tick.
    elapsed = mono - ledger.last_mono
    if elapsed < 0:
        elapsed = 0  # monotonic should never go back; guard anyway
    remaining = max(0, ledger.remaining_seconds - int(elapsed))
    return replace(ledger, remaining_seconds=remaining, last_wall=wall, last_mono=mono)


def extend(ledger: BudgetLedger, add_seconds: int, cap_seconds: int):
    if ledger.extend_seconds_used + add_seconds <= cap_seconds:
        new = replace(
            ledger,
            remaining_seconds=ledger.remaining_seconds + add_seconds,
            extend_seconds_used=ledger.extend_seconds_used + add_seconds,
        )
        return new, True
    return ledger, False


def is_expired(ledger: BudgetLedger) -> bool:
    return ledger.remaining_seconds <= 0
