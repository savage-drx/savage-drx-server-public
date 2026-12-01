#!/usr/bin/env python3
"""Savage DRX standard server - installer.

    sudo ./install.sh                         install or update the server described in ./server.conf
    sudo ./install.sh --config other.conf     the same for another settings file (one file per server)
    sudo ./install.sh --check                 only check the settings file and this package; changes nothing
    sudo ./install.sh --restart               update a server that is running (stops it, updates, starts it)
    sudo ./install.sh --foreground            no service: run the server in this terminal (Ctrl+C stops it)
    sudo ./install.sh --list                  the servers installed on this machine
    sudo ./install.sh --remove NAME --yes     remove a server (its results folder and ban lists are kept)

Other options: --no-start (install, do not start), --maps-from DIR (take map files from a folder instead of the
internet), --prefix DIR (install somewhere else than /opt/savage-drx), --no-packages, --no-sysctl.

Nothing here is tied to a port, an address or a machine: every such value comes from the settings file.
This installer is Python. What runs afterwards is the native server and its native helper programs; with PYTHON=on
in the settings file the server also loads its Python add-on and runs the scripts (votes, chat commands, triggers).
"""
import argparse
import configparser
import hashlib
import io
import json
import os
from pathlib import Path
import pwd
import re
import shutil
import subprocess
import sys
import urllib.request

PACKAGE = Path(__file__).resolve().parent.parent
ACCOUNT = 'savagedrx'
CODE = ('silverback.bin', 'game/game64.so', 'game/retro-native-map', 'game/retro-native-results', 'game/retro-native-restart')
ACCESS = ('XR_refs.cfg', 'banlist.cfg', 'bans.cfg', 'buddies.cfg')      # written by the running server: kept across updates
PACKAGES = ['ca-certificates', 'iproute2', 'libcurl4t64', 'libssl3t64', 'libxml2', 'zlib1g', 'libstdc++6']
MAPS_REPOSITORY = 'https://github.com/savage-drx/savage-drx-maps.git'
# The Python add-on (PYTHON=on): its run-time libraries, and the lists the scripts keep in <game>/config
PYTHON_LIBS = ('libpython3.7m.so.1.0', 'libssl.so.1.1', 'libcrypto.so.1.1')
PYTHON_LISTS = ('banned_ips.cfg', 'banned_words.cfg', 'world_list.cfg')
PYTHON_PACKAGES = ['libffi8']


class Refused(Exception):
    pass


def sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as stream:
        for block in iter(lambda: stream.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def write(path, text, mode=0o644, owner=None):
    path = Path(path)
    temporary = path.with_name(path.name + '.new')
    temporary.write_bytes(text.encode('latin-1'))
    temporary.chmod(mode)
    if owner:
        os.chown(temporary, *owner)
    temporary.replace(path)


def run(*args, **kwargs):
    return subprocess.run([str(a) for a in args], check=True, **kwargs)


def data_folder(mode, package=None):
    """The game data a setup plays: the folder named in presets/<mode>/data, or "game"."""
    marker = (package or PACKAGE) / 'presets' / mode / 'data'
    name = marker.read_text().strip() if marker.is_file() else 'game'
    if not re.fullmatch(r'[a-z][a-z0-9-]{0,31}', name):
        raise Refused('presets/%s/data does not name a data folder.' % mode)
    return name


def data_folders(package=None):
    """Every game data folder some setup of the package plays."""
    root = (package or PACKAGE) / 'presets'
    return sorted({'game'} | {data_folder(p.name, package) for p in root.iterdir() if (p / 'autoexec.cfg').is_file()})


# ---------------------------------------------------------------------------------------------- the settings file
SETTINGS = {       # key: (default, pattern, what a wrong value is told)
    'NAME': (None, r'[a-z0-9][a-z0-9-]{0,23}', 'a short name: small letters, digits and dashes, at most 24'),
    'MODE': ('standard', r'[a-z0-9_-]{1,24}', 'the name of a folder in presets/ (standard or kingdom)'),
    'PORT': (None, r'[0-9]{4,5}', 'a port number from 1024 to 65535'),
    'PUBLIC_ADDRESS': (None, r'[A-Za-z0-9.-]{1,63}', 'the IPv4 address or host name players connect to'),
    'SERVER_NAME': (None, r'[^";$#\\]{1,120}', 'the name shown in the server list (no " ; $ # \\ characters)'),
    'ADMIN_PASSWORD': (None, r'[^\s";$#\\]{12,64}', 'at least 12 characters, no spaces, none of " ; $ # \\'),
    'SERVER_ID': ('', r'[0-9]{0,9}', 'the number of your server registration at savagedrx.com'),
    'SERVER_TOKEN': ('', r'[^\s";$#\\]{0,512}', 'the token of your server registration'),
    'LISTED': ('', r'[01]?', '1 = shown in the public server list, 0 = not shown'),
    'RESTART_AFTER_MATCH': ('', r'[01]?', '1 = a fresh server process after every match, 0 = one process'),
    'MAX_PLAYERS': ('80', r'[0-9]{1,3}', 'a number from 2 to 128'),
    'START_MAP': ('eden2', r'[A-Za-z0-9_!-]{1,64}', 'the name of a map file without .s2z'),
    'MOTD': ('', r'[^";$#\\]{0,200}', 'one line of text (no " ; $ # \\ characters)'),
    'RULES_URL': ('', r'[^\s";$#\\]{0,200}', 'a web address without the http:// part, or empty'),
    'JOIN_PASSWORD': ('', r'[^\s";$#\\]{0,64}', 'no spaces, none of " ; $ # \\'),
    'VIP_PASSWORD': ('', r'[^\s";$#\\]{0,64}', 'no spaces, none of " ; $ # \\'),
    'REFEREE_PASSWORD': ('', r'[^\s";$#\\]{0,64}', 'no spaces, none of " ; $ # \\'),
    'GODREF_PASSWORD': ('', r'[^\s";$#\\]{0,64}', 'no spaces, none of " ; $ # \\'),
    'GODREF_ACCOUNTS': ('', r'[0-9 ]{0,400}', 'account numbers separated by spaces'),
    'GOLD_NAME_ACCOUNTS': ('', r'[0-9,]{0,400}', 'account numbers separated by commas'),
    'MAPS': ('official', r'(official|none)', '"official" (all maps of the official maps repository) or "none"'),
    'MAP_URL': ('https://savagedrx.com/public/world', r'https?://[^\s";$#\\]{1,200}', 'a web address starting with https://'),
    'ENGINE_CPU': ('', r'[0-9]{0,3}', 'a CPU number, or empty'),
    'HELPER_CPU': ('', r'[0-9]{0,3}', 'a CPU number, or empty'),
    'NET_CPU': ('', r'[0-9]{0,3}', 'a CPU number, or empty'),
    'READY_ADDRESS': ('', r'[0-9.]{0,15}', 'an IPv4 address, or empty'),
    'EXTRA_CFG': ('', r'[^"\n]{0,400}', 'the path of a file with your own set lines, or empty'),
    'PYTHON': ('off', r'(on|off)', '"on" (run the Python scripts) or "off"'),
    'PYTHON_SCRIPTS': ('', r'[^"\n]{0,400}', 'the path of your own scripts folder, or empty'),
    'PYTHON_SETTINGS': ('', r'[^"\n]{0,400}', 'the path of your own copy of scripts.ini.example, or empty'),
}


def read_settings(path):
    path = Path(path)
    if not path.is_file():
        raise Refused('Settings file not found: %s\nCopy server.conf.example to server.conf and fill it in.' % path)
    rows = {}
    for number, line in enumerate(path.read_text(encoding='utf-8-sig').splitlines(), 1):
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        m = re.fullmatch(r'([A-Z_]+)\s*=\s*(.*)', line)
        if not m or m[1] not in SETTINGS:
            raise Refused('%s line %d: not a known setting. Lines look like NAME=value.' % (path.name, number))
        value = m[2].strip()
        if len(value) >= 2 and value[0] == value[-1] == '"':
            value = value[1:-1]
        if m[1] in rows:
            raise Refused('%s line %d: %s is set twice.' % (path.name, number, m[1]))
        if not value.isascii():
            raise Refused('%s line %d: %s has a character outside plain ASCII.' % (path.name, number, m[1]))
        rows[m[1]] = value
    for key, (default, pattern, told) in SETTINGS.items():
        if key not in rows or (rows[key] == '' and default not in (None, '')):
            if default is None:
                raise Refused('%s: %s is missing (%s).' % (path.name, key, told))
            rows[key] = default
        if 'CHANGE_ME' in rows[key] or not re.fullmatch(pattern, rows[key]):
            raise Refused('%s: %s is not valid: it must be %s.' % (path.name, key, told))
    if not 1024 <= int(rows['PORT']) <= 65535:
        raise Refused('PORT must be from 1024 to 65535.')
    if not 2 <= int(rows['MAX_PLAYERS']) <= 128:
        raise Refused('MAX_PLAYERS must be from 2 to 128.')
    if bool(rows['SERVER_ID']) != bool(rows['SERVER_TOKEN']):
        raise Refused('SERVER_ID and SERVER_TOKEN belong together: give both, or leave both empty.')
    registered = bool(rows['SERVER_ID'])
    if rows['LISTED'] == '':
        rows['LISTED'] = '1' if registered else '0'
    if rows['LISTED'] == '1' and not registered:
        raise Refused('LISTED=1 needs SERVER_ID and SERVER_TOKEN (register the server at savagedrx.com first).')
    if rows['RESTART_AFTER_MATCH'] == '':
        rows['RESTART_AFTER_MATCH'] = '1' if registered else '0'
    if rows['RESTART_AFTER_MATCH'] == '1' and not registered:
        raise Refused('RESTART_AFTER_MATCH=1 needs SERVER_ID and SERVER_TOKEN: the restart waits for the results program, '
                      'which only runs for a registered server.')
    if bool(rows['ENGINE_CPU']) != bool(rows['HELPER_CPU']):
        raise Refused('ENGINE_CPU and HELPER_CPU belong together: give both, or leave both empty.')
    cpus = os.cpu_count() or 1
    for key in ('ENGINE_CPU', 'HELPER_CPU', 'NET_CPU'):
        if rows[key] and int(rows[key]) >= cpus:
            raise Refused('%s=%s: this machine has CPUs 0 to %d.' % (key, rows[key], cpus - 1))
    if rows['ENGINE_CPU'] and rows['ENGINE_CPU'] == rows['HELPER_CPU']:
        raise Refused('ENGINE_CPU and HELPER_CPU must be two different CPUs.')
    if not (PACKAGE / 'presets' / rows['MODE'] / 'autoexec.cfg').is_file():
        modes = sorted(p.name for p in (PACKAGE / 'presets').iterdir() if (p / 'autoexec.cfg').is_file())
        raise Refused('MODE=%s: this package has no such preset. It has: %s.' % (rows['MODE'], ', '.join(modes)))
    folder = data_folder(rows['MODE'])
    if not (PACKAGE / folder / 'models').is_dir() or not (PACKAGE / folder / 'script').is_dir():
        raise Refused('MODE=%s plays the game data in %s/, and this package does not have it. Download the whole package.' % (rows['MODE'], folder))
    if rows['EXTRA_CFG'] and not Path(rows['EXTRA_CFG']).is_file():
        raise Refused('EXTRA_CFG: file not found: ' + rows['EXTRA_CFG'])
    if rows['PYTHON'] == 'on':
        missing = [n for n in ['bin/drx-python.so', 'scripts.ini.example'] + ['libs/' + l for l in PYTHON_LIBS] if not (PACKAGE / n).is_file()]
        if missing:
            raise Refused('PYTHON=on, but this package has no Python add-on (missing: %s).' % ', '.join(missing))
        scripts = Path(rows['PYTHON_SCRIPTS']) if rows['PYTHON_SCRIPTS'] else PACKAGE / 'python'
        if not (scripts / 'sv_events.py').is_file() or not (scripts / 'lib' / 'python37.zip').is_file():
            raise Refused('%s is not a scripts folder: it must hold sv_events.py and lib/python37.zip\n'
                          '(the layout of the python folder of this package).' % scripts)
        if rows['PYTHON_SETTINGS'] and not Path(rows['PYTHON_SETTINGS']).is_file():
            raise Refused('PYTHON_SETTINGS: file not found: ' + rows['PYTHON_SETTINGS'])
        scripts_ini(rows)      # refuses a settings file the scripts could not read
    elif rows['PYTHON_SCRIPTS'] or rows['PYTHON_SETTINGS']:
        raise Refused('PYTHON_SCRIPTS and PYTHON_SETTINGS need PYTHON=on.')
    return rows


def identity_text(rows, base):
    """The one cfg file that makes this server this server. Executed last, at start and at every map load."""
    q = lambda v: '"%s"' % v
    lines = ['// Written by the installer from server.conf. Do not edit: change server.conf and run install.sh again.',
             'set svr_port ' + q(rows['PORT']),
             'set svr_hostname ' + q(rows['PUBLIC_ADDRESS']),
             'set svr_name ' + q(rows['SERVER_NAME']),
             'set svr_broadcast ' + q(rows['LISTED']),
             'set default_world ' + q(rows['START_MAP']),
             'set svr_maxclients ' + q(rows['MAX_PLAYERS']),
             'set svr_mapurl ' + q(rows['MAP_URL']),
             'set sv_authid ' + q(rows['SERVER_ID'] or '0'),
             'set sv_authtoken ' + q(rows['SERVER_TOKEN']),
             'set svr_adminPassword ' + q(rows['ADMIN_PASSWORD']),
             'set svr_password ' + q(rows['JOIN_PASSWORD']),
             'set svr_PasswordVIP ' + q(rows['VIP_PASSWORD']),
             'set svr_PasswordNoVIP ' + q(rows['JOIN_PASSWORD']),
             'set sv_refereePassword ' + q(rows['REFEREE_PASSWORD']),
             'set sv_refGodPassword ' + q(rows['GODREF_PASSWORD']),
             'set sv_permanentGodRefUIDs ' + q(rows['GODREF_ACCOUNTS']),
             'set sv_vipGoldUIDs ' + q(rows['GOLD_NAME_ACCOUNTS']),
             'set svr_rules ' + q(rows['RULES_URL']),
             'set sv_motd1 ' + q(rows['MOTD']),
             'set svr_asyncNetPumpCPU ' + q(rows['NET_CPU'] or '-1'),
             'set sv_nativeResultsSpool ' + q(str(base / 'results')),
             'set cfg_autosave 0']
    if rows['EXTRA_CFG']:
        lines.append('exec /server_extra.cfg')
    return '\n'.join(lines) + '\n'


# Settings that server.conf decides. The scripts set every key of [Silverback_General] as a server setting again
# and again while the server runs, so a second copy of one of these there would fight the settings file.
OWNED_BY_SERVER_CONF = ('svr_port', 'svr_hostname', 'svr_name', 'svr_broadcast', 'default_world', 'svr_maxclients', 'svr_mapurl',
                        'sv_authid', 'sv_authtoken', 'svr_adminpassword', 'svr_password', 'svr_passwordvip', 'svr_passwordnovip',
                        'sv_refereepassword', 'sv_refgodpassword', 'sv_permanentgodrefuids', 'sv_vipgolduids', 'svr_rules',
                        'svr_asyncnetpumpcpu', 'sv_nativeresultsspool', 'cfg_autosave')


def scripts_ini(rows):
    """The settings file the scripts read (config/config.ini beside the game folder): the package's defaults, the
    admin's own file on top, and the values that belong to server.conf put in last."""
    config = configparser.RawConfigParser(strict=False, allow_no_value=True)
    config.optionxform = str
    sources = [PACKAGE / 'scripts.ini.example'] + ([Path(rows['PYTHON_SETTINGS'])] if rows['PYTHON_SETTINGS'] else [])
    try:
        for source in sources:
            config.read_string(source.read_text(encoding='utf-8-sig'), str(source))
    except (configparser.Error, UnicodeError) as error:
        raise Refused('The scripts settings file cannot be read: %s' % str(error).splitlines()[0])
    for section in ('Silverback_General', 'Silverback_Referees', 'Python_Referees', 'Silverback_Server_Registration', 'Credentials', 'Python_Stats'):
        if not config.has_section(section):
            config.add_section(section)
    for key in list(config.options('Silverback_General')):
        if key.lower() in OWNED_BY_SERVER_CONF or (key.lower() == 'sv_motd1' and rows['MOTD']):
            config.remove_option('Silverback_General', key)
    for key in list(config.options('Silverback_Server_Registration')):
        config.remove_option('Silverback_Server_Registration', key)
    for key in list(config.options('Credentials')):
        if key.lower() in OWNED_BY_SERVER_CONF:
            config.remove_option('Credentials', key)
    config.set('Credentials', 'svr_password', rows['JOIN_PASSWORD'])
    config.set('Credentials', 'svr_PasswordVIP', rows['VIP_PASSWORD'])
    config.set('Credentials', 'sv_refereePassword', rows['REFEREE_PASSWORD'])
    config.set('Credentials', 'sv_refGodPassword', rows['GODREF_PASSWORD'])
    # match and duel results are sent by the native results program on every standard server
    for key in list(config.options('Python_Stats')):
        if key.lower() in ('stats_endgame_publisher_enabled', 'stats_duels_publisher_enabled'):
            config.remove_option('Python_Stats', key)
    config.set('Python_Stats', 'STATS_ENDGAME_PUBLISHER_ENABLED', '0')
    config.set('Python_Stats', 'STATS_DUELS_PUBLISHER_ENABLED', '0')
    for section in config.sections():
        for key, value in config.items(section):
            if value is None:
                config.set(section, key, '')
    out = io.StringIO()
    out.write('; Written by the installer from %s and server.conf.\n; Do not edit: change those and run install.sh again.\n\n'
              % ' + '.join(s.name for s in sources))
    config.write(out)
    text = out.getvalue()
    try:
        text.encode('latin-1')
    except UnicodeError:
        raise Refused('The scripts settings file has a character outside Latin-1.')
    return text


# ---------------------------------------------------------------------------------------------- the package
def package_info():
    info = json.loads((PACKAGE / 'PACKAGE.json').read_text())
    for name, expected in info['bin'].items():
        if sha(PACKAGE / 'bin' / name) != expected:
            raise Refused('This package is damaged: bin/%s is not the file PACKAGE.json names. Download it again.' % name)
    for name, expected in info.get('libs', {}).items():
        if not (PACKAGE / 'libs' / name).is_file() or sha(PACKAGE / 'libs' / name) != expected:
            raise Refused('This package is damaged: libs/%s is not the file PACKAGE.json names. Download it again.' % name)
    if not (PACKAGE / 'game' / 'models').is_dir() or not (PACKAGE / 'game' / 'script').is_dir():
        raise Refused('This package has no game data (game/models, game/script). Download the whole package.')
    return info


def sealed(directory):
    """The restart program trusts only folders that nobody but root can change, all the way up."""
    for d in (directory, *directory.parents):
        st = d.lstat()
        if d.is_symlink() or st.st_uid != 0 or st.st_mode & 0o022:
            raise Refused('%s must belong to root and must not be writable by others (it is %s, mode %o).\n'
                          'Pick another place with --prefix, or fix that folder.' % (d, pwd.getpwuid(st.st_uid).pw_name, st.st_mode & 0o777))


def install_package(prefix, info):
    """A root-owned copy of the game data and programs, one folder per build, shared by all servers on the machine."""
    target = prefix / 'packages' / info['id']
    if (target / 'COMPLETE').is_file():
        return target
    print('Copying the game data to %s ...' % target, flush=True)
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True, mode=0o755)
    for name in ['bin', 'presets'] + [f for f in data_folders() if (PACKAGE / f).is_dir()] + (['libs'] if (PACKAGE / 'libs').is_dir() else []):
        shutil.copytree(PACKAGE / name, target / name, symlinks=False)
    shutil.copyfile(PACKAGE / 'PACKAGE.json', target / 'PACKAGE.json')
    for root, dirs, files in os.walk(target):
        os.chown(root, 0, 0)
        os.chmod(root, 0o755)
        for name in files:
            p = os.path.join(root, name)
            os.chown(p, 0, 0)
            os.chmod(p, 0o755 if Path(root).name in ('bin', 'libs') else 0o644)
    (target / 'COMPLETE').write_text('ok\n')
    return target


