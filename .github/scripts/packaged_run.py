"""Installs, runs and removes the packaged guard on this computer: python .github/scripts/packaged_run.py <unzipped folder>

For the release workflow, on a Windows runner with no Bambu Studio and no printer: what Install.cmd runs (setup) makes
the Startup shortcut and starts the listener; the guard comes when a window like Bambu Studio's opens
(studio_window.py), says in its log that it watches, and goes when that window closes; the self-test ends in lines;
the listener, stopped, starts again when its Startup shortcut is opened, as Windows opens it at logon. Then a newer
version takes the folder of an older one, and one whose listener does not come up is taken back (guard_update.swap).
What Uninstall.cmd runs removes the shortcut and stops the guard. The tests reach none of it: they stand in
for the shortcut, the named mutex, Tk and the icon. Prints what each step said, and the guard's log; fails on the first
thing that is not so."""
import os, re, sys, time, shutil, subprocess

sys.stdout.reconfigure(encoding='utf-8', errors='replace')              # the folder is named outside the runner's code page on purpose
folder = os.path.abspath(sys.argv[1])
py, pyw, app = os.path.join(folder, 'python.exe'), os.path.join(folder, 'pythonw.exe'), os.path.join(folder, 'app', 'filament_guard.py')
state = os.path.join(os.environ['LOCALAPPDATA'], 'BambuFilamentGuard')
lnk = os.path.join(os.environ['APPDATA'], 'Microsoft', 'Windows', 'Start Menu', 'Programs', 'Startup', 'Bambu Filament Guard.lnk')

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

def comes_and_goes(times):
    """A window like Bambu Studio's opens: the guard runs and watches, for the `times`-th time in the log. It closes: the guard goes, the listener stays."""
    studio = subprocess.Popen([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'studio_window.py')], stdout=subprocess.PIPE, text=True)
    try:
        if studio.stdout.readline().strip() != 'open': stop_at("the window like Bambu Studio's did not open")
        wait('the guard says in its log that it watches', lambda: log().count('watching for sliced plates') >= times, 60)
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

def swapped(new, expect_code, expect_version):
    code, _ = said('swap', folder, by=(os.path.join(new, 'python.exe'), os.path.join(new, 'app', 'filament_guard.py')))
    if code != expect_code or version_of(folder) != expect_version: stop_at(f'the exchange ended with {code}, and version {version_of(folder)} is in place, not {expect_version}')
    if 'waiting for Bambu Studio' not in said('status')[1] or 'starts automatically: yes' not in said('status')[1]: stop_at('no listener runs after the exchange')

if os.path.exists(lnk): stop_at('a Startup shortcut is there before the install')
if 'watcher not running' not in said('status')[1]: stop_at('a guard runs before the install')
setup = subprocess.Popen([pyw, app, 'setup'])                 # what Install.cmd starts; its card stays until someone closes it
try:
    wait('the guard runs after setup', lambda: 'watcher running' in said('status')[1], 120)
    if 'starts automatically: yes' not in said('status')[1] or not os.path.exists(lnk): stop_at('the Startup shortcut does not start this copy')
    time.sleep(10)                                             # setup's card stays; once Bambu Studio is open it belongs to that window, and closes with it
    if setup.poll() is not None: stop_at(f'setup ended by itself, with exit code {setup.returncode}')
    comes_and_goes(1)
    code, text = said('selftest')                              # nothing to read and no printer here: said in lines, exit code 1, no traceback
    if 'Traceback' in text or code not in (0, 1): stop_at('the self-test did not end in lines')
finally:
    setup.kill()
if 'stopped' not in said('stop')[1]: stop_at('the guard did not stop when asked')
os.startfile(lnk)                                              # what Windows does with the Startup folder at logon: the shortcut itself must start this copy
wait('the guard runs when its Startup shortcut is opened', lambda: 'watcher running' in said('status')[1], 120)
comes_and_goes(2)
if said('starts') != (0, version_of(folder) + '\n'): stop_at('"starts" did not say the version')          # what an update asks the unpacked copy first
swapped(copy_as('newer', '98.0.0'), 0, '98.0.0')
swapped(copy_as('broken', '99.0.0', lambda code: code.replace('    handle = sole_guard(LISTENER)\n', '    time.sleep(600)\n', 1)), 1, '98.0.0')     # it hangs, with its folder held
if '99.0.0 did not start: 98.0.0 is put back' not in log(): stop_at('the log does not say that the version was taken back')
comes_and_goes(3)
code, text = said('uninstall')
if 'shortcut removed' not in text or 'stopped' not in text: stop_at('uninstall did not remove this copy')
wait('the guard has stopped', lambda: 'watcher not running' in said('status')[1], 60)
if os.path.exists(lnk): stop_at('the Startup shortcut is still there')
print('--- guard.log ---\n' + log())
bad = [line for line in log().splitlines() if 'has stopped on an error' in line or 'Traceback' in line or 'error in the card' in line or ' error: ' in line or 'install failed' in line]
if bad: sys.exit('the log has errors:\n' + '\n'.join(bad))
print('installed, came and went with Bambu Studio, self-tested, updated, took an update back, and removed')
