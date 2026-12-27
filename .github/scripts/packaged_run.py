"""Installs, runs and removes the packaged guard on this computer: python .github/scripts/packaged_run.py <unzipped folder>

For the release workflow, on a Windows runner with no Bambu Studio and no printer. First the guard of 1.4.0 is installed,
from its published zip, in a folder whose name 1.4.0 can write into a shortcut: its Startup shortcut runs "watch" and it
has no listener. Then what Install.cmd runs (setup), from
the folder under test, takes its place: the old guard ends, its settings are kept, the Startup shortcut starts the new
listener. The guard comes when a window like Bambu Studio's opens (studio_window.py), says in its log that it watches, and
goes when that window closes; the self-test ends in lines; the listener, stopped, starts again when its Startup shortcut is
opened, as Windows opens it at logon. Then a newer version takes the folder of an older one, and one whose listener does
not come up is taken back (guard_update.swap). Then the installed listener finds a release itself, at a server of this
script's in GitHub's place (stand_in_github.py): with updates off it asks nothing; with them on it downloads, unpacks,
tries and hands over to the copy it unpacked. What Uninstall.cmd runs removes the shortcut and stops the guard. The tests
reach none of it: they stand in for the shortcut, the named mutex, Tk and the icon. Prints what each step said, and the
guard's log; fails on the first thing that is not so."""
import os, io, re, sys, json, time, shutil, hashlib, zipfile, subprocess, urllib.request
import stand_in_github

sys.stdout.reconfigure(encoding='utf-8', errors='replace')              # the folder is named outside the runner's code page on purpose
folder = os.path.abspath(sys.argv[1])
py, pyw, app = os.path.join(folder, 'python.exe'), os.path.join(folder, 'pythonw.exe'), os.path.join(folder, 'app', 'filament_guard.py')
state = os.path.join(os.environ['LOCALAPPDATA'], 'BambuFilamentGuard')
lnk = os.path.join(os.environ['APPDATA'], 'Microsoft', 'Windows', 'Start Menu', 'Programs', 'Startup', 'Bambu Filament Guard.lnk')

OLD = 'https://github.com/parthalon025/bambu-filament-guard/releases/download/v1.4.0/BambuFilamentGuard-1.4.0.zip'
OLD_SHA256 = 'a5f1f79783845d477972b677829da959191f0a02bc431a3950bec11f94ccfab6'

def said(*args, by=None):
    r = subprocess.run([*(by or (py, app)), *args], capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=180)
    print(f'> {" ".join(args)}  (exit code {r.returncode})\n{r.stdout}{r.stderr}'.rstrip(), flush=True)
    return r.returncode, r.stdout + r.stderr

def log():
    try: return open(os.path.join(state, 'guard.log'), encoding='utf-8', errors='replace').read()
    except OSError: return ''

def wait(what, test, seconds):
    end = time.time() + seconds
    while time.time() < end:
        if test(): return
        time.sleep(1)
    sys.exit(f'{what}: not within {seconds} s\n--- guard.log ---\n{log()}')

def stop_at(why):
    sys.exit(f'{why}\n--- guard.log ---\n{log()}')

def watching():
    return log().count('watching for sliced plates')

def comes_and_goes():
    """A window like Bambu Studio's opens: the guard runs, and says once more in its log that it watches. It closes: the guard goes, the listener stays."""
    before = watching()
    studio = subprocess.Popen([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'studio_window.py')], stdout=subprocess.PIPE, text=True)
    try:
        if studio.stdout.readline().strip() != 'open': stop_at("the window like Bambu Studio's did not open")
        wait('the guard says in its log that it watches', lambda: watching() > before, 60)
        time.sleep(10)                                         # some rounds of its loops: the watcher, the card's pump, the icon
        text = said('status')[1]
        if 'watcher running' not in text or 'waiting' in text: stop_at('the guard did not stay running')
    finally: studio.kill()
    wait('the guard goes with Bambu Studio, and the listener stays', lambda: 'waiting for Bambu Studio' in said('status')[1], 60)

def version_of(folder):
    return re.search(r"^VERSION = '([^']+)'", open(os.path.join(folder, 'app', 'filament_guard.py'), encoding='utf-8').read(), re.M).group(1)

def copy_as(name, version, change=lambda code: code):
    """A copy of the guard's folder beside it that says it is another version, with its code changed."""
    to = os.path.join(os.path.dirname(folder), name); shutil.copytree(folder, to); path = os.path.join(to, 'app', 'filament_guard.py')
    code = open(path, encoding='utf-8', newline='').read(); new = change(code.replace(f"VERSION = '{version_of(folder)}'", f"VERSION = '{version}'", 1))
    if new == code: stop_at(f'{name} is no other version')
    open(path, 'w', encoding='utf-8', newline='').write(new); return to