def account():
    try:
        return pwd.getpwnam(ACCOUNT)
    except KeyError:
        run('useradd', '--system', '--user-group', '--no-create-home', '--home-dir', '/nonexistent', '--shell', '/usr/sbin/nologin', ACCOUNT)
        return pwd.getpwnam(ACCOUNT)


def maps(prefix, rows, user, maps_from):
    world = prefix / 'world'
    if not world.exists():
        world.mkdir(mode=0o755)
    have = lambda: any(world.glob('*.s2z'))
    if maps_from:
        source = Path(maps_from)
        copied = 0
        for p in list(source.glob('*.s2z')) + list(source.glob('*_overhead.jpg')):
            if not (world / p.name).exists():
                shutil.copyfile(p, world / p.name)
                copied += 1
        print('Maps: %d file(s) copied from %s.' % (copied, source))
    elif rows['MAPS'] == 'official' and not have():
        print('Maps: downloading the official maps repository (about 300 MB) ...', flush=True)
        if not shutil.which('git'):
            run('apt-get', 'install', '-y', 'git')
        try:
            run('git', 'clone', '--depth', '1', MAPS_REPOSITORY, world / '.download')
        except subprocess.CalledProcessError:
            raise Refused('The maps download failed. Check the internet connection and run install.sh again,\n'
                          'or put your map files into a folder and use --maps-from <folder>.')
        for p in (world / '.download').iterdir():
            if p.name != '.git' and not (world / p.name).exists():
                p.replace(world / p.name)
        shutil.rmtree(world / '.download')
    start = world / (rows['START_MAP'] + '.s2z')
    if not start.is_file():
        url = rows['MAP_URL'].rstrip('/') + '/' + start.name
        print('Maps: %s is not there yet, downloading %s' % (start.name, url), flush=True)
        try:
            with urllib.request.urlopen(url, timeout=60) as reply:
                data = reply.read(64 * 1024 * 1024)
            if data[:2] != b'PK':
                raise OSError('not a map archive')
            start.write_bytes(data)
        except OSError as error:
            raise Refused('The start map %s is missing and could not be downloaded (%s).\n'
                          'Put it into %s, or choose another START_MAP.' % (start.name, error, world))
    # the server downloads maps it does not have yet, so its account owns the map folder
    os.chown(world, user.pw_uid, user.pw_gid)
    for p in world.iterdir():
        if p.is_file() and p.stat().st_uid != user.pw_uid:
            os.chown(p, user.pw_uid, user.pw_gid)
    return world


