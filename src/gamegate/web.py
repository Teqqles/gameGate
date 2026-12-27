"""Status page for parents, on the home network.

Runs as its own unprivileged service. It shows the status file the daemon
writes. Changes are passed to the daemon together with the parent PIN; the
daemon checks the PIN and decides, so this service holds no power of its own.
"""
import html
import ipaddress
import json
import socket
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

from gamegate import ipc
from gamegate.gate import PAGE_CHOICES, format_time

STATUS = "/run/gamegate/status.json"
PAGE_SOCKET = "/run/gamegate/page.sock"
PORT = 8765
STALE_SECONDS = 30
MAX_BODY = 512

_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
{refresh}<title>{title}</title>
<style>
:root {{ color-scheme: light dark; --bg: #f4f6f5; --ink: #17211d; --soft: #5a6962;
  --track: #d9e0dc; --fill: #1f7a57; --stop: #a8321f; }}
@media (prefers-color-scheme: dark) {{ :root {{ --bg: #121816; --ink: #e8eeeb;
  --soft: #9dada5; --track: #2b3632; --fill: #55b88d; --stop: #f08a75; }} }}
body {{ margin: 0; background: var(--bg); color: var(--ink);
  font: 1.125rem/1.5 system-ui, sans-serif; }}
main {{ max-width: 26rem; margin: 0 auto; padding: 8vh 1.5rem 2rem; }}
h1 {{ margin: 0; font-size: 1.125rem; font-weight: 600; }}
h2 {{ margin: 1.75rem 0 .5rem; font-size: 1rem; font-weight: 400; }}
.left {{ margin: .25rem 0 1.25rem; font-size: clamp(2.75rem, 15vw, 4.25rem);
  font-weight: 700; line-height: 1.1; letter-spacing: -.02em; }}
progress {{ display: block; width: 100%; height: .75rem; border: 0; border-radius: 1rem;
  overflow: hidden; appearance: none; background: var(--track); }}
progress::-webkit-progress-bar {{ background: var(--track); }}
progress::-webkit-progress-value {{ background: var(--fill); }}
progress::-moz-progress-bar {{ background: var(--fill); }}
p {{ margin: .75rem 0; }}
.soft {{ color: var(--soft); }}
.alert {{ color: var(--stop); font-weight: 600; }}
.choices {{ display: flex; gap: .6rem; }}
.button {{ display: block; box-sizing: border-box; width: 100%; padding: .75rem .25rem;
  border: 2px solid var(--stop); border-radius: .6rem; background: none;
  color: var(--stop); font: inherit; font-weight: 600; text-align: center;
  text-decoration: none; cursor: pointer; }}
.button.good {{ border-color: var(--fill); color: var(--fill); }}
.button.sure {{ margin: 1.25rem 0 .75rem; background: var(--stop); color: var(--bg); }}
.button.sure.good {{ background: var(--fill); }}
.button.plain {{ border-color: var(--track); color: var(--ink); }}
label {{ display: block; margin-top: 1.25rem; }}
input {{ box-sizing: border-box; width: 100%; margin-top: .35rem; padding: .7rem;
  border: 2px solid var(--soft); border-radius: .6rem; background: none;
  color: var(--ink); font: inherit; letter-spacing: .2em; }}
.button:focus-visible, input:focus-visible {{ outline: 3px solid var(--ink);
  outline-offset: 3px; }}
</style>
</head>
<body><main>
{body}
</main></body>
</html>
"""
_REFRESH = '<meta http-equiv="refresh" content="15">\n'


def _page(title, body, refresh=True):
    return _PAGE.format(title=title, body=body, refresh=_REFRESH if refresh else "")


def _is_current(status, now):
    return status is not None and abs(now - status["updated"]) <= STALE_SECONDS


def _minutes(seconds):
    count = max(1, round(seconds / 60))
    return f"{count} minute" + ("" if count == 1 else "s")


def _row(heading, action, sign, spoken, good=False):
    links = "".join(
        f'<a class="button{" good" if good else ""}" href="/{action}/{m}" '
        f'aria-label="{spoken.format(m)}">{sign}{m} min</a>'
        for m in PAGE_CHOICES[action])
    return f'<h2>{heading}</h2>\n<div class="choices">{links}</div>'


def _controls(status):
    if not status["pin_set"]:
        return ('<p class="soft">To make changes from this page, first set a PIN on the '
                "PC: <code>sudo gamegate-admin set-pin</code></p>")
    rows = []
    if status["pin_failures"]:
        times = "time" if status["pin_failures"] == 1 else "times"
        rows.append(f'<p class="alert">Wrong PIN entered {status["pin_failures"]} {times} '
                    "since it was last entered correctly</p>")
    if status["back_left"] and not status["ban_left"]:
        rows.append(_row("Open the computer for", "add", "", "Open for {} minutes", good=True))
    elif not status["ban_left"]:
        rows.append(_row("Add time today", "add", "+", "Add {} minutes today", good=True))
        rows.append(_row("Remove time today", "remove", "\u2212", "Remove {} minutes today"))
    rows.append(_row("Add suspension time", "suspend", "+", "Add {} minutes of suspension"))
    return "\n".join(rows)


def render(status, now):
    """Build the page. `status` is None when the daemon's file is unreadable."""
    if not _is_current(status, now):
        return _page("Game time: no information", (
            "<h1>Game time</h1>\n<p class=\"left\">No update</p>\n"
            "<p>The time limit service is not reporting, so the limit may not be "
            "working. On the PC, run: <code>systemctl status gamegate</code></p>"))
    name = html.escape(status["name"])
    if status["back_left"] > 0:
        left = format_time(status["back_left"])
        word, heading = (("Suspended", f"{name} is suspended") if status["ban_left"] else
                         ("Closed", f"Outside {name}\u2019s computer hours"))
        return _page(f"{word} {left} - {name}", (
            f"<h1>{heading}</h1>\n<p class=\"left\">{left}</p>\n"
            f"<p>until {name} can log in and play again</p>\n"
            f"<p class=\"soft\">{html.escape(status['back_at'])}</p>\n"
            f"{_controls(status)}"))
    left = format_time(status["left"])
    total = status["allowance"] + status["bonus"]
    lines = [
        f"<h1>{name}’s game time</h1>",
        f"<p class=\"left\">{left} left</p>",
        f"<progress aria-label=\"Time used today\" max=\"{max(total, 1)}\" "
        f"value=\"{status['used']:.0f}\"></progress>",
        f"<p>{format_time(status['used'])} used of {format_time(max(total, 0))} today</p>",
    ]
    if status["playing"]:
        lines.append(f"<p>Playing now: {html.escape(', '.join(status['playing']))}</p>")
    else:
        lines.append("<p>Not playing right now</p>")
    if status["bonus"]:
        verb = "added" if status["bonus"] > 0 else "removed"
        lines.append(f"<p class=\"soft\">Includes {format_time(abs(status['bonus']))} "
                     f"{verb} by a parent today</p>")
    if status["closes"]:
        lines.append(f"<p class=\"soft\">Computer closes at {status['closes']}</p>")
    lines.append(f"<p class=\"soft\">Refills at {status['day_start_hour']:02d}:00</p>")
    lines.append(_controls(status))
    return _page(f"{left} left - {name}", "\n".join(lines))


def _describe(action, minutes, status):
    """Return (question, what will happen, button text)."""
    name = html.escape(status["name"])
    if action == "add":
        left = f"{name} will have {format_time(status['left'] + minutes * 60)} left today."
        if status["back_left"] and not status["ban_left"]:
            return (f"Open the computer for {minutes} minutes?",
                    f"{name} can log in until then. This also adds {minutes} minutes of game "
                    f"time: {left}", f"Open for {minutes} minutes")
        closes = f" The computer still closes at {status['closes']}." if status["closes"] else ""
        return (f"Add {minutes} minutes for {name} today?", left + closes,
                f"Add {minutes} minutes")
    if action == "remove":
        left = max(0, status["left"] - minutes * 60)
        effect = (f"{name} will have {format_time(left)} left today." if left else
                  f"{name} will have no time left today. Any open game will close, "
                  "and unsaved progress may be lost.")
        return f"Remove {minutes} minutes from {name} today?", effect, f"Remove {minutes} minutes"
    if status["ban_left"] > 0:
        return (f"Add {minutes} minutes to the suspension?",
                f"{name} is already suspended for {format_time(status['ban_left'])}. "
                "This makes it longer.", f"Add {minutes} minutes")
    return (f"Suspend {name} for {minutes} minutes?",
            f"If logged in, {name} gets a 1 minute warning, then is logged out. "
            "Unsaved work will be lost.", f"Suspend for {minutes} minutes")


def render_confirm(action, minutes, status, now, error=""):
    if not _is_current(status, now) or not status["pin_set"]:
        return render(status, now)
    question, effect, button = _describe(action, minutes, status)
    good = " good" if action == "add" else ""
    if not error and status["pin_wait"] > 0:
        error = f"Too many wrong PINs. Try again in {_minutes(status['pin_wait'])}."
    alert = f'<p class="alert" role="alert">{html.escape(error)}</p>\n' if error else ""
    return _page(question, (
        f"<h1>{question}</h1>\n<p>{effect}</p>\n{alert}"
        f"<form method=\"post\" action=\"/{action}/{minutes}\">"
        "<label>Parent PIN<input type=\"password\" name=\"pin\" inputmode=\"numeric\" "
        "autocomplete=\"off\" maxlength=\"64\" required autofocus></label>"
        f"<button class=\"button sure{good}\">{button}</button></form>\n"
        "<a class=\"button plain\" href=\"/\">Cancel</a>"), refresh=False)


def explain(reply):
    """Say why the daemon refused."""
    if reply["result"] == "wrong_pin" and not reply["wait"]:
        tries = reply["tries"]
        return f"Wrong PIN. {tries} {'try' if tries == 1 else 'tries'} left before a wait."
    if reply["result"] in ("wrong_pin", "locked"):
        lead = "Wrong PIN." if reply["result"] == "wrong_pin" else "Too many wrong PINs."
        return f"{lead} Try again in {_minutes(reply['wait'])}."
    return "The change was not made."


def read_status(path=STATUS):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def request_change(action, minutes, pin, path=PAGE_SOCKET):
    """Ask the daemon to make a change. Returns its reply, or None if it is down."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(5)
            s.connect(path)
            s.sendall(ipc.encode({"action": action, "minutes": minutes, "pin": pin}))
            return ipc.decode(s.recv(1024))
    except (OSError, ValueError):
        return None


def is_from_our_page(origin, host):
    """Reject requests that another website makes through a parent's browser."""
    if not host or origin != f"http://{host}":
        return False
    name = host.rsplit(":", 1)[0].lower()
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        # A public name could be pointed at this PC; a home one cannot.
        return "." not in name or name.endswith((".local", ".lan", ".home.arpa"))


_CHANGES = {f"/{action}/{m}": (action, m)
            for action, choices in PAGE_CHOICES.items() for m in choices}


class Handler(BaseHTTPRequestHandler):
    timeout = 10
    server_version = "GameGate"
    sys_version = ""
    change = staticmethod(request_change)
    status = staticmethod(read_status)

    def _send(self, code, page):
        page = page.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(page)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; style-src 'unsafe-inline'; "
                         "form-action 'self'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(page)

    def do_GET(self):
        if self.path == "/":
            self._send(200, render(self.status(), time.time()))
        elif self.path in _CHANGES:
            self._send(200, render_confirm(*_CHANGES[self.path], self.status(), time.time()))
        else:
            self.send_error(404)

    def _read_pin(self):
        length = self.headers.get("Content-Length", "")
        if not length.isdecimal() or int(length) > MAX_BODY:
            return None
        form = parse_qs(self.rfile.read(int(length)).decode("utf-8", "replace"))
        return form.get("pin", [""])[0].strip()

    def do_POST(self):
        if self.path not in _CHANGES:
            self.send_error(404)
            return
        if not is_from_our_page(self.headers.get("Origin"), self.headers.get("Host")):
            self.send_error(403)
            return
        pin = self._read_pin()
        if pin is None:
            self.send_error(400)
            return
        action, minutes = _CHANGES[self.path]
        reply = self.change(action, minutes, pin)
        if reply is None:
            self.send_error(503, "The time limit service did not answer")
            return
        print(f"{action} {minutes}m from {self.client_address[0]}: {reply['result']}",
              flush=True)
        if reply["result"] == "ok":
            # Back to the status page, so reloading does not repeat the change.
            self.send_response(303)
            self.send_header("Location", "/")
            self.send_header("Content-Length", "0")
            self.end_headers()
        else:
            self._send(403, render_confirm(action, minutes, self.status(), time.time(),
                                           explain(reply)))

    def log_message(self, *args):
        pass


def main():
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    server.daemon_threads = True
    server.serve_forever()


if __name__ == "__main__":
    main()
