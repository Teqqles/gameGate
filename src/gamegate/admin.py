"""Parent's command line. Needs sudo: only root can open the daemon's socket."""
import getpass
import re
import socket
import sys

from gamegate import ipc
from gamegate.pin import MIN_LENGTH, save_pin

ADMIN_SOCKET = "/run/gamegate-admin.sock"
USAGE = """usage: sudo gamegate-admin <command>
  status        time left today, and what is being played
  grant 30      add 30 minutes, today only
  revoke 15     remove 15 minutes, today only
  reset         give today's full allowance back
  ban 3h        suspend: log out and block logins for 3 hours (or 2d for 2 days)
  unban         end a suspension now
  set-pin       set the PIN for making changes on the status page"""
MAX_BAN_MINUTES = 365 * 24 * 60


def parse(argv):
    """Return (action, minutes), or None if the command is not valid."""
    if len(argv) == 1 and argv[0] in ("status", "reset", "unban", "set-pin"):
        return argv[0], 0
    if len(argv) == 2 and argv[0] in ("grant", "revoke") and argv[1].isdecimal():
        return argv[0], int(argv[1])
    if len(argv) == 2 and argv[0] == "ban":
        length = re.fullmatch(r"([0-9]{1,4})([hd])", argv[1])
        minutes = int(length[1]) * (60 if length[2] == "h" else 24 * 60) if length else 0
        if 0 < minutes <= MAX_BAN_MINUTES:
            return "ban", minutes
    return None


def send(action, minutes, path=ADMIN_SOCKET):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(10)
        s.connect(path)
        s.sendall(ipc.encode({"action": action, "minutes": minutes}))
        return ipc.decode(s.recv(4096))


def choose_pin(ask=getpass.getpass):
    """Ask for a new PIN twice. Returns (pin, None) or (None, what was wrong)."""
    pin = ask("New parent PIN (6 or more digits is best): ").strip()
    if len(pin) < MIN_LENGTH:
        return None, f"too short: use at least {MIN_LENGTH} characters"
    if ask("Same PIN again: ").strip() != pin:
        return None, "the two PINs did not match"
    return pin, None


def set_pin():
    pin, problem = choose_pin()
    if problem:
        print(f"PIN not changed: {problem}", file=sys.stderr)
        return 1
    try:
        save_pin(pin)
    except PermissionError:
        print("permission denied: use sudo", file=sys.stderr)
        return 1
    print("PIN set")
    try:
        send("clear-pin-lock", 0)
    except (OSError, ValueError):
        pass  # the service is not running, so there is no lock to clear
    return 0


def main():
    command = parse(sys.argv[1:])
    if command is None:
        print(USAGE, file=sys.stderr)
        return 2
    if command[0] == "set-pin":
        return set_pin()
    try:
        resp = send(*command)
    except PermissionError:
        print("permission denied: use sudo", file=sys.stderr)
        return 1
    except (OSError, ValueError) as e:
        print(f"cannot reach the gamegate service: {e}", file=sys.stderr)
        return 1
    print(resp["message"])
    return 0 if resp["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