# ---------------------------------------------------------------------------------------------- one server
def build_root(root, data, base, rows, world, user, label, restart):
    """runtime/ or fallback/: its own copies of the programs, its own cfg files, links to the shared game data."""
    # an older build kept as the fallback pair may have no Python add-on: it then runs without the scripts
    python = rows['PYTHON'] == 'on' and (data / 'bin' / 'drx-python.so').is_file() and (data / 'libs').is_dir()
    game_data = data / data_folder(rows['MODE'], data)      # the game data this setup plays
    if root.exists():
        shutil.rmtree(root)
    (root / 'game').mkdir(parents=True, mode=0o755)
    shutil.copyfile(data / 'bin' / 'silverback.bin', root / 'silverback.bin')
    for name in ('game64.so', 'retro-native-map', 'retro-native-results', 'retro-native-restart'):
        shutil.copyfile(data / 'bin' / name, root / 'game' / name)
    for rel in CODE:
        (root / rel).chmod(0o555)
    preset = data / 'presets' / rows['MODE']
    for p in sorted(preset.iterdir()):
        if p.is_file() and p.name != 'data':        # "data" only names the setup's data folder
            shutil.copyfile(p, root / 'game' / p.name)
            (root / 'game' / p.name).chmod(0o644)
    startup = root / 'game' / 'startup.cfg'
    text = startup.read_bytes().decode('latin-1') if startup.is_file() else ''
    write(startup, text + '\n// the port must be known before the first map loads\nsetsave svr_port "%s"\n' % rows['PORT'])
    write(root / 'game' / 'server_identity.cfg', identity_text(rows, base), 0o640, (0, user.pw_gid))
    if rows['EXTRA_CFG']:
        shutil.copyfile(rows['EXTRA_CFG'], root / 'game' / 'server_extra.cfg')
        os.chown(root / 'game' / 'server_extra.cfg', 0, user.pw_gid)
        (root / 'game' / 'server_extra.cfg').chmod(0o640)
    if not (root / 'game' / 'XR.cfg').is_file():
        write(root / 'game' / 'XR.cfg', '// Server settings read at every map load. This server keeps them in autoexec.cfg.\n')
    for name in ACCESS:
        (root / 'game' / name).symlink_to(base / 'access' / name)
    if python:
        # The Game loads the add-on when it finds it, and the python folder, beside game64.so. The add-on finds
        # its libraries in ../libs; the scripts read ../config/config.ini and keep their lists in config/.
        shutil.copyfile(data / 'bin' / 'drx-python.so', root / 'game' / 'drx-python.so')
        (root / 'game' / 'drx-python.so').chmod(0o555)
        (root / 'game' / 'python').symlink_to(base / 'python')
        (root / 'libs').symlink_to(data / 'libs')
        (root / 'config').mkdir(mode=0o755)
        write(root / 'config' / 'config.ini', scripts_ini(rows), 0o640, (0, user.pw_gid))
        (root / 'game' / 'config').mkdir(mode=0o755)
        for name in PYTHON_LISTS:
            (root / 'game' / 'config' / name).symlink_to(base / 'access' / name)
        for p in (sorted((game_data / 'config').iterdir()) if (game_data / 'config').is_dir() else []):
            if p.name not in PYTHON_LISTS:
                (root / 'game' / 'config' / p.name).symlink_to(p)
    (root / 'game' / 'world').symlink_to(world)
    (root / 'game' / 'logs').symlink_to(base / 'home' / 'logs')
    (root / 'logs').symlink_to(base / 'home' / 'logs')
    for p in sorted(game_data.iterdir()):
        if not (root / 'game' / p.name).exists() and not (root / 'game' / p.name).is_symlink():
            (root / 'game' / p.name).symlink_to(p)
    if restart:
        # the view the restart program starts a replacement process in: links only, plus two files it writes itself
        view = root / 'restart37-view'
        (view / 'game').mkdir(parents=True, mode=0o755)
        for p in root.iterdir():
            if p.name not in ('game', 'restart37-view'):
                (view / p.name).symlink_to(p)
        for p in (root / 'game').iterdir():
            if p.name != 'XR.cfg':
                (view / 'game' / p.name).symlink_to(root / 'game' / p.name)
        (view / 'game' / 'XR.cfg').symlink_to(base / 'state' / (label + '-XR.cfg'))
        (view / 'game' / 'restart37_bootstrap.cfg').symlink_to(base / 'state' / (label + '-bootstrap.cfg'))


