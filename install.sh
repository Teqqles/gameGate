#!/usr/bin/env bash
set -euo pipefail

# --- must be root ---
if [[ $EUID -ne 0 ]]; then echo "Run with sudo." >&2; exit 1; fi

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
KID_USER="${KID_USER:-kid}"

echo "== GameGate installer =="

# --- dependencies ---
pacman -Sy --needed --noconfirm python python-gobject gtk3 firefox

# --- install the package ---
install -d /opt/gamegate
cp -r "$HERE/src/gamegate" /opt/gamegate/gamegate
# make importable system-wide
echo "/opt/gamegate" > /usr/lib/python3.*/site-packages/gamegate.pth 2>/dev/null || \
  python3 -c "import site,os,pathlib; p=pathlib.Path(site.getsitepackages()[0])/'gamegate.pth'; p.write_text('/opt/gamegate\n')"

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
systemctl enable --now gamegate.service

# --- kid autostart of the lock UI ---
install -d -m 0755 "/home/$KID_USER/.config/autostart"
cat > "/home/$KID_USER/.config/autostart/gamegate-ui.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=GameGate
Exec=/usr/bin/python3 -m gamegate.ui.app
X-GNOME-Autostart-enabled=true
NoDisplay=true
EOF
chown -R "$KID_USER:$KID_USER" "/home/$KID_USER/.config"

# --- Firefox homework policy ---
install -d /usr/lib/firefox/distribution
cp "$HERE/firefox/policies.json" /usr/lib/firefox/distribution/policies.json

echo "== Done. Reboot and log in as '$KID_USER'. =="