def shortcut():
    """(program, arguments, folder) of the Startup shortcut, as the copy under test reads it."""
    code, text = said('-c', 'import json, filament_guard as fg; print(json.dumps(fg.shell_link(fg.STARTUP_LNK)[:3]))', by=(py,))
    if code: stop_at('the Startup shortcut could not be read')
    return json.loads(text.strip().splitlines()[-1])

def install_old():
    """The guard of 1.4.0, installed and running, with a setting of its own beside its script. Returns its process id."""
    data = urllib.request.urlopen(OLD, timeout=120).read()
    if hashlib.sha256(data).hexdigest() != OLD_SHA256: stop_at('the zip of 1.4.0 is not the published one')
    to = os.path.join(os.path.dirname(os.path.dirname(folder)), '1.4.0'); zipfile.ZipFile(io.BytesIO(data)).extractall(to)
    old = os.path.join(to, 'BambuFilamentGuard'); run = (os.path.join(old, 'python.exe'), os.path.join(old, 'app', 'filament_guard.py'))
    with open(os.path.join(old, 'app', 'config.json'), 'w', encoding='utf-8') as f: json.dump({'margin_pct': 7}, f)
    said('install', by=run)
    wait('the guard of 1.4.0 watches', lambda: watching() >= 1, 120)
    if 'watcher running' not in said('status', by=run)[1] or shortcut()[1].split()[-1] != 'watch': stop_at('1.4.0 did not install as it did')
    with open(os.path.join(state, 'guard.pid'), encoding='utf-8') as f: return int(f.read().split()[0])

def alive(pid):
    return str(pid) in subprocess.run(['tasklist', '/FI', f'PID eq {pid}', '/NH'], capture_output=True, text=True, errors='replace').stdout

def upgraded(old_pid):
    """The folder under test has taken the place of 1.4.0."""
    wait('the guard of 1.4.0 ends', lambda: not alive(old_pid), 60)
    _, arguments, where = shortcut()
    if arguments.split()[-1] != 'listen' or os.path.normcase(where) != os.path.normcase(os.path.join(folder, 'app')): stop_at(f'the Startup shortcut does not start the new listener: {arguments} in {where}')
    with open(os.path.join(state, 'config.json'), encoding='utf-8-sig') as f:
        if json.load(f).get('margin_pct') != 7: stop_at('the settings of 1.4.0 were not brought over')

def point(root, release):
    """Changes the guard in `root` to ask `release` in GitHub's place; returns that code."""
    path = os.path.join(root, 'app', 'guard_update.py')
    with open(path, encoding='utf-8', newline='') as f: code = stand_in_github.pointed_at(f.read(), release.base)
    with open(path, 'w', encoding='utf-8', newline='') as f: f.write(code)
    return code

def forget_looks():
    """Removes the note of an earlier look for a new version; only while no listener runs. The copy kept beside update.json
    goes too: left there, it takes the file's place at the next read (fg.read_json), with the time of that look."""
    for name in ('update.json', 'update.json.bak'):
        path = os.path.join(state, name)
        if os.path.exists(path): os.remove(path)

def listener_again(settings):
    """The listener, started as at logon, with `settings` in config.json and no note of an earlier look for a new version. They
    are written while no listener runs: one still running looks every two seconds, and with updates on again it asked the
    stand-in before "stop" reached it, so the stand-in was asked twice."""
    if 'stopped' not in said('stop')[1]: stop_at('the listener did not stop when asked')
    forget_looks()
    with open(os.path.join(state, 'config.json'), 'w', encoding='utf-8') as f: json.dump(settings, f)
    os.startfile(lnk)
    wait('the listener runs', lambda: 'waiting for Bambu Studio' in said('status')[1], 60)