def service_environment(rows, base):
    env = {'HOME': base / 'home', 'XDG_CONFIG_HOME': base / 'home', 'TMPDIR': base / 'home' / 'tmp'}
    if rows['ENGINE_CPU']:
        env['DRX_ENGINE_CPU'] = rows['ENGINE_CPU']
        env['DRX_HELPER_CPU'] = rows['HELPER_CPU']
    if rows['READY_ADDRESS']:
        env['DRX_READY_ADDRESS'] = rows['READY_ADDRESS']
    return {k: str(v) for k, v in env.items()}


def start_command(rows, base):
    if rows['RESTART_AFTER_MATCH'] == '1':
        return [str(base / 'runtime' / 'game' / 'retro-native-restart'), '--run', str(base / 'manifest')]
    command = [str(base / 'runtime' / 'silverback.bin'),
               'set homedir %s/;set rootdir %s/game/;set sys_allowSymLinks 1' % (base / 'home', base / 'runtime')]
    return (['/usr/bin/taskset', '-c', rows['ENGINE_CPU']] if rows['ENGINE_CPU'] else []) + command


def install_server(prefix, rows, info, data, world, user):
    base = prefix / 'servers' / rows['NAME']
    restart = rows['RESTART_AFTER_MATCH'] == '1'
    if not re.fullmatch(r'[A-Za-z0-9/_.-]+', str(base)):
        raise Refused('The install folder may only have letters, digits and / _ . - in its path: %s' % base)
    marker = base / 'installed.json'
    if base.exists() and not marker.is_file():
        raise Refused('%s exists but was not made by this installer. Choose another NAME.' % base)
    previous = json.loads(marker.read_text()) if marker.is_file() else {}
    base.mkdir(parents=True, exist_ok=True, mode=0o755)
    sealed(base)
    for name in ('home', 'home/logs', 'home/tmp', 'home/.savage', 'state', 'results', 'access'):
        (base / name).mkdir(mode=0o700, exist_ok=True)
        os.chown(base / name, user.pw_uid, user.pw_gid)
        (base / name).chmod(0o700)
    (base / 'access').chmod(0o755)
    for name in ACCESS:
        if not (base / 'access' / name).exists():
            write(base / 'access' / name, '// Access / moderation list of this server. The running server writes it.\n', 0o644, (user.pw_uid, user.pw_gid))
    python = rows['PYTHON'] == 'on'
    scripts = base / 'python'
    if scripts.is_symlink():
        scripts.unlink()
    elif scripts.exists():
        shutil.rmtree(scripts)
    if python:
        if rows['PYTHON_SCRIPTS']:
            # the admin's own folder, used where it is: a script changed or added there is live at the next map
            scripts.symlink_to(Path(rows['PYTHON_SCRIPTS']).resolve())
        else:
            shutil.copytree(PACKAGE / 'python', scripts, symlinks=False, ignore=shutil.ignore_patterns('__pycache__'))
            for folder, _, files in os.walk(scripts):
                os.chown(folder, 0, 0)
                os.chmod(folder, 0o755)
                for name in files:
                    os.chown(os.path.join(folder, name), 0, 0)
                    os.chmod(os.path.join(folder, name), 0o644)
        (base / 'home' / 'logs' / 'python').mkdir(mode=0o700, exist_ok=True)
        os.chown(base / 'home' / 'logs' / 'python', user.pw_uid, user.pw_gid)
        for name in PYTHON_LISTS:
            if not (base / 'access' / name).exists():
                write(base / 'access' / name, '', 0o644, (user.pw_uid, user.pw_gid))
    build_root(base / 'runtime', data, base, rows, world, user, 'selected', restart)
    if restart:
        # the pair to fall back to when a new process does not come up after a match: the build this server ran
        # before this update while that build is still on the machine, otherwise the same build
        old = prefix / 'packages' / previous.get('package', info['id'])
        fallback_data = old if (old / 'COMPLETE').is_file() and (old / 'presets' / rows['MODE']).is_dir() else data
        build_root(base / 'fallback', fallback_data, base, rows, world, user, 'recovery', True)
        digest = lambda root, rel: sha(root / rel)
        fields = dict(version='1', port=rows['PORT'], continuous='1', runtime=str(base / 'runtime'), fallback=str(base / 'fallback'),
                      state=str(base / 'state'), home=str(base / 'home'), spool=str(base / 'results'))
        for key_prefix, root in (('', base / 'runtime'), ('fallback_', base / 'fallback')):
            for key, rel in (('engine', 'silverback.bin'), ('game', 'game/game64.so'), ('results', 'game/retro-native-results')):
                fields[key_prefix + key] = digest(root, rel)
        fields['deployment'] = hashlib.sha256(('%s|%s|%s|%s' % (rows['NAME'], rows['PORT'], fields['engine'], fields['game'])).encode()).hexdigest()
        order = ('version', 'port', 'continuous', 'deployment', 'runtime', 'fallback', 'state', 'home', 'spool', 'engine', 'game',
                 'results', 'fallback_engine', 'fallback_game', 'fallback_results')
        write(base / 'manifest', ''.join('%s=%s\n' % (k, fields[k]) for k in order))
        # a finished or failed fallback of an earlier build must not decide how this build starts
        for name in ('consumed', 'recovered', 'failed'):
            if (base / 'state' / name).exists():
                (base / 'state' / name).rename(base / 'state' / ('%s.before-update-%s' % (name, info['id'])))
    else:
        for name in ('fallback', 'manifest'):
            p = base / name
            if p.is_dir():
                shutil.rmtree(p)
            elif p.exists():
                p.unlink()
    listed = rows['LISTED'] == '1'
    (base / 'bin').mkdir(exist_ok=True, mode=0o755)
    shutil.copyfile(data / 'bin' / 'retro-native-heartbeat', base / 'bin' / 'retro-native-heartbeat.new')
    (base / 'bin' / 'retro-native-heartbeat.new').chmod(0o555)
    (base / 'bin' / 'retro-native-heartbeat.new').replace(base / 'bin' / 'retro-native-heartbeat')
    if listed:
        env = dict(HEARTBEAT_AUTH_ID=rows['SERVER_ID'], HEARTBEAT_AUTH_TOKEN=rows['SERVER_TOKEN'], HEARTBEAT_HOST_NAME=rows['PUBLIC_ADDRESS'],
                   HEARTBEAT_PORT=rows['PORT'], HEARTBEAT_GAME_TYPE='RTSS', HEARTBEAT_DESCRIPTION=rows['MOTD'], HEARTBEAT_INTERVAL='15')
        if rows['HELPER_CPU']:
            env['DRX_HELPER_CPU'] = rows['HELPER_CPU']
        write(base / 'heartbeat.env', ''.join('%s=%s\n' % kv for kv in env.items()), 0o600)
    elif (base / 'heartbeat.env').exists():
        (base / 'heartbeat.env').unlink()
    checks = [(rel, None) for rel in CODE if rel != 'game/retro-native-restart' or restart]
    if python:
        checks.append(('libs/libpython3.7m.so.1.0', str(base / 'runtime' / 'libs')))
    for rel, library_path in checks:
        result = subprocess.run(['ldd', str(base / 'runtime' / rel)], capture_output=True, text=True,
                                env=dict(os.environ, LD_LIBRARY_PATH=library_path) if library_path else None)
        if result.returncode or 'not found' in result.stdout:
            raise Refused('A program cannot find a system library it needs: %s\n%s\nInstall the missing package and run install.sh again.'
                          % (rel, '\n'.join(l for l in result.stdout.splitlines() if 'not found' in l)))
    write(marker, json.dumps(dict(name=rows['NAME'], mode=rows['MODE'], port=int(rows['PORT']), package=info['id'], restart=restart,
                                  listed=listed, python=python, previous_package=previous.get('package')), indent=1) + '\n')
    return base


