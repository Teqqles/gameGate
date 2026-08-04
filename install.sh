#!/usr/bin/env bash
set -euo pipefail

# --- must be root ---
if [[ $EUID -ne 0 ]]; then echo "Run with sudo." >&2; exit 1; fi

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
KID_USER="${KID_USER:-kid}"

echo "== GameGate installer =="

# --- dependencies ---
pacman -Sy --needed --noconfirm python python-gobject gtk3 firefox nftables

# --- install the package ---
# Wipe the old copy first so files deleted between versions don't linger.
install -d /opt/gamegate
rm -rf /opt/gamegate/gamegate
cp -r "$HERE/src/gamegate" /opt/gamegate/gamegate
# make importable system-wide: write a .pth into the real site-packages dir,
# resolved via python itself (globbing /usr/lib/python3.* is fragile).
python3 - <<'PY'
import pathlib, sysconfig
site = pathlib.Path(sysconfig.get_paths()["purelib"])
site.mkdir(parents=True, exist_ok=True)
(site / "gamegate.pth").write_text("/opt/gamegate\n")
print(f"Registered import path in {site}")
PY

# admin CLI wrapper: `sudo gamegate-admin grant 30`, etc. The daemon's admin
# socket is root:root 0600, so this only works via root/sudo — not the kid.
cat > /usr/local/bin/gamegate-admin <<'ADMIN'
#!/usr/bin/env bash
exec /usr/bin/python3 -m gamegate.admin "$@"
ADMIN
chmod 755 /usr/local/bin/gamegate-admin

# --- config (skip if present) ---
install -d -m 0755 /etc/gamegate
if [[ ! -f /etc/gamegate/config.toml ]]; then
  cp "$HERE/config.default.toml" /etc/gamegate/config.toml

  read -rp "Child's birth year (e.g. 2017): " BY
  read -rp "English region [UK/US] (default UK): " REG; REG="${REG:-UK}"
  read -rsp "Set parent PIN: " PIN; echo
  SALT="$(head -c16 /dev/urandom | od -An -tx1 | tr -d ' \n')"
  HASH="$(echo "$PIN" | python3 - "$SALT" <<'PY'
import sys, hashlib
pin = sys.stdin.read().strip()
salt = sys.argv[1]
print(hashlib.pbkdf2_hmac("sha256", pin.encode(), salt.encode(), 100_000).hex())
PY
)"
  sed -i "s/^birth_year = .*/birth_year = ${BY}/" /etc/gamegate/config.toml
  sed -i "s/^english_region = .*/english_region = \"${REG}\"/" /etc/gamegate/config.toml
  sed -i "s/^pin_salt = .*/pin_salt = \"${SALT}\"/" /etc/gamegate/config.toml
  sed -i "s/^pin_hash = .*/pin_hash = \"${HASH}\"/" /etc/gamegate/config.toml
  sed -i "s/^kid_user = .*/kid_user = \"${KID_USER}\"/" /etc/gamegate/config.toml
fi
chmod 600 /etc/gamegate/config.toml

# --- state dir ---
install -d -m 0700 /var/lib/gamegate

# --- shared group for daemon<->UI socket access ---
groupadd -f gamegate

# --- kid account (unprivileged) ---
if ! id "$KID_USER" &>/dev/null; then
  useradd -m -s /bin/bash "$KID_USER"
  echo "Created user '$KID_USER'. Set their password:"; passwd "$KID_USER"
fi
# ensure NOT in wheel/sudo
gpasswd -d "$KID_USER" wheel 2>/dev/null || true
# grant the kid access to the control socket via the shared group
gpasswd -a "$KID_USER" gamegate

# --- systemd service ---
cp "$HERE/systemd/gamegate.service" /etc/systemd/system/gamegate.service
systemctl daemon-reload
systemctl enable gamegate.service
# restart (not just --now): on a reinstall the daemon is already running, so
# enable --now would leave the OLD code live and the admin socket absent.
systemctl restart gamegate.service

