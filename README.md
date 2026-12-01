# Savage DRX standard server

This is the Savage DRX dedicated server, packaged so that anyone can run it, with nothing tied to one machine.
You give it a name, a port and your own registration in one settings file. One command installs it.

- Two setups in one package: `MODE=standard`, the standard game of the public DRX server, and `MODE=kingdom`,
  the Retro mod with every rule and feature of Community's Kingdom. See "Which game it plays".
- Both run on the same programs: new movement core, lag compensation, 125 Hz simulation.
- Any port. Any number of servers on one machine, each with its own settings file.
- Python scripts are optional: `PYTHON=on` runs the script layer of the public DRX server (custom votes, chat
  commands, triggers); `PYTHON=off` leaves no Python in the server at all. The installer itself needs Python 3.

## What you need

- A 64-bit PC server (x86-64) with **Ubuntu 24.04**. Other Linux systems may work but are not tested.
- About 2 GB of free disk space, and `sudo` rights.
- For a public server: a registration at <https://savagedrx.com/user/servers> (it gives you a server ID and a token).

## Install

```bash
git clone --depth 1 -b standard https://github.com/savage-drx/savage-drx-server-public.git savage-drx-server
cd savage-drx-server
cp server.conf.example server.conf
nano server.conf          # fill in the lines marked CHANGE_ME
sudo ./install.sh
```

The installer checks your settings, installs a few system packages if they are missing, downloads the official
maps, sets the server up under `/opt/savage-drx` and starts it as a service that also starts after a reboot.

Before you install you can test the settings file: `sudo ./install.sh --check` changes nothing.

Then open **UDP** port `PORT` in your firewall for players. The same number as **TCP** is the admin console:
keep it closed to the internet, or open it only for your own address.

## The settings file

`server.conf.example` explains every line. The ones you must set:

| setting | meaning |
|---|---|
| `NAME` | a short name for this server on this machine |
| `PORT` | its port (every server on a machine needs its own) |
| `PUBLIC_ADDRESS` | the address players connect to |
| `SERVER_NAME` | the name in the server list |
| `ADMIN_PASSWORD` | the password of the admin console (12 characters or more) |
| `SERVER_ID`, `SERVER_TOKEN` | your registration; without it the server runs unlisted and sends no results |

To change a setting later, edit the file and run the installer again:

```bash
sudo ./install.sh --restart
```

`--restart` is needed while the server is running. Players are disconnected for a few seconds.

## Which game it plays

`MODE` in `server.conf` picks the setup. Each setup has its own game data and its own rule settings.

| `MODE` | game | game data | rule settings |
|---|---|---|---|
| `standard` | The standard game of the public DRX server. Maps whose name starts with `duel_` play duels, `ig_` maps play instagib, every other map the standard game. | `game-standard/`: the public server's game data | `presets/standard/` |
| `kingdom` | The Retro mod on every map, with every rule and feature of Community's Kingdom as of 1 December 2026. | `game/`: the Kingdom servers' game data | `presets/kingdom/` |

**What `standard` is made of.** Nothing in it was picked by hand:

- the public server's own rule files (`public_default.cfg`, `public_admin.cfg`, `public_general.cfg`), read again at
  every map load as that server does, and its map-to-mod rules (`server_maps_lookup.cfg`);
- on top, the engine and network part of our servers (`server_base.cfg`): every setting our Retro server and our
  duel server run with the same value and that is engine, network, movement core or infrastructure. That is where
  125 Hz, the new movement core and lag compensation come from. No game rule and no balance value is in that file;
- last, your own server: name, port, player limit and passwords from `server.conf`, and your `EXTRA_CFG` lines.

**Where `standard` is not the public server.** The programs are this package's, so:

- melee and movement run on the new movement core at 125 Hz, not on the public server's melee at 40 Hz. Its melee
  settings (`sv_meleeTraceMethod`, `sv_meleeSolid`, `sv_meleeRangeMult`, `sv_hitCancelBlock`, `sv_blockedDrainPct`,
  `sv_stunTimeAccuracy`, `sv_requireNoAmmoEject`, `p_combatCalcMethod`) do not exist in these programs;