# ---------------------------------------------------------------------------------------------- the services
def unit_names(name):
    return 'savage-drx-%s.service' % name, 'savage-drx-%s-list.service' % name


def unit_texts(rows, base):
    env = ''.join('Environment=%s=%s\n' % kv for kv in service_environment(rows, base).items())
    command = start_command(rows, base)
    quoted = ' '.join('"%s"' % a if ' ' in a else a for a in command)
    main, heartbeat = unit_names(rows['NAME'])
    server = ('[Unit]\nDescription=Savage DRX server %s (port %s)\nAfter=network-online.target\nWants=network-online.target\n'
              'StartLimitIntervalSec=120\nStartLimitBurst=3\n\n[Service]\nType=simple\nUser=%s\nGroup=%s\n'
              'WorkingDirectory=%s\n%sExecStart=%s\nRestart=on-failure\nRestartSec=5\n'
              '# 78 = the restart program refused to go on (a file changed under it, or a failed restart needs a look)\n'
              'RestartPreventExitStatus=78\nTimeoutStopSec=45\nUMask=0077\nNoNewPrivileges=true\nLimitNOFILE=65536\n\n'
              '[Install]\nWantedBy=multi-user.target\n') % (rows['NAME'], rows['PORT'], ACCOUNT, ACCOUNT, base / 'runtime', env, quoted)
    listing = ('[Unit]\nDescription=Savage DRX server %s: public server list\nAfter=%s network-online.target\nPartOf=%s\n\n'
               '[Service]\nType=simple\nUser=%s\nGroup=%s\nEnvironmentFile=%s\nExecStart=%s\nRestart=always\nRestartSec=5\n'
               'UMask=0077\nNoNewPrivileges=true\n\n[Install]\nWantedBy=%s\n') % (
        rows['NAME'], main, main, ACCOUNT, ACCOUNT, base / 'heartbeat.env', base / 'bin' / 'retro-native-heartbeat', main)
    return server, listing


