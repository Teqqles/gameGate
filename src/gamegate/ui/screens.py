import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk

WATERMARK = "GameGate"


def _add_watermark(box):
    """Prepend the GameGate brand watermark to a lock-screen box."""
    mark = Gtk.Label()
    mark.set_markup(
        f'<span size="xx-large" weight="bold" alpha="45%">{WATERMARK}</span>'
    )
    mark.set_halign(Gtk.Align.CENTER)
    box.pack_start(mark, False, False, 0)


def build_quiz_screen(session, on_pass, on_pin=None, on_shutdown=None):
    """Build the quiz screen widget.

    Args:
        session: QuizSession instance
        on_pass: callback() invoked when quiz is complete. May return a string:
            a non-empty message means the grant was refused (e.g. outside
            allowed hours) and is shown to the child instead of unlocking.
        on_pin: optional callback(pin_str) for a parent override from the quiz
            screen. Should return a message string on failure, falsy on success.
        on_shutdown: optional callback() to power the machine off.

    Returns:
        GTK widget for the quiz screen
    """
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20)
    box.set_halign(Gtk.Align.CENTER)
    box.set_valign(Gtk.Align.CENTER)

    _add_watermark(box)

    # Title
    title = Gtk.Label(label="Complete the quiz to continue")
    title.set_markup('<span size="x-large" weight="bold">Complete the quiz to continue</span>')
    box.pack_start(title, False, False, 0)

    # Progress label
    progress_label = Gtk.Label()
    box.pack_start(progress_label, False, False, 0)

    # Question label
    question_label = Gtk.Label()
    question_label.set_markup('<span size="large"></span>')
    box.pack_start(question_label, False, False, 0)

    # Answer entry
    entry = Gtk.Entry()
    entry.set_width_chars(20)
    box.pack_start(entry, False, False, 0)

    # Feedback label
    feedback = Gtk.Label()
    box.pack_start(feedback, False, False, 0)

    # Submit button
    submit = Gtk.Button(label="Submit")
    box.pack_start(submit, False, False, 0)

    def update_display():
        q = session.current()
        progress_label.set_text(f"Progress: {session.passed}/{session.needed}")
        question_label.set_markup(f'<span size="large">{q.prompt}</span>')
        entry.set_text("")
        feedback.set_text("")
        entry.grab_focus()

    def on_submit(_button):
        # Guard: once complete, don't keep grading (prevents passed > needed).
        if session.is_complete():
            return
        given = entry.get_text()
        ok = session.answer(given)
        if ok:
            feedback.set_markup('<span color="green">Correct!</span>')
            if session.is_complete():
                # Quiz done — ask the daemon to grant time. It may refuse
                # (outside allowed hours / budget spent); surface that instead
                # of silently looping on more questions.
                msg = on_pass()
                if msg:
                    progress_label.set_text(f"Done: {session.passed}/{session.needed}")
                    question_label.set_markup(
                        f'<span size="large" color="orange">{msg}</span>'
                    )
                    entry.set_sensitive(False)
                    submit.set_sensitive(False)
                    feedback.set_text("")
                return
        else:
            feedback.set_markup('<span color="red">Wrong. Try again.</span>')
        update_display()

    def on_entry_activate(_entry):
        on_submit(submit)

    submit.connect("clicked", on_submit)
    entry.connect("activate", on_entry_activate)

    # --- parent override + shutdown, always reachable from the lock screen ---
    _attach_parent_controls(box, on_pin, on_shutdown)

    update_display()
    return box


def _attach_parent_controls(box, on_pin, on_shutdown):
    """Add a parent-PIN row and a shutdown button to a lock-screen box.

    Present on every locking screen so the machine is never a dead end: a
    parent can always override, and anyone can always power off cleanly.
    """
    sep = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
    box.pack_start(sep, False, False, 10)

    if on_pin is not None:
        pin_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        pin_box.set_halign(Gtk.Align.CENTER)
        pin_box.pack_start(Gtk.Label(label="Parent PIN:"), False, False, 0)

        pin_entry = Gtk.Entry()
        pin_entry.set_visibility(False)
        pin_entry.set_width_chars(10)
        pin_box.pack_start(pin_entry, False, False, 0)

        pin_btn = Gtk.Button(label="Unlock")
        pin_box.pack_start(pin_btn, False, False, 0)
        box.pack_start(pin_box, False, False, 0)

        pin_feedback = Gtk.Label()
        box.pack_start(pin_feedback, False, False, 0)

        def submit_pin(_w):
            pin = pin_entry.get_text()
            if not pin:
                return
            msg = on_pin(pin)
            pin_entry.set_text("")
            if msg:
                pin_feedback.set_markup(f'<span color="red">{msg}</span>')

        pin_btn.connect("clicked", submit_pin)
        pin_entry.connect("activate", submit_pin)
        box.pin_feedback = pin_feedback

    if on_shutdown is not None:
        shutdown_btn = Gtk.Button(label="Shut down")
        shutdown_btn.set_halign(Gtk.Align.CENTER)
        shutdown_btn.connect("clicked", lambda _w: on_shutdown())
        box.pack_start(shutdown_btn, False, False, 0)


# Warning bands (seconds remaining). A gentle ramp — not a sudden jump — so a
# child, including those with ADHD/ASD who find abrupt change distressing, sees
# time running low well before the lock screen appears.
WARN_SECONDS = 5 * 60      # amber from here down
URGENT_SECONDS = 60        # red from here down


