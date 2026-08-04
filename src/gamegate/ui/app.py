import os
import socket
import subprocess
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
from gamegate.ui.screens import (
    build_quiz_screen, build_hud, build_timesup_screen,
    WARN_SECONDS, URGENT_SECONDS,
)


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
        # Track which low-time notifications have already fired for the current
        # play session so each shows exactly once (not every poll).
        self._notified = set()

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

    def _try_pin(self, pin):
        """Submit a parent PIN. On success unlock to homework mode and show the
        HUD; on failure return a message for the caller to display."""
        try:
            resp = self._send(ipc.req_pin(pin))
        except Exception as e:
            print(f"Failed to send PIN: {e}", file=sys.stderr)
            return "Could not reach the gate service."
        if resp.get("ok"):
            self._show_hud()
            GLib.timeout_add_seconds(1, self._poll_status)
            return None
        return resp.get("message", "Invalid PIN")

    def _shutdown(self):
        """Power the machine off. Falls back through common tools so it works
        regardless of whether the session has systemd-logind seat rights."""
        for cmd in (["systemctl", "poweroff"],
                    ["shutdown", "-h", "now"],
                    ["poweroff"]):
            try:
                subprocess.Popen(cmd)
                return
            except FileNotFoundError:
                continue
        print("No shutdown command available", file=sys.stderr)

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

    def _demote_game(self):
        """Best-effort: ask KWin to un-fullscreen + minimize every other window
        so our lock can actually come to the front. On Wayland a fullscreen game
        holds the compositor's fullscreen surface and GTK keep-above/present are
        merely hints KWin ignores — the only thing that reliably yields the
        surface is KWin itself dropping the window out of fullscreen.

        The root daemon has no Wayland/session access, so this MUST run here in
        the kid's session. It's best-effort by design (KWin scripting API can
        change, may miss windows); notify-send remains the guaranteed signal and
        killing the game is the guaranteed cover if this proves unreliable.

        We run a throwaway KWin script via D-Bus: for EVERY client that isn't our
        own lock window, clear fullscreen and minimize it — games, browsers,
        file managers, anything. Our own window is identified by PID (this
        process), which is robust; a caption check ('GameGate') is kept only as a
        belt-and-braces fallback in case KWin can't read the pid for a client."""
        script = (
            "var mine = %d;"
            "workspace.windowList().forEach(function(w){"
            "  if (w.pid === mine) return;"
            "  if (w.caption && w.caption.indexOf('GameGate') === 0) return;"
            "  if (w.fullScreen) w.fullScreen = false;"
            "  w.minimized = true;"
            "});"
        ) % os.getpid()
        # KWin 6 (Plasma 6 on CachyOS) uses org.kde.KWin /Scripting loadScript
        # from a file path; feed the script on stdin via /dev/stdin so we don't
        # litter the disk. Fire-and-forget — never block the UI on it.
        try:
            subprocess.Popen(
                ["bash", "-c",
                 "q=$(command -v qdbus6 || command -v qdbus) || exit 0; "
                 "f=$(mktemp); cat >\"$f\"; "
                 "id=$(\"$q\" org.kde.KWin /Scripting "
                 "org.kde.kwin.Scripting.loadScript \"$f\" gamegate-demote); "
                 "\"$q\" org.kde.KWin /Scripting/Script$id "
                 "org.kde.kwin.Script.run; "
                 "\"$q\" org.kde.KWin /Scripting/Script$id "
                 "org.kde.kwin.Script.stop; rm -f \"$f\""],
                stdin=subprocess.PIPE,
            ).communicate(script.encode(), timeout=2)
        except Exception as e:
            print(f"KWin demote failed (best-effort): {e}", file=sys.stderr)

    def _raise_lock(self):
        """Bring the lock window to the front, fullscreen and above the running
        game. Called whenever a locking screen (quiz / time's-up) is shown — a
        fullscreen game otherwise stays in front and the child never sees the
        lock. First demote the game via KWin (the reliable part on Wayland),
        then keep-above + stick + present our own window."""
        self._demote_game()
        self.window.set_keep_above(True)
        self.window.stick()
        self.window.fullscreen()
        self.window.show_all()
        self.window.present()

    def _show_quiz_screen(self, kind):
        """Show quiz screen for 'open' or 'extend'."""
        self._raise_lock()
        # Pull adaptive per-subject tiers from the daemon; fall back to the age
        # baseline if the daemon doesn't supply them (older daemon / no data).
        maths_tier, english_tier = self.tier, self.tier
        try:
            st = self._send(ipc.req_status())
            maths_tier = st.get("maths_tier") or self.tier
            english_tier = st.get("english_tier") or self.tier
        except Exception:
            pass
        session = QuizSession(
            tier=maths_tier,
            english_tier=english_tier,
            region=self.config.english_region,
            accept_both=self.config.accept_both,
            rng=self.rng,
            needed=5
        )

        def on_pass():
            """Return None on success (screen switches to HUD), or a message
            string when the daemon refuses to grant time (e.g. outside allowed
            hours) so the child sees why instead of looping on more questions.

            Also reports this quiz's per-subject performance so the daemon can
            adapt difficulty over time."""
            try:
                resp = self._send(ipc.req_quiz_pass(
                    kind, attempts=session.attempts, correct=session.correct))
                if resp.get("ok"):
                    self._show_hud()
                    GLib.timeout_add_seconds(1, self._poll_status)
                    return None
                msg = resp.get("message", "Not available right now.")
                return f"Quiz complete, but no game time now:\n{msg}"
            except Exception as e:
                print(f"Failed to send quiz_pass: {e}", file=sys.stderr)
                return "Could not reach the gate service. Try again."

        screen = build_quiz_screen(
            session, on_pass, on_pin=self._try_pin, on_shutdown=self._shutdown
        )
        self._switch_screen(screen)

    def _notify(self, title, body, urgency="normal"):
        """Fire a desktop notification. KDE renders these over Xwayland games
        (Steam, Minecraft, Roblox-via-Sober all run on Xwayland), including
        exclusive fullscreen — unlike a raised window, which a fullscreen game
        can still cover. Silently no-ops if notify-send is absent."""
        try:
            subprocess.Popen(
                ["notify-send", "-a", "GameGate", "-u", urgency, title, body]
            )
        except FileNotFoundError:
            pass

    def _show_hud(self):
        """Show the HUD overlay."""
        self.window.unfullscreen()
        self.window.resize(200, 80)
        self.window.set_decorated(False)
        self.window.set_keep_above(True)
        # Fresh play session: allow the low-time notifications to fire again.
        self._notified.clear()

        def get_seconds():
            try:
                status = self._send(ipc.req_status())
                return status.get("remaining_seconds", 0)
            except Exception:
                return None

        def get_status():
            # (mode, reason) for the HUD so it can explain a frozen clock.
            try:
                status = self._send(ipc.req_status())
                return status.get("mode"), status.get("reason", "")
            except Exception:
                return None, ""

        def on_warn(secs):
            # Surface the HUD over the game (works for borderless/windowed).
            self.window.set_keep_above(True)
            self.window.present()
            # Plus a desktop notification at each threshold, once each, so a
            # child in exclusive fullscreen still gets a gentle heads-up rather
            # than a sudden lock. Fire on threshold crossing only.
            if secs <= URGENT_SECONDS and "urgent" not in self._notified:
                self._notified.add("urgent")
                self._notify("1 minute left", "Time to find a save point!", "critical")
            elif secs <= WARN_SECONDS and "warn" not in self._notified:
                self._notified.add("warn")
                mins = max(1, secs // 60)
                self._notify(f"{mins} minutes left", "Game time is running low.")

        self.hud_widget = build_hud(get_seconds, on_warn=on_warn, get_status=get_status)
        self._switch_screen(self.hud_widget)

    def _show_timesup_screen(self):
        """Show time's up screen."""
        self._raise_lock()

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

        screen = build_timesup_screen(on_extend, on_pin, on_shutdown=self._shutdown)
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