def have_systemd():
    return Path('/run/systemd/system').is_dir()


def active(unit):
    return have_systemd() and subprocess.run(['systemctl', 'is-active', '--quiet', unit]).returncode == 0


def port_owner(port):
    out = subprocess.run(['ss', '-H', '-lunp', 'sport = :%s' % port], capture_output=True, text=True).stdout.strip()
    return out


# ---------------------------------------------------------------------------------------------- commands
def cmd_list(prefix):
    servers = prefix / 'servers'
    rows = sorted(servers.glob('*/installed.json')) if servers.is_dir() else []
    if not rows:
        print('No Savage DRX server is installed under %s.' % prefix)
    for marker in rows:
        d = json.loads(marker.read_text())
        state = 'running' if active(unit_names(d['name'])[0]) else 'stopped'
        print('%-24s port %-5d mode %-10s build %s  %s%s%s' % (d['name'], d['port'], d['mode'], d['package'], state,
                                                                '  (restarts after every match)' if d.get('restart') else '',
                                                                '  (Python scripts)' if d.get('python') else ''))


def cmd_remove(prefix, name, yes):
    base = prefix / 'servers' / name
    if not (base / 'installed.json').is_file():
        raise Refused('No server named %s under %s.' % (name, prefix))
    if not yes:
        raise Refused('This stops and removes server %s. Run it again with --yes to do it.' % name)
    for unit in reversed(unit_names(name)):
        if have_systemd():
            subprocess.run(['systemctl', 'disable', '--now', unit], capture_output=True)
        p = Path('/etc/systemd/system') / unit
        if p.exists():
            p.unlink()
    if have_systemd():
        run('systemctl', 'daemon-reload')
    keep = prefix / 'removed' / name
    keep.parent.mkdir(exist_ok=True, mode=0o755)
    if keep.exists():
        shutil.rmtree(keep)
    keep.mkdir(mode=0o700)
    for part in ('results', 'access'):
        if (base / part).exists():
            (base / part).rename(keep / part)
    shutil.rmtree(base)
    print('Server %s is removed. Its results folder and ban lists are kept in %s.' % (name, keep))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--config', default='server.conf')
    parser.add_argument('--prefix', default='/opt/savage-drx')
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--foreground', action='store_true')
    parser.add_argument('--no-start', action='store_true')
    parser.add_argument('--restart', action='store_true')
    parser.add_argument('--maps-from')
    parser.add_argument('--no-packages', action='store_true')
    parser.add_argument('--no-sysctl', action='store_true')
    parser.add_argument('--list', action='store_true')
    parser.add_argument('--remove')
    parser.add_argument('--yes', action='store_true')
    args = parser.parse_args()
    os.umask(0o022)      # folders and files must be readable by the server's account whatever root's own umask is
    prefix = Path(args.prefix)
    if not re.fullmatch(r'/[A-Za-z0-9/_.-]+', str(prefix)) or '..' in prefix.parts:
        raise Refused('--prefix must be a full path with only letters, digits and / _ . -')
    if args.list:
        return cmd_list(prefix)
    if os.geteuid() != 0:
        raise Refused('Run it with sudo: sudo ./install.sh')
    if args.remove:
        return cmd_remove(prefix, args.remove, args.yes)
    rows = read_settings(args.config)
    info = package_info()
    main_unit, list_unit = unit_names(rows['NAME'])
    if args.check:
        print('Settings file and package are fine. Nothing was changed.\n'
              '  server %s, mode %s, port %s, address %s, %s, %s, %s' % (
                  rows['NAME'], rows['MODE'], rows['PORT'], rows['PUBLIC_ADDRESS'],
                  'in the public list' if rows['LISTED'] == '1' else 'not in the public list',
                  'a fresh process after every match' if rows['RESTART_AFTER_MATCH'] == '1' else 'one process',
                  'Python scripts on' if rows['PYTHON'] == 'on' else 'no Python scripts'))
        return
    running = active(main_unit)
    if running and not args.restart:
        raise Refused('Server %s is running. To update it now (players are disconnected for a few seconds) run:\n'
                      '    sudo ./install.sh --config %s --restart' % (rows['NAME'], args.config))
    servers = prefix / 'servers'
    for marker in (servers.glob('*/installed.json') if servers.is_dir() else []):
        other = json.loads(marker.read_text())
        if other['name'] != rows['NAME'] and other['port'] == int(rows['PORT']):
            raise Refused('Port %s is already used by server %s on this machine. Give this server another PORT.' % (rows['PORT'], other['name']))
    if not args.no_packages:
        missing = []
        for package in PACKAGES + (PYTHON_PACKAGES if rows['PYTHON'] == 'on' else []) + ([] if shutil.which('ss') else ['iproute2']):
            result = subprocess.run(['dpkg-query', '-W', '-f=${db:Status-Status}', package], capture_output=True, text=True)
            if result.returncode or result.stdout != 'installed':
                missing.append(package)
        if missing:
            print('Installing system packages: ' + ' '.join(sorted(set(missing))), flush=True)
            run('apt-get', 'update')
            run('apt-get', 'install', '-y', *sorted(set(missing)))
    if running:
        run('systemctl', 'stop', list_unit, main_unit)
    owner = port_owner(rows['PORT'])
    if owner:
        raise Refused('UDP port %s is in use by another program:\n%s\nStop it, or give this server another PORT.' % (rows['PORT'], owner))
    prefix.mkdir(parents=True, exist_ok=True, mode=0o755)
    sealed(prefix)
    user = account()
    data = install_package(prefix, info)
    world = maps(prefix, rows, user, args.maps_from)
    base = install_server(prefix, rows, info, data, world, user)
    if not args.no_sysctl:
        # the server asks for a 4 MB UDP receive buffer; the kernel's limit must allow it
        try:
            current = int(Path('/proc/sys/net/core/rmem_max').read_text())
            if current < 4194304:
                write('/etc/sysctl.d/90-savage-drx.conf', '# Savage DRX server: room for its 4 MB UDP receive buffer\nnet.core.rmem_max=4194304\n')
                subprocess.run(['sysctl', '-q', '-w', 'net.core.rmem_max=4194304'], capture_output=True)
        except (OSError, ValueError):
            pass
    summary = ('Server %s is installed in %s\n  port %s (UDP for players, TCP for the admin console), address %s, mode %s, start map %s\n'
               % (rows['NAME'], base, rows['PORT'], rows['PUBLIC_ADDRESS'], rows['MODE'], rows['START_MAP']))
    if rows['PYTHON'] == 'on':
        summary += '  Python scripts: %s\n' % (rows['PYTHON_SCRIPTS'] or 'the scripts of this package (copied to %s)' % (base / 'python'))
    if args.foreground:
        print(summary + 'Starting in this terminal. Ctrl+C stops the server.', flush=True)
        os.chdir(base / 'runtime')
        os.environ.update(service_environment(rows, base))
        for key in ('LD_PRELOAD', 'LD_AUDIT', 'PYTHONPATH', 'PYTHONHOME'):
            os.environ.pop(key, None)
        os.umask(0o077)
        os.initgroups(ACCOUNT, user.pw_gid)
        os.setgid(user.pw_gid)
        os.setuid(user.pw_uid)
        command = start_command(rows, base)
        os.execv(command[0], command)
    if not have_systemd():
        print(summary + 'This machine has no systemd, so no service was made. Start the server with:\n'
              '    sudo ./install.sh --config %s --foreground' % args.config)
        return
    server_text, list_text = unit_texts(rows, base)
    write(Path('/etc/systemd/system') / main_unit, server_text)
    if rows['LISTED'] == '1':
        write(Path('/etc/systemd/system') / list_unit, list_text)
    else:
        subprocess.run(['systemctl', 'disable', '--now', list_unit], capture_output=True)
        if (Path('/etc/systemd/system') / list_unit).exists():
            (Path('/etc/systemd/system') / list_unit).unlink()
    run('systemctl', 'daemon-reload')
    units = [main_unit] + ([list_unit] if rows['LISTED'] == '1' else [])
    if args.no_start:
        run('systemctl', 'enable', *units)
        print(summary + 'Not started (--no-start). Start it with: sudo systemctl start ' + main_unit)
        return
    run('systemctl', 'enable', '--now', *units)
    print(summary + 'It is running and starts again after a reboot.\n'
          '  look at it:   systemctl status %s\n  its log:      journalctl -u %s -f\n'
          '  stop / start: sudo systemctl stop %s   /   sudo systemctl start %s\n'
          '  ask it:       python3 tools/drx_query.py 127.0.0.1 %s\n'
          'Open UDP port %s in your firewall for players. Keep TCP port %s (admin console) closed to the internet.'
          % (main_unit, main_unit, main_unit, main_unit, rows['PORT'], rows['PORT'], rows['PORT']))


if __name__ == '__main__':
    try:
        main()
    except Refused as error:
        print('\n' + str(error) + '\n', file=sys.stderr)
        sys.exit(1)
    except subprocess.CalledProcessError as error:
        print('\nA command failed: %s\n' % ' '.join(map(str, error.cmd)), file=sys.stderr)
        sys.exit(1)
