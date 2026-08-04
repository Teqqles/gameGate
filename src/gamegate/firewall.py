"""Browser-agnostic network gate.

Per-browser policies (e.g. Firefox policies.json) leak: the child can install
Chromium, an AppImage, or a user flatpak and bypass them entirely. This module
enforces the gate at the kernel with nftables, keyed to the child's uid, so the
restriction holds regardless of which browser (or any other program) is used.

The daemon (root) calls apply() whenever `mode` changes.
"""

import shutil
import subprocess

TABLE = "gamegate"

# Modes that grant unrestricted egress. "paused" is an admin freeze that keeps
# the child playing (clock stopped) — so, like play, the network stays open.
_OPEN = ("off", "play", "paused")


def build_ruleset(mode: str, kid_uid: int) -> str:
    """Return an nftables ruleset (for `nft -f -`) enforcing `mode` for kid_uid.

    Rules only ever constrain the child's uid; every other user is untouched.
    Loopback is always permitted so local IPC / X / the lock UI keep working.
    """
    lines = [
        f"table inet {TABLE} {{",
        "  chain output {",
        "    type filter hook output priority 0; policy accept;",
        # Never touch traffic from other users.
        f"    meta skuid != {kid_uid} accept",
        # Local traffic (IPC socket, X server, DNS to localhost) always allowed.
        "    oifname \"lo\" accept",
    ]

    if mode in _OPEN:
        lines.append("    accept")
    elif mode == "homework":
        # Edu browsing only: DNS + web. Game/Steam/voice ports are dropped.
        lines.append("    udp dport 53 accept")
        lines.append("    tcp dport 53 accept")
        lines.append("    tcp dport { 80, 443 } accept")
        lines.append("    drop")
    else:
        # locked, outside-hours, budget-used, or anything unknown: no egress.
        lines.append("    drop")

    lines += ["  }", "}"]
    return "\n".join(lines) + "\n"


def apply(mode: str, kid_uid: int) -> bool:
    """Atomically replace the gamegate ruleset for `mode`. Returns True on success.

    No-op (returns False) when nft is unavailable, e.g. a dev host — the daemon
    keeps running so time-tracking still works; the gate is simply not enforced.

    In open modes (play/off) the table is *deleted*, not left as an accept-all
    hook: an installed netfilter output hook is evaluated on every packet, so
    leaving one in place would tax high-packet-rate games for no benefit. No
    table = no hook = zero overhead while the child is playing. apply() only
    runs on mode changes, so this is not a hot path itself.
    """
    if shutil.which("nft") is None:
        return False
    # `add` makes the table exist (idempotent) so the following `delete` always
    # has a target on first run — an atomic teardown that never errors.
    script = f"add table inet {TABLE}\ndelete table inet {TABLE}\n"
    if mode not in _OPEN:
        # Restrictive mode: rebuild the filtering ruleset after the teardown.
        script += build_ruleset(mode, kid_uid)
    try:
        subprocess.run(["nft", "-f", "-"], input=script, text=True, check=True)
        return True
    except subprocess.CalledProcessError:
        return False
