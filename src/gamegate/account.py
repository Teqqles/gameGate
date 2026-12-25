"""Block or allow the child's logins, and end their session.

Uses the account's own expiry date, which the login screen, terminals and SSH
all check. It is stored on disk, so a suspension holds across a restart even
before this service has started.
"""
import logging
import subprocess

log = logging.getLogger("gamegate")

EXPIRED = "1"  # 2 January 1970; also how we recognise a block as ours


def _expiry(user, shadow):
    with open(shadow, encoding="utf-8") as f:
        for line in f:
            fields = line.rstrip("\n").split(":")
            if fields[0] == user:
                return fields[7]
    raise LookupError(f"{user} is not in {shadow}")


def _run(*command):
    subprocess.run(command, check=True, capture_output=True, timeout=10)


def _forget_failed_logins(user, run):
    """Wrong passwords tried while suspended must not delay the first real login."""
    try:
        run("faillock", "--user", user, "--reset")
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("could not clear failed logins for %s: %s", user, e)


def set_login_blocked(user, blocked, shadow="/etc/shadow", run=_run):
    """Returns True once the account is in the wanted state."""
    try:
        if blocked == (_expiry(user, shadow) == EXPIRED):
            return True
        run("chage", "-E", EXPIRED if blocked else "-1", user)
        log.info("logins %s for %s", "blocked" if blocked else "allowed", user)
        if not blocked:
            _forget_failed_logins(user, run)
        return True
    except (OSError, LookupError, subprocess.SubprocessError) as e:
        log.error("could not %s logins for %s: %s",
                  "block" if blocked else "allow", user, e)
        return False


def end_session(user, force, run=_run):
    command = (("loginctl", "kill-user", "--signal=KILL", user) if force
               else ("loginctl", "terminate-user", user))
    try:
        run(*command)
        log.info("ended session of %s%s", user, " (forced)" if force else "")
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("could not end session of %s: %s", user, e)