def updates_itself(version):
    """The installed listener, with nobody's help, finds `version` at the stand-in, downloads and unpacks it, tries it, and hands
    over to the unpacked copy, which takes the installed folder. With updates off it asks nothing first."""
    release, before, config = stand_in_github.Release(), version_of(folder), os.path.join(state, 'config.json')
    try:
        said('stop')                                           # the code is changed under no running listener
        forget_looks()                                         # the exchanges and the listeners before have written update.json
        code = point(folder, release)
        served = copy_as(os.path.join('served', 'BambuFilamentGuard'), version)
        packed = shutil.make_archive(os.path.join(os.path.dirname(folder), f'BambuFilamentGuard-{version}'), 'zip', os.path.dirname(served), 'BambuFilamentGuard')
        with open(packed, 'rb') as f: paths = release.publish(code, version, f.read())
        with open(config, encoding='utf-8-sig') as f: kept = json.load(f)
        with open(config, 'w', encoding='utf-8') as f: json.dump(dict(kept, auto_update=False), f)
        os.startfile(lnk)
        wait('the listener runs', lambda: 'waiting for Bambu Studio' in said('status')[1], 60)
        time.sleep(15)                                         # several of its looks, two seconds apart
        if release.asked or os.path.exists(os.path.join(state, 'update.json')): stop_at(f'with updates off the listener asked: {release.asked}')
        listener_again(kept)
        wait(f'version {version} is installed by the listener itself', lambda: f'version {version} is installed, in the place of {before}' in log(), 300)
        if version_of(folder) != version: stop_at(f'version {version_of(folder)} is in place, not {version}')
        if release.asked != paths: stop_at(f'the listener asked for {release.asked}, not {paths}')
        for line in (f'version {version} is ready', f'version {version} takes the place of {before}'):
            if line not in log(): stop_at(f'the log does not say: {line}')
        if 'waiting for Bambu Studio' not in said('status')[1] or 'starts automatically: yes' not in said('status')[1]: stop_at('no listener runs after the update')
    finally: release.close()

def swapped(new, expect_code, expect_version):
    code, _ = said('swap', folder, by=(os.path.join(new, 'python.exe'), os.path.join(new, 'app', 'filament_guard.py')))
    if code != expect_code or version_of(folder) != expect_version: stop_at(f'the exchange ended with {code}, and version {version_of(folder)} is in place, not {expect_version}')
    if 'waiting for Bambu Studio' not in said('status')[1] or 'starts automatically: yes' not in said('status')[1]: stop_at('no listener runs after the exchange')

if os.path.exists(lnk): stop_at('a Startup shortcut is there before the install')
if 'watcher not running' not in said('status')[1]: stop_at('a guard runs before the install')
old_pid = install_old()
setup = subprocess.Popen([pyw, app, 'setup'])                 # what Install.cmd starts; its card stays until someone closes it
try:
    wait('the listener runs after setup', lambda: 'waiting for Bambu Studio' in said('status')[1], 120)
    upgraded(old_pid)
    if 'starts automatically: yes' not in said('status')[1] or not os.path.exists(lnk): stop_at('the Startup shortcut does not start this copy')
    time.sleep(10)                                             # setup's card stays; once Bambu Studio is open it belongs to that window, and closes with it
    if setup.poll() is not None: stop_at(f'setup ended by itself, with exit code {setup.returncode}')
    comes_and_goes()
    code, text = said('selftest')                              # nothing to read and no printer here: said in lines, exit code 1, no traceback
    if 'Traceback' in text or code not in (0, 1): stop_at('the self-test did not end in lines')
finally:
    setup.kill()
if 'stopped' not in said('stop')[1]: stop_at('the guard did not stop when asked')
os.startfile(lnk)                                              # what Windows does with the Startup folder at logon: the shortcut itself must start this copy
wait('the guard runs when its Startup shortcut is opened', lambda: 'watcher running' in said('status')[1], 120)
comes_and_goes()
if said('starts') != (0, version_of(folder) + '\n'): stop_at('"starts" did not say the version')          # what an update asks the unpacked copy first
swapped(copy_as('newer', '98.0.0'), 0, '98.0.0')
swapped(copy_as('broken', '99.0.0', lambda code: code.replace('    handle = sole_guard(LISTENER)\n', '    time.sleep(600)\n', 1)), 1, '98.0.0')     # it hangs, with its folder held
if '99.0.0 did not start: 98.0.0 is put back' not in log(): stop_at('the log does not say that the version was taken back')
comes_and_goes()
updates_itself('100.0.0')
comes_and_goes()
code, text = said('uninstall')
if 'shortcut removed' not in text or 'stopped' not in text: stop_at('uninstall did not remove this copy')
wait('the guard has stopped', lambda: 'watcher not running' in said('status')[1], 60)
if os.path.exists(lnk): stop_at('the Startup shortcut is still there')
print('--- guard.log ---\n' + log())
bad = [line for line in log().splitlines() if 'has stopped on an error' in line or 'Traceback' in line or 'error in the card' in line or ' error: ' in line or 'install failed' in line]
if bad: sys.exit('the log has errors:\n' + '\n'.join(bad))
print('upgraded from 1.4.0, came and went with Bambu Studio, self-tested, updated, took an update back, updated itself, and removed')
