import subprocess
import pytest
import gamegate.firewall as firewall
from gamegate.firewall import build_ruleset, apply

ALL_MODES = ("off", "play", "homework", "locked")


@pytest.mark.parametrize("mode", ALL_MODES)
def test_other_users_never_touched(mode):
    assert "meta skuid != 1001 accept" in build_ruleset(mode, 1001)


@pytest.mark.parametrize("mode", ALL_MODES)
def test_loopback_always_allowed(mode):
    assert 'oifname "lo" accept' in build_ruleset(mode, 1001)


@pytest.mark.parametrize("mode", ("play", "off"))
def test_play_and_off_are_open(mode):
    rs = build_ruleset(mode, 1001)
    # An unconditional accept after the loopback rule; no drop for the kid.
    assert "    accept\n" in rs
    assert "drop" not in rs


def test_paused_keeps_network_open():
    # Admin pause freezes the clock but the child keeps playing, so egress must
    # stay open exactly like play/off.
    rs = build_ruleset("paused", 1001)
    assert "    accept\n" in rs
    assert "drop" not in rs


def test_locked_drops_all_kid_egress():
    rs = build_ruleset("locked", 1001)
    assert rs.strip().endswith("}")
    assert "drop" in rs
    # No web ports opened while locked.
    assert "443" not in rs


def test_homework_allows_only_dns_and_web():
    rs = build_ruleset("homework", 1001)
    assert "udp dport 53 accept" in rs
    assert "tcp dport { 80, 443 } accept" in rs
    assert "drop" in rs  # everything else dropped


def test_unknown_mode_fails_closed():
    # Any unexpected mode string must drop, never fall open.
    rs = build_ruleset("weird", 1001)
    assert "drop" in rs
    assert "443" not in rs


# --- apply(): the nft invocation itself, with subprocess mocked -------------

def _mock_nft(monkeypatch):
    """Pretend nft exists; capture the script fed to `nft -f -`."""
    seen = {}
    monkeypatch.setattr(firewall.shutil, "which", lambda _: "/usr/sbin/nft")

    def fake_run(cmd, input=None, text=None, check=None):
        seen["cmd"] = cmd
        seen["input"] = input
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(firewall.subprocess, "run", fake_run)
    return seen


def test_apply_noop_when_nft_absent(monkeypatch):
    monkeypatch.setattr(firewall.shutil, "which", lambda _: None)
    # Must not attempt to run anything and must report False.
    monkeypatch.setattr(firewall.subprocess, "run",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("ran nft")))
    assert apply("locked", 1001) is False


def test_apply_open_mode_tears_down_table_only(monkeypatch):
    seen = _mock_nft(monkeypatch)
    assert apply("play", 1001) is True
    # Open modes must delete the table (no lingering per-packet hook) and NOT
    # install a filtering ruleset.
    assert "add table inet gamegate" in seen["input"]
    assert "delete table inet gamegate" in seen["input"]
    assert "chain output" not in seen["input"]


def test_apply_restrictive_mode_installs_ruleset(monkeypatch):
    seen = _mock_nft(monkeypatch)
    assert apply("locked", 1001) is True
    # Teardown then rebuild with the drop ruleset for the kid.
    assert "delete table inet gamegate" in seen["input"]
    assert "chain output" in seen["input"]
    assert "meta skuid != 1001 accept" in seen["input"]


def test_apply_returns_false_on_nft_error(monkeypatch):
    monkeypatch.setattr(firewall.shutil, "which", lambda _: "/usr/sbin/nft")

    def boom(*a, **k):
        raise subprocess.CalledProcessError(1, "nft")

    monkeypatch.setattr(firewall.subprocess, "run", boom)
    assert apply("locked", 1001) is False