- these settings of the public server also do not exist here, so their lines in its rule files do nothing:
  `sv_respawnTimeEnter`, `sv_respawnTimeResign`, `sv_reconnectRespawnDelay` (respawn delays), `sv_buffPoolFillRate`
  (buff pools), `sv_allowEnemySameIP`, `sv_alertSameIp`, `svr_limitSameIp` (same address), `sv_joinTeamAuth`, and the
  `ruleset` vote with its three rules. The object field `hitBlock` (four objects) is ignored;
- the public server's bots are scripts (`sv_bots.py`); this package's own bot system stays off;
- a `duel_` or `ig_` map keeps your server's name and player limit. On the public server those maps set their own.

`sv_requireValidAuth` is 1 in `standard`, as on the public server: see "Only logged-in players".

One line in the log of an `ig_` map is expected: `WARNING! Object Spawn point for team 1 was not created properly.`
The instagib spawn point names a model file that is not part of the public server's game data either.

## Everyday commands

Replace `main` with your server's `NAME`.

```bash
systemctl status savage-drx-main          # is it running?
journalctl -u savage-drx-main -f          # its log
sudo systemctl stop savage-drx-main       # stop
sudo systemctl start savage-drx-main      # start
python3 tools/drx_query.py 127.0.0.1 11235    # ask it for name, map and players
sudo ./install.sh --list                  # all servers on this machine
```

## More than one server

Make a second settings file with another `NAME` and another `PORT`:

```bash
cp server.conf.example duels.conf
nano duels.conf
sudo ./install.sh --config duels.conf
```

The servers share the game data and the maps folder. Each has its own settings, logs, results and ban lists.

## Updating

```bash
git pull
sudo ./install.sh --restart
```

Run the second line once for every settings file. The build a server ran before the update is kept as its
fallback (see "A fresh process after every match").

## Changing rules

The rule settings are plain text files in `presets/<MODE>/`. For `kingdom`, `server_combined_features.cfg` lists
the feature switches, one per line, with a note on each; for `standard`, see "Which game it plays". Two ways to
change a rule:

- **Now, without a restart:** type the line in the admin console, for example `set sv_sim2 0`. It lasts until the
  next start.
- **For good:** put your lines in a file of your own and name it in `EXTRA_CFG`. It is read last, so it wins over
  the preset, and a `git pull` never overwrites it.

Do not edit the files under `/opt/savage-drx`: the installer writes them again at every install.

## Server rate (Hz)

Both setups run the game at 125 Hz. For another rate, put these four lines into a file of your own (here:
100 Hz), name that file in `EXTRA_CFG` in `server.conf`, and install again with `sudo ./install.sh --restart`:

```
set svr_gamefps 100
set svr_realfps 100
set svr_snapshotMaxHz 100
set svr_snapshotMaxNetFrames 100
```

`svr_gamefps` is the simulation rate, the server's Hz. `svr_realfps` is how often the server sends updates; keep
it the same number. The two snapshot lines cap what one player can receive, and the preset fixes them at 125, so
they must follow. Change the rate with a restart, not during a match. Only 125 Hz (and 83 Hz before it) has been
run on these programs; other rates are not tested.

## Only logged-in players

`MODE=standard` removes every player whose login is not confirmed, as the public server does. `MODE=kingdom` lets
guests play. To change either, put the line `set sv_requireValidAuth 1` (or `0`) into a file of your own, name
that file in `EXTRA_CFG` in `server.conf`, and install again. It stays through every update. (The public server's
`sv_joinTeamAuth` does not exist in these programs, and is not needed with this setting.)

On a registered server, add a second line to that file: `set sv_authSendServerId 1`. The server then names itself
when it asks the login service to confirm a player, and the service checks the login against your registration,
as it does for the public server's own programs. It is off unless you set it, because it has not yet been run
against the real login service from these programs. If players are refused after you switch it on,
`set sv_authSendServerId 0` in the admin console takes it back at once.

## Python scripts

The server can run the Python scripts of the public DRX server: the scripts' own check of every vote, the
custom votes (`/callvote custom camper | unban | outcome | april-fools | elect | enable-self-buffs |
disable-self-buffs | enable-buff-pools | disable-buff-pools`), the `!` chat commands (`!help`, `!discord`,
`!map`, `!find`, and the admin ones), `/ref python`, warm-up, the AFK check, the Discord link, and triggers.