def build_hud(get_seconds, on_warn=None, get_status=None):
    """Build the HUD overlay widget.

    Args:
        get_seconds: callback() -> int remaining seconds (or None if unknown).
        on_warn: optional callback(seconds) invoked each update while inside the
            warning window (<= WARN_SECONDS). The app uses it to raise the HUD
            above a fullscreen game so the countdown can't be missed.
        get_status: optional callback() -> (mode, reason) so the HUD can show
            WHY the clock is frozen (e.g. admin pause). When mode == "paused"
            the timer is shown held, not counting down, with the reason beneath.

    Returns:
        GTK widget for the HUD, with a .update() method.
    """
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
    box.set_halign(Gtk.Align.END)
    box.set_valign(Gtk.Align.START)
    box.set_margin_top(10)
    box.set_margin_end(10)

    # Brand + an always-visible status dot so running vs paused is glanceable
    # at any moment, not just when a warning fires: green ● = counting down,
    # blue ● = frozen (paused), grey ● = unknown/no connection.
    header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    header.set_halign(Gtk.Align.END)
    status_dot = Gtk.Label()
    header.pack_start(status_dot, False, False, 0)
    label = Gtk.Label()
    label.set_markup(f'<span size="large" weight="bold">{WATERMARK}</span>')
    header.pack_start(label, False, False, 0)
    box.pack_start(header, False, False, 0)

    time_label = Gtk.Label()
    box.pack_start(time_label, False, False, 0)

    # Second line: explains a frozen clock (admin pause, etc.). Hidden when the
    # clock is simply counting down normally.
    reason_label = Gtk.Label()
    box.pack_start(reason_label, False, False, 0)

    def set_dot(color, tip):
        status_dot.set_markup(f'<span size="large" color="{color}">●</span>')
        status_dot.set_tooltip_text(tip)

    def update():
        secs = get_seconds()
        mode, reason = (get_status() if get_status else (None, ""))
        if secs is None:
            set_dot("#888888", "No connection to the gate service")
            time_label.set_markup('<span size="large">??:??</span>')
            reason_label.set_text("")
            return
        text = f"{secs // 60}:{secs % 60:02d}"
        if mode == "paused":
            # Clock frozen: blue dot, timer held in a distinct colour, no ramp.
            set_dot("#3daee9", reason or "Paused — clock frozen")
            time_label.set_markup(
                f'<span size="large" color="#3daee9" weight="bold">{text} (paused)</span>')
            reason_label.set_markup(
                f'<span size="small" color="#3daee9">{reason}</span>' if reason else "")
            return
        # Running: green dot, clock counting down.
        set_dot("#27ae60", reason or "Running — time counting down")
        reason_label.set_text("")
        if secs <= URGENT_SECONDS:
            color, extra = "red", " left!"
        elif secs <= WARN_SECONDS:
            color, extra = "orange", " left"
        else:
            color, extra = None, ""
        markup = f'<span size="large"'
        if color:
            markup += f' color="{color}" weight="bold"'
        markup += f'>{text}{extra}</span>'
        time_label.set_markup(markup)
        if on_warn is not None and secs <= WARN_SECONDS:
            on_warn(secs)

    box.update = update
    update()

    return box


def build_timesup_screen(on_extend, on_pin, on_shutdown=None):
    """Build the time's up screen widget.

    Args:
        on_extend: callback() invoked when extend quiz is passed
        on_pin: callback(pin_str) invoked when PIN is submitted

    Returns:
        GTK widget for the time's up screen
    """
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20)
    box.set_halign(Gtk.Align.CENTER)
    box.set_valign(Gtk.Align.CENTER)

    _add_watermark(box)

    # Title
    title = Gtk.Label()
    title.set_markup('<span size="xx-large" weight="bold">Time\'s Up!</span>')
    box.pack_start(title, False, False, 0)

    # Message
    msg = Gtk.Label(label="Screen time has expired.")
    box.pack_start(msg, False, False, 0)

    # Extend button
    extend_btn = Gtk.Button(label="Answer quiz for +15 minutes")
    extend_btn.connect("clicked", lambda _: on_extend())
    box.pack_start(extend_btn, False, False, 0)

    # PIN section
    pin_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
    pin_box.set_halign(Gtk.Align.CENTER)

    pin_label = Gtk.Label(label="Parent PIN:")
    pin_box.pack_start(pin_label, False, False, 0)

    pin_entry = Gtk.Entry()
    pin_entry.set_visibility(False)
    pin_entry.set_width_chars(10)
    pin_box.pack_start(pin_entry, False, False, 0)

    pin_btn = Gtk.Button(label="Submit")
    pin_box.pack_start(pin_btn, False, False, 0)

    box.pack_start(pin_box, False, False, 0)

    # PIN feedback
    pin_feedback = Gtk.Label()
    box.pack_start(pin_feedback, False, False, 0)

    def on_pin_submit(_button):
        pin = pin_entry.get_text()
        if pin:
            on_pin(pin)
            pin_entry.set_text("")

    def on_pin_activate(_entry):
        on_pin_submit(pin_btn)

    pin_btn.connect("clicked", on_pin_submit)
    pin_entry.connect("activate", on_pin_activate)

    # Store feedback label so caller can update it
    box.pin_feedback = pin_feedback

    if on_shutdown is not None:
        shutdown_btn = Gtk.Button(label="Shut down")
        shutdown_btn.set_halign(Gtk.Align.CENTER)
        shutdown_btn.connect("clicked", lambda _w: on_shutdown())
        box.pack_start(shutdown_btn, False, False, 0)

    return box
