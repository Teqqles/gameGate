# GameGate

A daily limit on games and YouTube for a child's Linux PC. By default: 2 hours on weekdays, 3 hours on Saturday and Sunday.

Written for CachyOS (Arch) with KDE Plasma 6.

## What it does

- **Counts games and YouTube only.** Homework, other browsing and an idle desktop do not use up time.
- **Gives fair warning.** The child is told how much time is left when they start playing, then warned at 15, 5 and 1 minutes.
- **Stops games when time is up.** Games are asked to close, and forced to after 10 seconds. They are closed again if reopened. Unsaved progress may be lost.
- **Blocks YouTube when time is up.** If a video is playing at that moment, the browser is closed. It can be reopened for anything except YouTube.
- **Can suspend the account.** A parent can block the child from logging in at all for some hours or days.
- **Leaves everything else alone.** The desktop, other websites and Shut Down keep working.

The allowance refills at 4am, so staying up past midnight does not unlock another day. Unused time does not carry over.

## Install or upgrade

Log the child out, then from an administrator account:

```bash
sudo KID_USER=<their account> ./install.sh
```

The installer removes the child's account from the `wheel` group, because an administrator could simply turn the limit off.

Upgrading from the old quiz version removes its quiz, lock screen, kiosk settings, parent PIN, network block and Firefox site filter. The old settings are kept as `/etc/gamegate/config.toml.old`.

## Parent commands

```bash
sudo gamegate-admin status      # time left today, and what is being played
sudo gamegate-admin grant 30    # add 30 minutes, today only
sudo gamegate-admin revoke 15   # remove 15 minutes, today only
sudo gamegate-admin reset       # give today's full allowance back
sudo gamegate-admin ban 3h      # suspend for 3 hours; use 2d for 2 days
sudo gamegate-admin unban       # end a suspension now
```

### Suspensions

`ban` blocks new logins straight away. If the child is logged in, they get a 1 minute warning to save, then are logged out. The login screen only says that the login failed, but the status page shows how long is left.

Trying to log in during a suspension does not make it longer, and any wrong passwords are forgotten when it ends.

The suspension survives a restart and ends by itself. A new `ban` replaces the current one, counted from now. It works by setting the account's expiry date, so if GameGate is ever removed during a suspension, restore logins with `sudo chage -E -1 <account>`.

## Status page

Open `http://<PC address>:8765` on any phone or computer on the home network. The installer prints the exact address. The page shows the time left, the time used and what is being played, or how long a suspension has left, and refreshes itself every 15 seconds.

It is read-only and has no password, so anyone on the home network can see it. It is not reachable from outside the home, or while the PC is off.

## Settings

Edit `/etc/gamegate/config.toml`, then run `sudo systemctl restart gamegate`.

| Setting | Default | Meaning |
| --- | --- | --- |
| `kid_user` | set by the installer | The account the limit applies to |
| `weekday_minutes` | `120` | Allowance for Monday to Friday |
| `weekend_minutes` | `180` | Allowance for Saturday and Sunday |
| `day_start_hour` | `4` | Hour at which the allowance refills |
| `warn_minutes` | `[15, 5, 1]` | Minutes left at which to warn |
| `games` | Minecraft and Roblox | Games outside Steam, by program file name or Flatpak app ID |
| `count_youtube` | `true` | Whether YouTube uses time and is blocked at the limit |

Steam games are detected automatically. To check that a game is recognised, start it and run `sudo gamegate-admin status`.

## How it works

A root service, `gamegate`, checks the child's running programs every 2 seconds. Used time is saved to disk, so restarting the PC does not reset it.

YouTube is a web page rather than a program, so it is recognised differently: time counts while a browser is playing media and a window title shows YouTube. At the limit, the service adds a browser policy that blocks YouTube in Chromium, Chrome and Firefox, and removes it when time is available again.

The status page is a separate service, `gamegate-web`. It has no special rights and only reads a status file the main service writes, so it cannot change the limit.

Logs: `journalctl -u gamegate`

## What it misses

- Browser games, and games outside Steam that are not listed under `games`.
- YouTube playing in a background tab. It is not counted, but is still blocked once time is up.
- YouTube in other browsers is counted, but not blocked by policy. The browser is closed each time a video plays after the limit.

## Development

```bash
python -m pytest -q
```

## License

MIT. See [LICENSE](LICENSE).