| in `server.conf` | what it does |
|---|---|
| `PYTHON=on` | The scripts in this package's `python/` folder run. They are copied to the server at every `install.sh`. |
| `PYTHON=off` | No Python at all in the server. It runs natively only, like the official Kingdom servers. |
| `PYTHON_SCRIPTS=/your/folder` | Your own scripts instead (same layout as `python/`). The folder is used where it is: change a script or add one, and it is live from the next map on, without `install.sh`. |
| `PYTHON_SETTINGS=/your/scripts.ini` | Your own switches for the scripts. Copy `scripts.ini.example`, edit the copy. |

**Triggers.** Every `.py` file in `python/triggers` runs by itself: on every server frame the server calls its
`check()` and, when that returns 1, its `execute()`. Keep `check()` cheap. Ready-made ones are in `python/triggers/library`: copy one
up into `python/triggers` to switch it on. There is nothing to register.

**What changes for players when the scripts are on** (it is how the public server behaves):
- a player who is not logged in cannot chat ("You are not allowed to chat");
- votes are also checked by the scripts: a map vote is refused while a match is running or after commanders are
  elected, the same map cannot be voted twice in a row, and a map of another game type is refused;
- in warm-up the scripts change a player's unit and hand out items at every spawn (`IS_WARMUP_ENABLED` in
  `scripts.ini.example`; 0 switches that off).

That is why `server.conf.example` comes with `PYTHON=off`: a Kingdom server then plays exactly like the official
ones. Set `PYTHON=on` once and it stays on through every update.

**Accounts.** The scripts get a player's account number only after the login service has confirmed it. A player
who only claims a number is a guest to them. That goes for the accounts you put on the scripts' lists too
(`PYTHON_ADMIN_IDS`, `god_refs`, `normal_refs` in your copy of `scripts.ini.example`). It is always so when the
scripts run: there is no switch for it. How strictly a login is confirmed, and whether a guest may stay on the
server at all, are the two settings in "Only logged-in players" above: on a registered server set both.

**What the scripts do not decide on a standard server.** The next map, map downloads, match and duel results and
the restart after a match stay with the server's native programs, so they work the same on every server. The
installer therefore always writes the two result switches of the scripts as 0, and takes the server's identity
(name, port, address, registration, passwords) from `server.conf`, never from the scripts' settings.

**Where things go.** Scripts: `/opt/savage-drx/servers/NAME/python`. Their settings as the server reads them:
`.../runtime/config/config.ini`. Their logs: `.../home/logs/python`. Their ban lists (`banned_ips.cfg`,
`banned_words.cfg`): `.../access`, kept across updates.

**Switch them off while the server runs:** `set sv_python 0` in the admin console stops every call into the
scripts at once (`set sv_python 1` brings them back). To take Python out of the process, set `PYTHON=off` and
install again.

## A fresh process after every match

With `RESTART_AFTER_MATCH=1` (the default for a registered server) the server continues in a new process after
every match. This is how the Kingdom servers run: memory and timing stay as good as on the first map.
Players get a "server restarts" notice and are back in a few seconds without doing anything.

If the new process does not come up, the restart program starts the **fallback**: the build the server ran
before the last update. It then stays on the fallback and the service log says so. A fallback that fails too
stops the service with exit code 78, and the service does not start again by itself until you have had a look.

With `RESTART_AFTER_MATCH=0` the server is one process for all matches and none of this applies.

## Where things are

| path | what |
|---|---|
| `/opt/savage-drx/servers/NAME/` | one server: `runtime/` (programs and settings), `home/logs/`, `results/`, `access/` (ban lists) |
| `/opt/savage-drx/packages/` | the game data and programs, one folder per version |
| `/opt/savage-drx/world/` | the maps, shared by all servers. Put your own `.s2z` files here. |
| `/etc/systemd/system/savage-drx-NAME.service` | the service |
| `/etc/systemd/system/savage-drx-NAME-list.service` | the program that keeps the server in the public list |

The server runs as the account `savagedrx`, which has no login and no rights outside its own folders.

## Remove a server

```bash
sudo ./install.sh --remove main --yes
```

The results folder and the ban lists are kept in `/opt/savage-drx/removed/main/`.

## Where this comes from

The programs in `bin/` are built from the `server/` folder of the `savage-drx-core` repository.
`PACKAGE.json` names the source commit and the SHA-256 of every program; the installer checks them before
it installs anything.
