import socket
import sys
import random
from datetime import date
from pathlib import Path

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib

from gamegate.config import load_config
from gamegate.age import compute_age, difficulty_tier
from gamegate.quiz.engine import QuizSession
from gamegate import ipc
from gamegate.ui.screens import build_quiz_screen, build_hud, build_timesup_screen


class GameGateApp(Gtk.Application):
    def __init__(self, sock_path="/run/gamegate.sock"):
        super().__init__(application_id="dev.tutor.gamegate")
        self.sock_path = sock_path
        self.window = None
        self.current_screen = None
        self.hud_widget = None
        self.config = None
        self.tier = None
        self.rng = random.Random()

    def _send(self, msg):
        """Send IPC message and return response dict."""
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            sock.connect(self.sock_path)
            sock.sendall(ipc.encode(msg))
            line = sock.recv(4096)
            return ipc.decode(line)
        finally:
            sock.close()

    def do_activate(self):
        """GTK activation handler - called on startup."""
        if self.window:
            self.window.present()
            return

        # Load config
        config_path = Path.home() / ".config" / "gamegate" / "config.toml"
        self.config = load_config(str(config_path))

        # Compute difficulty tier
        age = compute_age(self.config.birth_year, date.today())
        self.tier = difficulty_tier(age)

        # Check daemon status
        try:
            status = self._send(ipc.req_status())
        except Exception as e:
            print(f"Failed to connect to daemon: {e}", file=sys.stderr)
            sys.exit(1)

        # If mode is "off", exit immediately
        if status.get("mode") == "off":
            sys.exit(0)

        # Create window
        self.window = Gtk.ApplicationWindow(application=self)
        self.window.set_title("GameGate")
        self.window.set_decorated(False)
        self.window.fullscreen()
        self.window.set_keep_above(True)

        # Block close attempts
        self.window.connect("delete-event", lambda w, e: True)

        # Determine initial screen
        if status.get("mode") == "locked":
            self._show_quiz_screen("open")
        else:
            self._show_hud()
            # Start polling
            GLib.timeout_add_seconds(1, self._poll_status)

        self.window.show_all()

    def _show_quiz_screen(self, kind):
        """Show quiz screen for 'open' or 'extend'."""
        session = QuizSession(
            tier=self.tier,
            region=self.config.english_region,
            accept_both=self.config.accept_both,
            rng=self.rng,
            needed=5
        )

        def on_pass():
            try:
                resp = self._send(ipc.req_quiz_pass(kind))
                if resp.get("ok"):
                    self._show_hud()
                    GLib.timeout_add_seconds(1, self._poll_status)
                else:
                    print(f"Quiz pass rejected: {resp.get('message')}", file=sys.stderr)
            except Exception as e:
                print(f"Failed to send quiz_pass: {e}", file=sys.stderr)

        screen = build_quiz_screen(session, on_pass)
        self._switch_screen(screen)

    def _show_hud(self):
        """Show the HUD overlay."""
        self.window.unfullscreen()
        self.window.resize(200, 80)
        self.window.set_decorated(False)
        self.window.set_keep_above(True)

        def get_remaining():
            try:
                status = self._send(ipc.req_status())
                rem = status.get("remaining_seconds", 0)
                mins = rem // 60
                secs = rem % 60
                return f"{mins}:{secs:02d}"
            except Exception:
                return "??:??"

        self.hud_widget = build_hud(get_remaining)
        self._switch_screen(self.hud_widget)

    def _show_timesup_screen(self):
        """Show time's up screen."""
        self.window.fullscreen()

        def on_extend():
            self._show_quiz_screen("extend")

        def on_pin(pin):
            try:
                resp = self._send(ipc.req_pin(pin))
                if resp.get("ok"):
                    self._show_hud()
                    GLib.timeout_add_seconds(1, self._poll_status)
                else:
                    # Update feedback
                    if hasattr(self.current_screen, "pin_feedback"):
                        self.current_screen.pin_feedback.set_markup(
                            f'<span color="red">{resp.get("message", "Invalid PIN")}</span>'
                        )
            except Exception as e:
                print(f"Failed to send PIN: {e}", file=sys.stderr)

        screen = build_timesup_screen(on_extend, on_pin)
        self._switch_screen(screen)

    def _switch_screen(self, new_screen):
        """Replace current screen with new widget."""
        if self.current_screen:
            self.window.remove(self.current_screen)
        self.current_screen = new_screen
        self.window.add(self.current_screen)
        self.window.show_all()

    def _poll_status(self):
        """Poll daemon status and update UI. Returns True to continue polling."""
        try:
            status = self._send(ipc.req_status())
            mode = status.get("mode")

            if mode == "locked":
                # Switch to time's up screen
                self._show_timesup_screen()
                return False  # Stop polling

            # Update HUD if visible
            if self.hud_widget and hasattr(self.hud_widget, "update"):
                self.hud_widget.update()

            return True  # Continue polling
        except Exception as e:
            print(f"Poll failed: {e}", file=sys.stderr)
            return True  # Keep trying


def main():
    app = GameGateApp()
    app.run(sys.argv)


if __name__ == "__main__":
    main()
