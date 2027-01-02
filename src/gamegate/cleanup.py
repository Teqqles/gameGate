"""Undo what the old quiz/kiosk version of GameGate did to the child's desktop.

The installer runs this as the child, never as root, because it edits files in
a folder the child controls.
"""
import pathlib
import shutil

RESTRICTIONS = ("[KDE Action Restrictions][$i]", "[KDE Resource Restrictions][$i]")


def _rewrite(path, keep):
    """Keep only the lines for which keep(section, line) is true."""
    if not path.exists():
        return
    section, out = "", []
    for line in path.read_text(encoding="utf-8").splitlines(keepends=True):
        if line.startswith("["):
            section = line.strip()
        if keep(section, line.strip()):
            out.append(line)
    path.write_text("".join(out), encoding="utf-8")


def clean(home):
    config = pathlib.Path(home) / ".config"
    _rewrite(config / "kdeglobals", lambda sec, line: sec not in RESTRICTIONS)
    # Removing these entries makes Plasma go back to its default shortcuts.
    _rewrite(config / "kwinrc",
             lambda sec, line: not (sec == "[ModifierOnlyShortcuts]" and line == "Meta="))
    _rewrite(config / "kglobalshortcutsrc",
             lambda sec, line: not (sec == "[kwin]"
                                    and line.startswith("Walk Through Windows")
                                    and "=none,none," in line))
    units = config / "systemd" / "user"
    (units / "graphical-session.target.wants" / "gamegate-ui.service").unlink(missing_ok=True)
    (units / "gamegate-ui.service").unlink(missing_ok=True)
    shutil.rmtree(config / "gamegate", ignore_errors=True)


if __name__ == "__main__":
    clean(pathlib.Path.home())