# --- kid-safe config (no PIN secrets) ---
# The lock UI reads ~/.config/gamegate/config.toml for age/region/quiz settings.
# Never expose pin_salt/pin_hash to the unprivileged kid account.
install -d -m 0755 "/home/$KID_USER/.config/gamegate"
python3 - "$KID_USER" <<'PY'
import sys, tomllib, pathlib
kid = sys.argv[1]
raw = tomllib.load(open("/etc/gamegate/config.toml", "rb"))
keep = ("birth_year", "english_region", "accept_both",
        "extend_minutes", "extend_cap_minutes", "weekend_pool_minutes")
lines = []
for k in keep:
    if k in raw:
        v = raw[k]
        if isinstance(v, bool):
            lines.append(f"{k} = {'true' if v else 'false'}")
        elif isinstance(v, str):
            lines.append(f'{k} = "{v}"')
        else:
            lines.append(f"{k} = {v}")
out = pathlib.Path("/home") / kid / ".config" / "gamegate" / "config.toml"
out.write_text("\n".join(lines) + "\n")
print(f"Wrote kid config {out} (secrets stripped)")
PY

# --- kid lock UI via systemd --user (NOT autostart) ---
# Kiosk 'shell_access=false' below disables Plasma Autostart executables, so a
# .desktop autostart would never launch. A user service is immune to that and
# auto-restarts if the child kills it.
install -d -m 0755 "/home/$KID_USER/.config/systemd/user"
cp "$HERE/systemd/gamegate-ui.service" \
   "/home/$KID_USER/.config/systemd/user/gamegate-ui.service"
# Enable it for the kid by linking into their graphical-session.target.wants.
install -d -m 0755 "/home/$KID_USER/.config/systemd/user/graphical-session.target.wants"
ln -sf ../gamegate-ui.service \
   "/home/$KID_USER/.config/systemd/user/graphical-session.target.wants/gamegate-ui.service"
# Remove any stale autostart entry from a previous install.
rm -f "/home/$KID_USER/.config/autostart/gamegate-ui.desktop"
# If the kid is logged in, restart their UI now so a reinstall picks up new
# code; otherwise it starts fresh at next login. Needs the user's bus.
KID_UID="$(id -u "$KID_USER" 2>/dev/null || true)"
if [[ -n "$KID_UID" && -S "/run/user/$KID_UID/bus" ]]; then
  sudo -u "$KID_USER" \
    XDG_RUNTIME_DIR="/run/user/$KID_UID" \
    systemctl --user daemon-reload 2>/dev/null || true
  sudo -u "$KID_USER" \
    XDG_RUNTIME_DIR="/run/user/$KID_UID" \
    systemctl --user restart gamegate-ui.service 2>/dev/null || true
fi

# --- KDE Plasma kiosk lockdown (immutable, kid only) ---
# Merge the immutable [$i] restriction groups into the kid's kdeglobals so they
# cannot escape the lock screen (no KRunner, shell, session switch, widget edit,
# shortcut rebinding). Existing keys in other groups are preserved.
python3 - "$KID_USER" "$HERE/kde/gamegate-kiosk.ini" <<'PY'
import sys, configparser, pathlib
kid, profile = sys.argv[1], sys.argv[2]
target = pathlib.Path("/home") / kid / ".config" / "kdeglobals"

# Read profile groups (keep [$i] group names verbatim; configparser is fine
# because '[$i]' is part of the section header string).
src = configparser.RawConfigParser()
src.optionxform = str
src.read(profile)

dst = configparser.RawConfigParser()
dst.optionxform = str
if target.exists():
    dst.read(target)

# Keys an earlier install may have written that we now must REMOVE: they block
# launching games (Steam wrappers / generated .desktop files) during play.
# The merge only adds, so stale keys must be purged explicitly on reinstall.
PURGE = {
    "KDE Action Restrictions][$i": ["shell_access", "run_desktop_files"],
}
for section, keys in PURGE.items():
    if dst.has_section(section):
        for key in keys:
            dst.remove_option(section, key)

for section in src.sections():
    if not dst.has_section(section):
        dst.add_section(section)
    for key, val in src.items(section):
        dst.set(section, key, val)

