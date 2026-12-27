# GameGate

A daily limit on games, YouTube, TikTok and Instagram for a child's Linux PC. By default: 2 hours on weekdays, 3 hours on Saturday and Sunday. The computer itself can only be used during set hours.

Written for CachyOS (Arch) with KDE Plasma 6.

## What it does

- **Counts games and those three sites only.** Homework, other browsing and an idle desktop do not use up time.
- **Gives fair warning.** The child is told how much time is left when they start playing, then warned at 15, 5 and 1 minutes.
- **Stops games when time is up.** Games are asked to close, and forced to after 10 seconds. They are closed again if reopened. Unsaved progress may be lost.
- **Blocks YouTube, TikTok and Instagram when time is up.** If one of them is playing at that moment, the browser is closed. It can be reopened for other websites.
- **Keeps to set computer hours.** Outside them the child is logged out and cannot log in. By default the computer is open 06:00 to 12:00 and 17:00 to 20:30.
- **Can suspend the account.** A parent can block the child from logging in at all for some hours or days.
- **Leaves everything else alone.** During computer hours, the desktop, other websites and Shut Down keep working.

The allowance refills at 4am, so staying up past midnight does not unlock another day. Unused time does not carry over.

## Install or upgrade

Log the child out, then from an administrator account:

```bash
sudo KID_USER=<their account> ./install.sh
```

The installer removes the child's account from the `wheel` group, because an administrator could simply turn the limit off.

Upgrading from the old quiz version removes its quiz, lock screen, kiosk settings, network block and Firefox site filter. It keeps the old play window hours as computer hours. The old settings are kept as `/etc/gamegate/config.toml.old`.

## Parent commands

```bash
sudo gamegate-admin status      # time left today, and what is being played
sudo gamegate-admin grant 30    # add 30 minutes, today only; also opens a closed computer
sudo gamegate-admin revoke 15   # remove 15 minutes, today only
sudo gamegate-admin reset       # give today's full allowance back
sudo gamegate-admin ban 3h      # suspend for 3 hours; use 2d for 2 days
sudo gamegate-admin unban       # end a suspension now
sudo gamegate-admin set-pin     # set the PIN for the status page
```

### Computer hours

The child is warned 15, 5 and 1 minutes before the computer closes. At closing time they get 1 more minute to save, then are logged out. Everything is blocked, including homework, and the login screen only says that the login failed.

To open the computer outside its hours, use `grant` or the status page: 30 minutes opens it for 30 minutes and adds 30 minutes of game time. During computer hours, `grant` only adds game time and does not move the closing time.

Computer hours and the daily allowance are separate, so unused game time does not keep the computer open.

### Suspensions

`ban` blocks new logins straight away. If the child is logged in, they get a 1 minute warning to save, then are logged out. The login screen only says that the login failed, but the status page shows how long is left.

Trying to log in during a suspension does not make it longer, and any wrong passwords are forgotten when it ends.

The suspension survives a restart and ends by itself. If it ends outside computer hours, the child can log in when the computer next opens. A new `ban` replaces the current one, counted from now. It works by setting the account's expiry date, as do computer hours, so if GameGate is ever removed while the child is blocked, restore logins with `sudo chage -E -1 <account>`.

## Status page

Open `http://<PC address>:8765` on any phone or computer on the home network. The installer prints the exact address. The page shows the time left, the time used and what is being played, or how long a suspension has left, and refreshes itself every 15 seconds.

With the parent PIN, the page can also:

- add or remove 15, 30 or 60 minutes, today only
- open the computer for 15, 30 or 60 minutes outside its hours
- start a suspension of 30, 60 or 120 minutes, or make the current one longer

Every change needs the PIN. Ending a suspension early needs `gamegate-admin`.

### The PIN

Set or change it with `sudo gamegate-admin set-pin`. An upgrade from the old quiz version keeps its PIN. Without a PIN, the page is view-only.

After 5 wrong tries the page refuses all changes for 1 minute, and each further wrong try doubles that, up to an hour. The page shows how many wrong tries there have been. `gamegate-admin` still works during a wait, and setting a PIN ends it.

Enter the PIN on a parent's own phone or computer, never on the child's PC.

Anyone on the home network can view the page without the PIN. `sudo journalctl -u gamegate-web` shows which device made or tried each change. The page is not reachable from outside the home, or while the PC is off.

### Known risk: the page is not encrypted

The status page uses plain HTTP, so the PIN is sent unencrypted. Someone on the home network with the tools and skill to capture its traffic could read the PIN and then add time or suspend the child's account. This is an accepted risk, chosen to avoid the certificate warnings that HTTPS would cause on a home network.

To limit it:

- Use a PIN that is not used for anything else.
- Do not forward port 8765 on the router or otherwise make the page reachable from the internet.
- If the PIN may have been seen, change it with `sudo gamegate-admin set-pin`.

Hashing the PIN in the browser would not help. The hash could be captured and sent again in place of the PIN, and a short PIN can be recovered from its hash by trying every combination.

## Settings

Edit `/etc/gamegate/config.toml`, then run `sudo systemctl restart gamegate`.

| Setting | Default | Meaning |
| --- | --- | --- |
| `kid_user` | set by the installer | The account the limit applies to |
| `weekday_minutes` | `120` | Allowance for Monday to Friday |
| `weekend_minutes` | `180` | Allowance for Saturday and Sunday |
| `weekday_hours` | `["06:00-12:00", "17:00-20:30"]` | Computer hours for Monday to Friday |
| `weekend_hours` | `["06:00-12:00", "17:00-20:30"]` | Computer hours for Saturday and Sunday |
| `day_start_hour` | `4` | Hour at which the allowance refills |
| `warn_minutes` | `[15, 5, 1]` | When to warn, in minutes before game time runs out or the computer closes |
| `games` | Minecraft and Roblox | Games outside Steam, by program file name or Flatpak app ID |
| `sites` | YouTube, TikTok, Instagram | Which of these three sites use time and are blocked at the limit |

For hours, `"00:00-24:00"` allows the whole day and `[]` allows no use that day. A range cannot cross midnight.

Steam games are detected automatically. To check that a game is recognised, start it and run `sudo gamegate-admin status`.

## How it works

A root service, `gamegate`, checks the child's running programs every 2 seconds. Used time is saved to disk, so restarting the PC does not reset it.

Websites are not programs, so they are recognised differently: time counts while a browser is playing media and a window title shows one of the sites. At the limit, the service adds a browser policy that blocks them in Chromium, Chrome and Firefox, and removes it when time is available again.

The status page is a separate service, `gamegate-web`. It has no special rights. It reads a status file the main service writes and passes changes to that service, which checks the PIN itself.

Logs: `journalctl -u gamegate`

## What it misses

- Browser games, and games outside Steam that are not listed under `games`.
- Looking at photos, reading messages or watching muted videos, for example on Instagram. Only media the browser reports as playing is counted.
- A site playing in a background tab.
- Other video sites, such as Twitch.

The three sites are still blocked once time is up, however they were used. In browsers other than Chromium, Chrome and Firefox there is no policy, so the browser is closed each time one of them plays.

## Development

```bash
python -m pytest -q
```

## License

MIT. See [LICENSE](LICENSE).
