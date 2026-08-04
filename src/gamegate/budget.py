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
    # Only whole seconds are consumed; advance last_mono by exactly that many so
    # the sub-second remainder carries to the next tick. Advancing to `mono`
    # here would discard the fraction every tick, and since the daemon wakes
    # several times per second (HUD polls + accept timeout) that lost fraction
    # compounds into a large undercount (the kid gets far more time than budgeted).
    whole = int(elapsed)
    remaining = max(0, ledger.remaining_seconds - whole)
    return replace(
        ledger,
        remaining_seconds=remaining,
        last_wall=wall,
        last_mono=ledger.last_mono + whole,
    )


def extend(ledger: BudgetLedger, add_seconds: int, cap_seconds: int):
    if ledger.extend_seconds_used + add_seconds <= cap_seconds:
        new = replace(
            ledger,
            remaining_seconds=ledger.remaining_seconds + add_seconds,
            extend_seconds_used=ledger.extend_seconds_used + add_seconds,
        )
        return new, True
    return ledger, False


def adjust(ledger: BudgetLedger, delta_seconds: int, wall: float, mono: float) -> BudgetLedger:
    """Admin add/subtract of remaining time, clamped at zero.

    Unlike extend(), this ignores the extend cap and does NOT touch
    extend_seconds_used — it is an out-of-band administrative change, not a
    child-earned extension. last_mono is refreshed so the next tick() measures
    elapsed from now and doesn't retroactively burn the adjustment.
    """
    remaining = max(0, ledger.remaining_seconds + delta_seconds)
    return replace(ledger, remaining_seconds=remaining, last_wall=wall, last_mono=mono)


def is_expired(ledger: BudgetLedger) -> bool:
    return ledger.remaining_seconds <= 0
