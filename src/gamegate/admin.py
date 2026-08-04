"""Admin CLI for GameGate — root only.

Talks to the daemon's admin socket (root:root 0600). Because that socket is
only openable by root, this must be run via sudo; there is no in-band password.
This is intentionally separate from the parent PIN (which the child can see).

Usage (as root / via sudo):
    gamegate-admin status
    gamegate-admin grant 30      # add 30 minutes of play now
    gamegate-admin revoke 15     # remove 15 minutes
    gamegate-admin lock          # force quiz screen, keep remaining time
    gamegate-admin reset         # wipe budget; fresh window on next quiz
    gamegate-admin pause         # freeze countdown, child keeps playing
    gamegate-admin resume        # restart the countdown
    gamegate-admin skill-reset [maths|english|both]   # reset adaptive difficulty
    gamegate-admin set-pin       # set a new parent PIN (prompts, no restart)

`status` reports age, band, and the per-subject adaptive skill offset + tier.
"""

import getpass
import socket
import sys

from gamegate import ipc

ADMIN_SOCK = "/run/gamegate-admin.sock"

_NEEDS_MINUTES = ("grant", "revoke")
_ACTIONS = ("status", "grant", "revoke", "lock", "reset", "pause", "resume",
            "skill-reset", "set-pin")
_SUBJECTS = ("maths", "english", "both")


def _send(action, minutes=0, pin="", subject="", sock_path=ADMIN_SOCK):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        s.connect(sock_path)
        s.sendall(ipc.encode(ipc.req_admin(action, minutes, pin, subject)))
        return ipc.decode(s.recv(4096))
    finally:
        s.close()


def _prompt_pin():
    """Read a new PIN twice from the terminal, never via argv (which shows in
    ps and shell history). Returns the PIN or None on mismatch/empty."""
    p1 = getpass.getpass("New parent PIN: ")
    if not p1:
        print("empty PIN — aborted", file=sys.stderr)
        return None
    p2 = getpass.getpass("Confirm PIN: ")
    if p1 != p2:
        print("PINs did not match — aborted", file=sys.stderr)
        return None
    return p1


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in _ACTIONS:
        print(f"usage: gamegate-admin {{{'|'.join(_ACTIONS)}}} [minutes]", file=sys.stderr)
        return 2
    action = argv[0]
    minutes = 0
    pin = ""
    subject = ""
    if action in _NEEDS_MINUTES:
        if len(argv) < 2 or not argv[1].lstrip("-").isdigit():
            print(f"'{action}' needs a positive integer minutes argument", file=sys.stderr)
            return 2
        minutes = abs(int(argv[1]))
    elif action == "skill-reset":
        subject = argv[1] if len(argv) > 1 else "both"
        if subject not in _SUBJECTS:
            print(f"skill-reset subject must be one of {{{'|'.join(_SUBJECTS)}}}", file=sys.stderr)
            return 2
    elif action == "set-pin":
        pin = _prompt_pin()
        if pin is None:
            return 2
    try:
        resp = _send(action, minutes, pin, subject)
    except PermissionError:
        print("permission denied: run via sudo (admin socket is root-only)", file=sys.stderr)
        return 1
    except (FileNotFoundError, ConnectionRefusedError):
        print("cannot reach gamegate daemon (is the service running?)", file=sys.stderr)
        return 1
    print(resp.get("message", resp))
    return 0 if resp.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