target.parent.mkdir(parents=True, exist_ok=True)
with target.open("w") as f:
    dst.write(f, space_around_delimiters=False)
print(f"Applied kiosk restrictions to {target}")
PY

# Disable the Meta-only launcher shortcut (KRunner opens on Super otherwise).
if command -v kwriteconfig6 >/dev/null || command -v kwriteconfig5 >/dev/null; then
  KW="$(command -v kwriteconfig6 || command -v kwriteconfig5)"
  sudo -u "$KID_USER" "$KW" --file kwinrc --group ModifierOnlyShortcuts --key Meta ""

  # Disable window-switching shortcuts so the child cannot Alt+Tab / Alt+`
  # away from the lock screen to a running game. kglobalshortcutsrc value
  # format is "current,default,friendlyName" — setting current to "none"
  # unbinds the key while preserving the entry. Covers Alt+Tab, its reverse,
  # the alternative walker, and the per-app walker.
  for k in "Walk Through Windows" \
           "Walk Through Windows (Reverse)" \
           "Walk Through Windows Alternative" \
           "Walk Through Windows Alternative (Reverse)" \
           "Walk Through Windows of Current Application" \
           "Walk Through Windows of Current Application (Reverse)"; do
    sudo -u "$KID_USER" "$KW" --file kglobalshortcutsrc --group kwin --key "$k" "none,none,$k"
  done
fi

chown -R "$KID_USER:$KID_USER" "/home/$KID_USER/.config"
echo "Set the Plasma panel to 'Auto Hide' in the kid's Panel settings"
echo "(per-user layout; cannot be scripted reliably)."

# --- Firefox homework policy ---
install -d /usr/lib/firefox/distribution
cp "$HERE/firefox/policies.json" /usr/lib/firefox/distribution/policies.json

# --- nftables enforcement (browser-agnostic gate) ---
# The daemon rewrites the 'gamegate' table on every mode change. Persist the
# service so the ruleset is re-established after reboot; the daemon reapplies
# the correct mode on startup regardless.
systemctl enable nftables.service 2>/dev/null || true

# --- lockdown: reduce ways to sidestep the gate ---
# The nftables gate is the real enforcement, but shrinking the attack surface
# stops the obvious bypass attempts (installing another browser).
# 1. Remove Chromium if present.
pacman -Rns --noconfirm chromium 2>/dev/null || true
# 2. Deny the kid user-scoped flatpak installs (AppImages/user flatpaks would
#    otherwise dodge system browser policy).
if command -v flatpak >/dev/null; then
  # Remove any user remotes the kid may add and block the polkit action.
  install -d /etc/polkit-1/rules.d
  cat > /etc/polkit-1/rules.d/49-gamegate-flatpak.rules <<POLKIT
// Block '$KID_USER' from installing/managing flatpaks.
polkit.addRule(function(action, subject) {
  if (action.id.indexOf("org.freedesktop.Flatpak.") === 0 &&
      subject.user == "$KID_USER") {
    return polkit.Result.NO;
  }
});
POLKIT
fi
# 3. Ensure the kid cannot run pacman via sudo (they're already off wheel, but
#    make the intent explicit and durable).
install -d /etc/sudoers.d
cat > /etc/sudoers.d/49-gamegate <<SUDO
$KID_USER ALL=(ALL) !ALL
SUDO
chmod 440 /etc/sudoers.d/49-gamegate
visudo -cf /etc/sudoers.d/49-gamegate

cat <<WARN

== Done. Reboot and log in as '$KID_USER'. ==

IMPORTANT — rescue access:
  The kid session is now kiosk-locked (no shell, KRunner, session switch, or
  widget editing). This install intentionally does NOT touch TTY switching or
  set up SSH, so you keep a way back in:
    * Ctrl+Alt+F3 gives you a login TTY -> log in as your admin user.
    * Or set up SSH yourself if you want remote rescue:
        sudo systemctl enable --now sshd
  Do this from YOUR admin account, not '$KID_USER'. Verify you can reach a
  root/admin shell BEFORE handing the machine to the child.
WARN
