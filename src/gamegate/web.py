"""Read-only status page for parents, on the home network.

Runs as its own unprivileged service. It only reads the status file the daemon
writes, so nothing sent to this page can change the limit.
"""
import html
import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from gamegate.gate import format_time

STATUS = "/run/gamegate/status.json"
PORT = 8765
STALE_SECONDS = 30

_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="refresh" content="15">
<title>{title}</title>
<style>
:root {{ color-scheme: light dark; --bg: #f4f6f5; --ink: #17211d; --soft: #5a6962;
  --track: #d9e0dc; --fill: #1f7a57; }}
@media (prefers-color-scheme: dark) {{ :root {{ --bg: #121816; --ink: #e8eeeb;
  --soft: #9dada5; --track: #2b3632; --fill: #55b88d; }} }}
body {{ margin: 0; background: var(--bg); color: var(--ink);
  font: 1.125rem/1.5 system-ui, sans-serif; }}
main {{ max-width: 26rem; margin: 0 auto; padding: 12vh 1.5rem 2rem; }}
h1 {{ margin: 0; font-size: 1.125rem; font-weight: 600; }}
.left {{ margin: .25rem 0 1.25rem; font-size: clamp(2.75rem, 15vw, 4.25rem);
  font-weight: 700; line-height: 1.1; letter-spacing: -.02em; }}
progress {{ display: block; width: 100%; height: .75rem; border: 0; border-radius: 1rem;
  overflow: hidden; appearance: none; background: var(--track); }}
progress::-webkit-progress-bar {{ background: var(--track); }}
progress::-webkit-progress-value {{ background: var(--fill); }}
progress::-moz-progress-bar {{ background: var(--fill); }}
p {{ margin: .75rem 0; }}
.soft {{ color: var(--soft); }}
</style>
</head>
<body><main>
{body}
</main></body>
</html>
"""


def render(status, now):
    """Build the page. `status` is None when the daemon's file is unreadable."""
    if status is None or abs(now - status["updated"]) > STALE_SECONDS:
        return _PAGE.format(title="Game time: no information", body=(
            "<h1>Game time</h1>\n<p class=\"left\">No update</p>\n"
            "<p>The time limit service is not reporting, so the limit may not be "
            "working. On the PC, run: <code>systemctl status gamegate</code></p>"))
    name = html.escape(status["name"])
    if status["ban_left"] > 0:
        left = format_time(status["ban_left"])
        return _PAGE.format(title=f"Suspended {left} - {name}", body=(
            f"<h1>{name} is suspended</h1>\n<p class=\"left\">{left}</p>\n"
            f"<p>until {name} can log in and play again</p>\n"
            f"<p class=\"soft\">Ends {html.escape(status['ban_ends'])}</p>"))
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
    lines.append(f"<p class=\"soft\">Refills at {status['day_start_hour']:02d}:00</p>")
    return _PAGE.format(title=f"{left} left - {name}", body="\n".join(lines))


def read_status(path=STATUS):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


class Handler(BaseHTTPRequestHandler):
    timeout = 10
    server_version = "GameGate"
    sys_version = ""

    def do_GET(self):
        if self.path != "/":
            self.send_error(404)
            return
        page = render(read_status(), time.time()).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(page)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; style-src 'unsafe-inline'")
        self.end_headers()
        self.wfile.write(page)

    def log_message(self, *args):
        pass


def main():
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    server.daemon_threads = True
    server.serve_forever()


if __name__ == "__main__":
    main()
