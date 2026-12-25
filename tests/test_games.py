import pytest

from gamegate.config import Config
from gamegate.games import Proc, find_games, game_name

GAMES = Config().games
LIB = "/home/sam/.local/share/Steam/steamapps/common"


@pytest.mark.parametrize("proc,expected", [
    (Proc(1, 0, 0, argv=("/s/reaper", "SteamLaunch", "AppId=945360", "--")), "Steam AppId=945360"),
    (Proc(1, 0, 0, exe=f"{LIB}/PEAK/PEAK.x86_64"), "PEAK"),
    (Proc(1, 0, 0, exe="/usr/bin/wine",
          argv=("Z:" + f"{LIB}/PEAK/PEAK.exe".replace("/", "\\"),)), "PEAK"),
    (Proc(1, 0, 0, exe="/app/bin/mcpelauncher-client"), "Minecraft"),
    (Proc(1, 0, 0, exe="/app/bin/sober", flatpak="org.vinegarhq.Sober"), "Roblox"),
    (Proc(1, 0, 0, argv=("/s/reaper", "SteamLaunch", "AppId=3527290", "--",
                         f"{LIB}/Proton - Experimental/proton", "waitforexitandrun",
                         f"{LIB}/PEAK/PEAK.exe")), "PEAK"),
    # Not games
    (Proc(1, 0, 0, exe="/home/sam/.local/share/Steam/steamrt64/steam"), None),
    (Proc(1, 0, 0, exe=f"{LIB}/Proton - Experimental/files/bin/wineserver"), None),
    (Proc(1, 0, 0, exe=f"{LIB}/SteamLinuxRuntime_4/pv-adverb"), None),
    (Proc(1, 0, 0, exe="/usr/bin/dolphin", argv=("dolphin", f"{LIB}/PEAK/")), None),
    (Proc(1, 0, 0, exe="/app/bin/mcpelauncher-ui-qt", flatpak="io.mrarm.mcpelauncher"), None),
    (Proc(1, 0, 0, exe="/usr/lib/chromium/chromium"), None),
    (Proc(1, 0, 0), None),
])
def test_game_name(proc, expected):
    assert game_name(proc, GAMES) == expected


def test_everything_a_game_started_is_included():
    root = Proc(10, 1, 0, argv=("reaper", "SteamLaunch", "AppId=1"))
    child, grandchild = Proc(11, 10, 0), Proc(12, 11, 0)
    found = find_games([grandchild, child, root, Proc(20, 1, 0)], GAMES)
    assert {p.pid for p in found} == {10, 11, 12}


def test_parent_loop_does_not_hang():
    a = Proc(10, 11, 0, argv=("reaper", "SteamLaunch", "AppId=1"))
    assert len(find_games([a, Proc(11, 10, 0)], GAMES)) == 2
