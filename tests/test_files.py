import pathlib

from gamegate.admin import parse
from gamegate.budget import DayUsage
from gamegate.cleanup import clean
from gamegate.config import Config, load_config
from gamegate.state import load_state, save_state

ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_shipped_config_matches_defaults():
    cfg = load_config(ROOT / "config.default.toml")
    assert cfg == Config()
    assert (cfg.weekday_minutes, cfg.weekend_minutes) == (120, 180)


def test_state_roundtrip(tmp_path):
    path = str(tmp_path / "state.json")
    days = {"2026-08-07": DayUsage(12.5, 600)}
    save_state(path, days, 123.5)
    assert load_state(path) == (days, 123.5)


def test_missing_corrupt_and_old_state_start_afresh(tmp_path):
    path = tmp_path / "state.json"
    assert load_state(str(path)) == ({}, 0)
    for text in ("", "{bad", "[]", '{"mode": "locked", "ledger": null, "skill": {}}'):
        path.write_text(text)
        assert load_state(str(path)) == ({}, 0)


def test_state_from_before_suspensions_keeps_usage(tmp_path):
    path = tmp_path / "state.json"
    path.write_text('{"days": {"2026-08-07": {"used_seconds": 60.0, "bonus_seconds": 0}}}')
    assert load_state(str(path)) == ({"2026-08-07": DayUsage(60.0, 0)}, 0)


def test_ban_arguments():
    assert parse(["ban", "3h"]) == ("ban", 180)
    assert parse(["ban", "2d"]) == ("ban", 2880)
    assert parse(["unban"]) == ("unban", 0)
    for bad in ("", "3", "0h", "-1d", "1.5h", "2w", "366d", "3h "):
        assert parse(["ban", bad]) is None
    assert parse(["ban"]) is None


def test_admin_arguments():
    assert parse(["status"]) == ("status", 0)
    assert parse(["grant", "30"]) == ("grant", 30)
    for bad in ([], ["grant"], ["grant", "-5"], ["grant", "x"], ["set-pin"], ["reset", "1"]):
        assert parse(bad) is None


def test_cleanup_removes_only_old_lockdown(tmp_path):
    cfg = tmp_path / ".config"
    units = cfg / "systemd/user/graphical-session.target.wants"
    units.mkdir(parents=True)
    (cfg / "gamegate").mkdir()
    (units / "gamegate-ui.service").write_text("")
    (units.parent / "gamegate-ui.service").write_text("")
    (cfg / "kdeglobals").write_text(
        "[General]\nColorScheme=BreezeDark\n\n"
        "[KDE Action Restrictions][$i]\nlogout=false\nrun_command=false\n\n"
        "[KDE Resource Restrictions][$i]\nplasma/plasmashell/unlockedDesktop=false\n\n"
        "[KDE]\nSingleClick=false\n")
    (cfg / "kwinrc").write_text("[ModifierOnlyShortcuts]\nMeta=\n[Other]\nMeta=\n")
    (cfg / "kglobalshortcutsrc").write_text(
        "[kwin]\nWalk Through Windows=none,none,Walk Through Windows\n"
        "Window Close=Alt+F4,Alt+F4,Close Window\n")

    clean(tmp_path)
    clean(tmp_path)  # safe to repeat

    assert (cfg / "kdeglobals").read_text() == (
        "[General]\nColorScheme=BreezeDark\n\n[KDE]\nSingleClick=false\n")
    assert (cfg / "kwinrc").read_text() == "[ModifierOnlyShortcuts]\n[Other]\nMeta=\n"
    assert (cfg / "kglobalshortcutsrc").read_text() == (
        "[kwin]\nWindow Close=Alt+F4,Alt+F4,Close Window\n")
    assert not (cfg / "gamegate").exists()
    assert not list(cfg.rglob("gamegate-ui.service"))
