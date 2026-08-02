import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk


def build_quiz_screen(session, on_pass):
    """Build the quiz screen widget.

    Args:
        session: QuizSession instance
        on_pass: callback() invoked when quiz is complete

    Returns:
        GTK widget for the quiz screen
    """
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20)
    box.set_halign(Gtk.Align.CENTER)
    box.set_valign(Gtk.Align.CENTER)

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
        given = entry.get_text()
        ok = session.answer(given)
        if ok:
            feedback.set_markup('<span color="green">Correct!</span>')
            if session.is_complete():
                on_pass()
                return
        else:
            feedback.set_markup('<span color="red">Wrong. Try again.</span>')
        update_display()

    def on_entry_activate(_entry):
        on_submit(submit)

    submit.connect("clicked", on_submit)
    entry.connect("activate", on_entry_activate)

    update_display()
    return box


def build_hud(get_remaining):
    """Build the HUD overlay widget.

    Args:
        get_remaining: callback() -> str that returns remaining time text

    Returns:
        GTK widget for the HUD
    """
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
    box.set_halign(Gtk.Align.END)
    box.set_valign(Gtk.Align.START)
    box.set_margin_top(10)
    box.set_margin_end(10)

    label = Gtk.Label()
    label.set_markup('<span size="large" weight="bold">GameGate</span>')
    box.pack_start(label, False, False, 0)

    time_label = Gtk.Label()
    box.pack_start(time_label, False, False, 0)

    def update():
        time_label.set_text(get_remaining())

    # Store update function so it can be called externally
    box.update = update
    update()

    return box


def build_timesup_screen(on_extend, on_pin):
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

    return box
