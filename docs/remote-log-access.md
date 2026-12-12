# Downloading logs from the boat's Pi (remotely)

The Pi (CDPI1) is on the boat and nothing is reachable from outside its LAN by
default (the Pi only pushes *out* to the Synology data store). To fetch files
from home, use **NordVPN Meshnet**, which is already installed on the Pi.

## What is where on the Pi

The repo lives on the USB stick, so everything that changes is under
`/mnt/data/CarpeDiem/` (note the capital D - Linux paths are case-sensitive):

| What | Path |
|---|---|
| App log | `/mnt/data/CarpeDiem/logs/` |
| GPX tracks | `/mnt/data/CarpeDiem/gpx_tracks/` |
| Ring snapshots | `/mnt/data/CarpeDiem/ring_snapshots/` |

## One-time setup

1. On the Pi (over SSH while on the boat): `nordvpn settings` must show
   `Meshnet: enabled`. (`Status: Disconnected` is fine - Meshnet is separate
   from the VPN connection.)
2. On the home PC: install the NordVPN app, sign in to the **same account**,
   and turn Meshnet on.
3. On the Pi: `nordvpn meshnet peer list`. The home PC must appear, and
   incoming traffic from it must be allowed:
   `nordvpn meshnet peer incoming allow <pc-name>`
4. The Pi's Meshnet name (like `<pi-name>.nord`) is shown by
   `nordvpn meshnet peer list` on the PC.

## Download

From a Windows command prompt on the home PC:

```
cd C:\Users\simon\Downloads\PiLogs

:: all logs
scp -r shvanwijlen@<pi-name>.nord:/mnt/data/CarpeDiem/logs .

:: one file
scp shvanwijlen@<pi-name>.nord:/mnt/data/CarpeDiem/logs/carpediem.log .

:: only new/changed files (needs rsync, e.g. via WSL)
rsync -av shvanwijlen@<pi-name>.nord:/mnt/data/CarpeDiem/logs/ ./logs/
```

It asks for the Pi user's password each time. The first connection asks to
trust the host key; the key matches the one already known for `cdpi1.local`.

Not found? Check the case of the path (`CarpeDiem`, not `Carpediem`), or run
`ls /mnt/data` on the Pi.

## Caveat: the read-only root

The Pi runs with the overlay filesystem (see README, "Read-only root"), so
everything on the SD card, **including NordVPN's login and Meshnet settings
(`/var/lib/nordvpn`)**, is in RAM and is lost at reboot. After a power cut the
Pi may come back logged out of NordVPN and remote access is gone until someone
logs in on the boat again.

Fix (do it once, with the overlay temporarily off): move `/var/lib/nordvpn` to
the stick (e.g. `/mnt/data/nordvpn`) and bind-mount it back via `/etc/fstab`,
then re-enable the overlay. Verify with a reboot test while still on the boat.

The same applies to anything else that wants to persist on the SD card, such as
an SSH `authorized_keys` file for password-less login.
