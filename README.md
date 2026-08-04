# GameGate

A parental gate for a child's Linux gaming PC. It grants a daily play budget inside set hours, gates that time behind a maths and English quiz, and blocks games and the wider internet once the time runs out.

Tested on CachyOS (Arch-based) running KDE Plasma 6 (Wayland).

## Why it exists

Screen-time apps for phones and consoles do not map onto a real Linux desktop, and the built-in Linux parental controls stop at time-of-day account locking. Neither handles the case this gate was built for: let a child play for a fixed budget each day, make them earn it by answering age-appropriate questions, and hold the limit even when they know their way around the machine.

The design assumes a motivated child who will try to get around it. That assumption drives three decisions:

- **The daemon runs as root and owns every limit.** Play budget, skill level, and lock state live in root-owned files the child cannot read or edit. The lock UI the child sees holds no authority; it asks the daemon and shows the answer.
- **Enforcement sits at the kernel, not in the browser.** A per-browser policy leaks the moment the child installs a second browser or an AppImage. GameGate gates network egress with nftables keyed to the child's user ID, so the restriction holds whatever program tries to reach the network.
- **The lock outlasts a fullscreen game.** Asking the compositor to minimise a game that holds an exclusive-fullscreen surface does not work while the game drives the display. GameGate stops the game's processes with SIGSTOP instead, which yields the screen so the lock shows on top, then resumes them with SIGCONT on unlock so no progress is lost.

## What it does

- **Timed play windows.** You define the hours (for example 06:00 to 12:00 and 17:00 to 20:30) and a base budget per window. Unused time carries into the next window up to twice the base, so a short morning does not vanish. Outside the windows, games stay locked.
- **Earn-your-time quiz.** Each session opens behind a five-question quiz. Questions cover maths and English (spelling, grammar, vocabulary) and are generated from rule and word pools, so repeats are rare. English clues use UK spellings and metric units by default; a US region setting switches both.
- **Adaptive difficulty.** The daemon tracks answers per subject and shifts question difficulty around the child's age baseline. Steady high accuracy raises the level a step at a time; a run of misses eases it back. The offset is capped and moves in slow increments so difficulty tracks skill rather than a single lucky or unlucky quiz.
- **Homework mode.** A parent PIN switches the machine into a mode that blocks games but allows DNS and web browsing for schoolwork. A reboot drops back to locked, so the PIN must be re-entered.
- **Remote admin over a root-only socket.** `gamegate-admin` grants or revokes minutes, forces a lock, pauses the countdown while the child keeps playing, resumes it, resets the budget, resets skill level per subject, and sets the parent PIN. The command works only through `sudo`, because the admin socket is `root:root 0600` and the kernel is the authorization check.
- **KDE kiosk lockdown.** The installer applies immutable Plasma restrictions to the child's account: no KRunner, no session switching, no widget editing, and no Alt+Tab away from the lock screen.

## How the pieces fit

- **Daemon** (`gamegate.daemon`, systemd system service, root). Tracks the budget on a monotonic clock, decides the mode, applies the nftables gate, freezes and thaws game processes, and answers both the child's control socket and the root admin socket.
- **Lock UI** (`gamegate.ui`, systemd `--user` service, child account). A GTK fullscreen screen that shows the quiz, the countdown, a running/paused indicator, and the reason the clock is stopped. It holds no state of its own.
- **Admin CLI** (`gamegate.admin`). The parent's control surface, reached through `sudo gamegate-admin`.

The daemon logs to the journal (`journalctl -u gamegate`): mode changes, gate applied or failed, and every process freeze and thaw.

## Install

Run the installer as root on the target machine:

```bash
sudo ./install.sh
```

It installs the package and its dependencies (Python, PyGObject, GTK3, nftables, Firefox), creates an unprivileged `kid` account, writes the config, enables the daemon and the child's lock UI, and applies the kiosk and network lockdown. It prompts for the child's birth year, English region, and the parent PIN.

Set the play-window hours yourself in `/etc/gamegate/config.toml`; the defaults are placeholders.

**Keep a way back in.** The child's session is kiosk-locked. Before you hand over the machine, confirm from your own admin account that `Ctrl+Alt+F3` reaches a login TTY, or enable SSH for remote rescue. The installer does not touch TTY switching, so that route stays open.

## Configuration

`/etc/gamegate/config.toml` (root-only) holds the PIN salt and hash plus:

| Key | Meaning |
| --- | --- |
| `birth_year` | Sets the age band and the quiz difficulty baseline. |
| `english_region` | `UK` or `US`; picks spelling and units in English questions. |
| `accept_both` | Accept both regional spellings when marking. |
| `kid_user` | The unprivileged account the gate applies to. |
| `extend_minutes` / `extend_cap_minutes` | Size and daily ceiling of quiz-earned extensions. |
| `weekend_pool_minutes` | Extra pooled minutes on weekends. |
| `[[window]]` | A named play window with `start`, `end`, and `base_minutes`. |

Age bands: under 13 is `child`, 13 to 15 is `teen` (with a larger extension cap), 16 and over turns the gate off.

The child's account holds a copy of this config with the PIN salt and hash stripped, so the lock UI can read age and quiz settings without exposing the secret.

## Admin commands

```bash
sudo gamegate-admin status                 # mode, remaining time, age, per-subject skill
sudo gamegate-admin grant 30               # add 30 minutes now
sudo gamegate-admin revoke 15              # remove 15 minutes
sudo gamegate-admin lock                   # force the quiz screen, keep remaining time
sudo gamegate-admin pause                  # freeze the countdown, child keeps playing
sudo gamegate-admin resume                 # restart the countdown
sudo gamegate-admin reset                  # wipe the budget; a fresh window opens on next quiz
sudo gamegate-admin skill-reset [maths|english|both]
sudo gamegate-admin set-pin                # prompts twice; never passed on the command line
```

## Development

```bash
python -m pytest -q
```

The suite covers the pure logic: budgeting, scheduling, age and skill tiers, quiz generation and grading, the network ruleset, process selection, and the admin handlers. The GTK UI and the daemon's socket loop are integration surfaces and sit outside the unit tests. The process-freeze code degrades to a no-op off Linux, so the suite runs on a non-Linux development host with the Unix-signal assertions skipped.

## License

MIT. See [LICENSE](LICENSE).
