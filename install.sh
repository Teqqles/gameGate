#!/usr/bin/env bash
# Install GameGate, or upgrade from the old quiz/kiosk version.
# Usage: sudo KID_USER=<account> ./install.sh
set -euo pipefail

fail() { echo "ERROR: $*" >&2; exit 1; }
[[ $EUID -eq 0 ]] || fail "run with sudo"

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONF=/etc/gamegate/config.toml

# --- checks, before anything is changed ---
if [[ -z "${KID_USER:-}" && -f "$CONF" ]]; then
  KID_USER="$(sed -n 's/^kid_user = "\(.*\)"$/\1/p' "$CONF")"
fi
[[ -n "${KID_USER:-}" ]] || fail "say whose time to limit: sudo KID_USER=name ./install.sh"
id "$KID_USER" >/dev/null 2>&1 || fail "no such account: $KID_USER"
[[ "$KID_USER" != "${SUDO_USER:-root}" ]] || fail "$KID_USER is your own account"
# Plasma rewrites its settings on logout, which would undo the clean-up below.
if pgrep -u "$KID_USER" -x plasmashell >/dev/null; then
  fail "log $KID_USER out first, then run this again"
fi
command -v notify-send >/dev/null || fail "install libnotify first: sudo pacman -S libnotify"

echo "== Installing GameGate for '$KID_USER' =="

# --- stop the old version and undo its lockdown ---
systemctl stop gamegate.service 2>/dev/null || true
pkill -CONT -u "$KID_USER" 2>/dev/null || true    # it froze programs when locked
if command -v nft >/dev/null; then
  nft delete table inet gamegate 2>/dev/null || true
fi
rm -f /etc/polkit-1/rules.d/49-gamegate-flatpak.rules /run/gamegate.sock
rm -f /usr/lib/python3*/site-packages/gamegate.pth
POLICY=/usr/lib/firefox/distribution/policies.json
if [[ -f "$POLICY" ]] && grep -q oxfordowl "$POLICY"; then
  rm -f "$POLICY"                                 # blocked all but a few sites
fi

# --- program ---
rm -rf /opt/gamegate
install -d -m 0755 /opt/gamegate
cp -r "$HERE/src/gamegate" /opt/gamegate/gamegate
chmod -R u=rwX,go=rX /opt/gamegate
chown -R root:root /opt/gamegate
cat > /usr/local/bin/gamegate-admin <<'ADMIN'
#!/usr/bin/env bash
PYTHONPATH=/opt/gamegate exec /usr/bin/python3 -m gamegate.admin "$@"
ADMIN
chmod 755 /usr/local/bin/gamegate-admin

(cd / && runuser -u "$KID_USER" -- env HOME="$(getent passwd "$KID_USER" | cut -d: -f6)" \
  PYTHONPATH=/opt/gamegate /usr/bin/python3 -m gamegate.cleanup)

# --- settings: keep a new-style file, replace an old-style one ---
install -d -m 0755 /etc/gamegate
if ! grep -q '^weekday_minutes' "$CONF" 2>/dev/null; then
  if [[ -f "$CONF" ]]; then mv "$CONF" "$CONF.old"; fi
  sed "s/^kid_user = .*/kid_user = \"$KID_USER\"/" "$HERE/config.default.toml" > "$CONF"
fi
chmod 644 "$CONF"

# The limit means nothing if the child is an administrator.
gpasswd -d "$KID_USER" wheel >/dev/null 2>&1 || true

# --- service ---
install -m 0644 "$HERE/systemd/gamegate.service" /etc/systemd/system/gamegate.service
install -m 0644 "$HERE/systemd/gamegate-web.service" /etc/systemd/system/gamegate-web.service
systemctl daemon-reload
systemctl enable gamegate.service gamegate-web.service
systemctl restart gamegate.service gamegate-web.service

# --- let the home network reach the status page ---
PORT=8765
LAN="10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16"
if command -v ufw >/dev/null && ufw status | grep -q '^Status: active'; then
  for net in ${LAN//,/}; do
    ufw allow proto tcp from "$net" to any port "$PORT" comment "gamegate status page" >/dev/null
  done
fi
# The old installer switched on Arch's stock nftables firewall, which only lets
# SSH in. Add one rule beside the SSH one, now and for future boots.
RULE="ip saddr { $LAN } tcp dport $PORT accept"
NFT=/etc/nftables.conf
if systemctl is-enabled --quiet nftables.service 2>/dev/null \
    && grep -q '^ *tcp dport ssh accept' "$NFT" && ! grep -q "dport $PORT" "$NFT"; then
  cp -p "$NFT" "$NFT.before-gamegate"
  sed -i "/^ *tcp dport ssh accept/a\\    $RULE comment \"gamegate status page\"" "$NFT"
  if nft -c -f "$NFT"; then
    nft insert rule inet filter input $RULE 2>/dev/null || true
  else
    mv "$NFT.before-gamegate" "$NFT"
    echo "WARNING: could not open port $PORT in $NFT" >&2
  fi
fi
sleep 3
systemctl is-active --quiet gamegate.service || {
  journalctl -u gamegate -n 20 --no-pager
  fail "the service did not start"
}
gamegate-admin status
systemctl is-active --quiet gamegate-web.service || echo "WARNING: the status page did not start" >&2
ADDR="$(ip -4 route get 192.0.2.1 2>/dev/null | sed -n 's/.* src \([0-9.]*\).*/\1/p')"
echo "Status page, for any device on your home network: http://${ADDR:-<this PC>}:$PORT"
echo "== Done =="
