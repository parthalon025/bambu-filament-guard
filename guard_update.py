"""Updates: the guard installs a new release of itself while Bambu Studio is closed (issue 46).

The listener (filament_guard.listen) holds an Updater and looks at it every two seconds. Once a day it asks GitHub for
this repository's latest published release. A newer one is downloaded, held against the SHA-256 GitHub gives for it,
unpacked into the state folder and started there once ("starts"), to see that its Tk and its icon load. When Bambu
Studio is closed and no guard runs, that unpacked copy is given the word ("swap <folder>"). It puts a whole copy of
itself beside the installed folder, asks the listener to stop, exchanges the two folders by renaming, and starts the new
listener. Where that does not come up, it exchanges them back, starts the old one and notes the version as failed: it
is not tried again. Until the new listener runs, the Startup shortcut points at the exchange itself, which takes itself
up again after a power cut. The installed folder keeps its name, so that the Startup shortcut and Windows Firewall's rule
for its Python go on holding.

What it trusts is GitHub over HTTPS: the checksum shows that the file is the one published there, not who published it
(SECURITY.md). It sends GitHub nothing but the request. A guard run from source is never changed: its card says once that
there is a new version. "auto_update" in config.json, a tick in the icon's menu, turns all of it off."""
import contextlib, filecmp, hashlib, io, json, os, re, shutil, subprocess, threading, time, urllib.request, zipfile
import filament_guard as fg

SAID = set()                                               # what this process has said in the log once

REPOSITORY = 'parthalon025/bambu-filament-guard'
LATEST = f'https://api.github.com/repos/{REPOSITORY}/releases/latest'      # GitHub leaves drafts and pre-releases out of it
FILES = f'https://github.com/{REPOSITORY}/releases/download/'
PAGE = f'https://github.com/{REPOSITORY}/releases/tag/v'
TOP = 'BambuFilamentGuard'                                 # the one folder in the zip (build.py)
DAY, HOUR = 86400, 3600                                    # from one look to the next; after one that failed
ANSWER_MOST, ZIP_MOST, UNPACKED_MOST = 2 << 20, 200 << 20, 1 << 30   # bytes: more is not a release of the guard
COMES_UP = 40                                              # seconds the new listener has to come up


class UpdateError(Exception): pass

class HttpsOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.lower().startswith('https://'): raise UpdateError(f'it was sent on to an address that is not HTTPS ({newurl[:60]})')
        return super().redirect_request(req, fp, code, msg, headers, newurl)

def fetch(url, most):
    """The bytes at an HTTPS address, `most` at the most. The one place where the guard reaches the internet."""
    if not url.startswith('https://'): raise UpdateError('the address is not HTTPS')
    request = urllib.request.Request(url, headers={'User-Agent': 'BambuFilamentGuard', 'Accept': 'application/vnd.github+json, application/octet-stream'})
    with urllib.request.build_opener(HttpsOnly).open(request, timeout=30) as answer: data, told = answer.read(most + 1), answer.headers.get('Content-Length')
    if len(data) > most: raise UpdateError(f'the answer is larger than {most >> 20} MB')
    # A read of a given size returns what came before the connection closed, without an error: a fault of the line, not a
    # file that is not the published one, so no UpdateError, which would have the version refused.
    if told and told.isdigit() and len(data) < int(told): raise ConnectionError(f'the download was cut short ({len(data)} of {told} bytes)')
    return data

def number(version):
    """(1, 5, 0) for "1.5.0" or "v1.5.0"; None for anything else, a pre-release's name included."""
    m = re.fullmatch(r'v?(\d{1,6})\.(\d{1,6})\.(\d{1,6})', version) if isinstance(version, str) else None
    return tuple(map(int, m.groups())) if m else None

def newest():
    """{'version', 'url', 'sha256'} of the latest release; UpdateError when it is not one that can be installed."""
    release = json.loads(fetch(LATEST, ANSWER_MOST))
    if not isinstance(release, dict) or not number(release.get('tag_name')) or release.get('draft') or release.get('prerelease'): raise UpdateError('GitHub named no release')
    version = release['tag_name'].removeprefix('v'); name = f'BambuFilamentGuard-{version}.zip'
    asset = next((a for a in release.get('assets') or [] if isinstance(a, dict) and a.get('name') == name), None)
    if not asset: raise UpdateError(f'version {version} has no {name}')
    if asset.get('browser_download_url') != f'{FILES}v{version}/{name}': raise UpdateError(f"{name} is not at this repository's address")
    digest = re.fullmatch(r'sha256:([0-9a-f]{64})', str(asset.get('digest') or '').lower())
    if not digest: raise UpdateError(f'GitHub gives no SHA-256 for {name}')
    return {'version': version, 'url': asset['browser_download_url'], 'sha256': digest.group(1)}

def unpack(data, folder):
    """Unpacks a release's zip into `folder` and returns the guard's folder in it. Nothing is written when an entry would land
    outside it."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for info in z.infolist():
            parts = info.filename.replace('\\', '/').split('/')
            if parts[0] != TOP or '..' in parts or ':' in info.filename: raise UpdateError(f'the zip holds a path that does not belong in it ({info.filename[:60]})')
        if sum(info.file_size for info in z.infolist()) > UNPACKED_MOST: raise UpdateError('the zip unpacks to more than a guard')
        shutil.rmtree(folder, ignore_errors=True); os.makedirs(folder, exist_ok=True); z.extractall(folder)
    root = os.path.join(folder, TOP)
    if not whole(root): raise UpdateError('the zip does not hold a whole guard')
    return root

def whole(root):
    return all(os.path.isfile(os.path.join(root, *p)) for p in (('python.exe',), ('pythonw.exe',), ('app', 'filament_guard.py'), ('app', 'guard_update.py')))

def program(root, windowed=True):
    return [os.path.join(root, 'pythonw.exe' if windowed else 'python.exe'), os.path.join(root, 'app', 'filament_guard.py')]

def try_start(root, version):
    """Starts the unpacked copy once: it says its version when everything it needs loads (starts())."""
    r = subprocess.run(program(root, windowed=False) + ['starts'], cwd=root, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=90,
                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if r.returncode or r.stdout.strip() != version: raise UpdateError(f"it does not start here: {' '.join((r.stderr or r.stdout).split())[-200:] or 'it said nothing'}")

def starts():
    """The command "starts": loads what a running guard loads, shows nothing, and prints the version."""
    import guard_draw, guard_insights, guard_learn, guard_ledger, guard_nozzle, guard_preflight, guard_send, guard_tagcard, guard_ui    # noqa: F401 (that they load is the point)
    import paho.mqtt.client, pystray                                         # noqa: F401
    guard_ui.make_root().destroy()
    guard_ui.icon_image('ok')
    print(fg.VERSION); return 0


# ---------------------------------------------------------------- what is kept
def kept():
    """update.json: 'looked', when GitHub was last asked; 'latest', what it named; 'error' and 'hourly', what went wrong and
    whether that is worth another try within the day; 'off', that updates were turned off where config.json could not
    be written; 'failed', the versions that did not start here; 'trying', the one
    being put in place; 'installed' and 'told', the one that was, and the one the card has told of."""
    try: return fg.read_json(kept_file(), {})
    except OSError: return {}

def kept_file():
    return os.path.join(fg.STATE_DIR, 'update.json')

def keep(**change):
    """Changes update.json, and writes it only where that changes something. OSError when it cannot be read or written."""
    with fg.state_lock():
        held = fg.read_json(kept_file(), {}); new = {k: v for k, v in dict(held, **change).items() if v is not None}
        if new != held: fg.write_json(kept_file(), new)

def note(**change):
    """keep, where what follows must happen whether or not it can be kept."""
    try: keep(**change)
    except Exception as e:
        what = f'update.json could not be written ({e.__class__.__name__}: {e})'
        if what not in SAID: SAID.add(what); fg.log(what)

def staging():
    return os.path.join(fg.STATE_DIR, 'update')

def root_of():
    """The folder of the packaged guard this process runs from, or None when it runs from source."""
    root = os.path.dirname(fg.HERE)
    return root if fg.packaged() and whole(root) else None

def wanted():
    """Is updating on? Read from update.json and config.json themselves each time: the listener runs on while the guard's menu
    changes them. On only where they say so or say nothing of it: an update.json that cannot be read (held by another
    program) may hold the note that updates are off, and kept() reads it as one without. load_config puts the default, on, in the place of whatever it cannot
    use: "auto_update": "off", or a comma too many elsewhere in the file, and the guard went online all the same."""
    try:
        if fg.read_json(kept_file(), {}).get('off'): return False
        with open(fg.CONFIG, encoding='utf-8-sig') as f: held = json.load(f)
    except FileNotFoundError: return True
    except (OSError, ValueError): return False
    return isinstance(held, dict) and held.get('auto_update', True) is True


class Updater:
    """The listener's side of it. look() is called every two seconds. The listener stays until the new version asks it to stop:
    one that ended first left nothing running where the new version did not get that far. `refused`: the versions this
    process could not install, each with why; it does not fetch them again, whether or not update.json can say so."""
    def __init__(self):
        self.root, self.work, self.ready, self.tidied, self.asked, self.handed, self.refused = root_of(), None, None, False, None, None, {}

    def due(self, now=None):
        now, held = time.time() if now is None else now, kept()
        if self.asked is not None and 0 <= now - self.asked < HOUR: return False   # also where update.json cannot be written
        at, wait = held.get('looked'), HOUR if held.get('hourly') else DAY
        return not isinstance(at, (int, float)) or not 0 <= now - at < wait   # a clock that was set back does not stop it

    def look(self, idle):
        if (self.work and self.work.is_alive()) or fg.held_by_one(fg.UPDATING): return
        if self.handed is not None and time.monotonic() - self.handed < 60: return   # the new version is on its way to taking that mutex
        if not self.tidied and not points_into(staging()):                   # an exchange cut short is taken up again from there
            self.tidied = True
            if self.root: shutil.rmtree(staging(), ignore_errors=True)       # what the last update was unpacked into
        if self.ready:
            if not idle or fg.held_by_one(fg.MUTEX + '-setup'): return
            if not wanted(): self.ready = None; return
            root, version = self.ready; self.ready = None
            fg.log(f'version {version} takes the place of {fg.VERSION}')
            fg.spawn(program(root) + ['swap', self.root], root); self.handed = time.monotonic(); return
        if self.due() and wanted():
            self.asked = time.time()
            self.work = threading.Thread(target=self.check, daemon=True); self.work.start()

    def check(self):
        """One look for a new release, on a thread of its own. What goes wrong is noted for the self-test, and said in the log
        once: a computer without internet is no fault."""
        before, hourly, version, data = kept().get('error'), True, None, None
        try:
            note(looked=time.time())
            found = newest(); note(latest=found['version'], error=None, hourly=None); hourly, version = None, found['version']
            if number(version) <= number(fg.VERSION) or not self.root or version in (kept().get('failed') or []): return
            if version in self.refused: note(error=self.refused[version]); return   # it is still not installed: the self-test goes on saying why
            data = fetch(found['url'], ZIP_MOST)
            if hashlib.sha256(data).hexdigest() != found['sha256']: raise UpdateError("the download does not match the release's SHA-256")
            root = unpack(data, staging()); flushed(root)
            try: try_start(root, found['version'])
            except Exception: note(failed=sorted({*(kept().get('failed') or []), found['version']})); raise
            self.ready = (root, found['version']); fg.log(f"version {found['version']} is ready: it is installed once Bambu Studio is closed")
        except Exception as e:
            why = str(e) if isinstance(e, UpdateError) else f'{e.__class__.__name__}: {e}'
            if version and (data is not None or isinstance(e, UpdateError)): self.refused[version] = why   # downloaded and not installed, or refused: a download cut short is not
            note(error=why, hourly=hourly)                                   # a file of 20 MB is not fetched again every hour
            if why != before and why not in SAID: SAID.add(why); fg.log(f'looking for a new version: {why}')


# ---------------------------------------------------------------- the exchange, run by the unpacked new copy
def renamed(old, new, tries=20):
    """Renames a folder. Windows refuses while a program that has just ended, or a virus scanner, still holds a file in it."""
    for left in range(tries, 0, -1):
        try: os.rename(old, new); return
        except OSError:
            if left == 1: raise
            time.sleep(0.5)

def comes_up(root):
    """Starts the listener of the guard in `root`: does it run, and is it still there five seconds later? One that does not is
    ended here: left hanging, it held its folder, and nothing could be put back in its place."""
    try: run = fg.spawn(program(root) + ['listen', '--no-start-line'], os.path.join(root, 'app'))
    except OSError as e: fg.log(f'{root}: Windows does not start it ({e.__class__.__name__}: {e})'); return False
    end, up = time.monotonic() + COMES_UP, False
    while time.monotonic() < end and not up:
        if run is not None and run.poll() is not None: break
        up = fg.listening()
        if not up: time.sleep(0.5)
    if up: time.sleep(5); up = fg.listening() and (run is None or run.poll() is None)
    if not up and run is not None and run.poll() is None:
        run.kill(); run.wait(10)
    return up

def flushed(folder):
    """Has Windows write every file of a folder to the disk. A rename outlives a power cut and the files' data does not: the
    guard would come back under its name as files of zeros."""
    for at, _, names in os.walk(folder):
        for name in names:
            with open(os.path.join(at, name), 'r+b') as f: os.fsync(f.fileno())

def same(a, b):
    """Do two folders hold the same files, byte for byte? Python's own caches aside."""
    def files(root): return {os.path.relpath(os.path.join(at, n), root) for at, _, names in os.walk(root) for n in names if '__pycache__' not in at}
    names = files(a)
    return names == files(b) and all(filecmp.cmp(os.path.join(a, n), os.path.join(b, n), shallow=False) for n in names)

def points_into(folder):
    held = fg.shortcut_folder()
    return bool(held) and (os.path.normcase(os.path.abspath(held)) + os.sep).startswith(os.path.normcase(os.path.abspath(folder)) + os.sep)

def shortcut_to(cmd, folder):
    """Points the Startup shortcut at a command: during the exchange at this one, so that a computer that goes off in the middle
    of it takes it up again at the next logon."""
    with contextlib.suppress(OSError): fg.shell_link(fg.STARTUP_LNK, (cmd[0], subprocess.list2cmdline(cmd[1:]), folder, fg.SHORTCUT_SAYS))

def swap(root):
    """Puts the guard this process runs from in the place of the one in `root`, or leaves that one, running, as it was. Whatever
    happens on the way, a listener runs at the end when one can."""
    root, mine = os.path.abspath(root), root_of()
    if not mine or os.path.normcase(mine) == os.path.normcase(root) or not (whole(root) or whole(root + '.previous')): return 1
    held = [fg.sole_guard(fg.MUTEX + '-setup'), fg.sole_guard(fg.UPDATING)]          # no install beside it, and "stop" waits for it
    if None in held:
        for h in held: fg.let_go(h)
        return 1
    try: return exchange(root, mine)
    except Exception as e:
        fg.log(f'the update went wrong ({e.__class__.__name__}: {e})'); note(error=f'it went wrong ({e.__class__.__name__})'); return 1
    finally:
        try:
            if not whole(root) and whole(root + '.previous'):
                try: put_back(root)
                except OSError as e: fg.log(f'{root} could not be put back under its name ({e.__class__.__name__}: {e})')
            home = root if whole(root) else root + '.previous'
            if points_into(mine) or (home != root and points_into(root)): shortcut_to(program(home) + ['listen'], os.path.join(home, 'app'))   # this copy goes, and with it what the shortcut would start
            if not fg.listening():
                fg.log(f'version {version_in(home)} is started again'); comes_up(home)
        except Exception as e: fg.log(f'no listener could be started after the update: {e.__class__.__name__}: {e}')
        for h in held: fg.let_go(h)

def put_back(root):
    """The version before under its own name again. A folder in its place goes aside, and then away."""
    bad = root + '.failed'
    shutil.rmtree(bad, ignore_errors=True)
    if os.path.exists(root): renamed(root, bad)
    renamed(root + '.previous', root); shutil.rmtree(bad, ignore_errors=True)

def exchange(root, mine):
    new, before, version = root + '.new', root + '.previous', fg.VERSION
    ours, held = os.path.join(root, 'app'), fg.shortcut_folder()
    linked = bool(held) and os.path.normcase(os.path.abspath(held)) in (os.path.normcase(ours), os.path.normcase(fg.HERE))   # HERE: this exchange, taken up again
    # Taken up again after the computer went off: the new version is in place and was not yet seen to run, or nothing is.
    halfway = whole(before) and (not whole(root) or (version_in(root) == version and (kept().get('trying') == version or not same(mine, root))))
    was = version_in(before if halfway else root)
    if not halfway:
        shutil.rmtree(new, ignore_errors=True); shutil.copytree(mine, new); flushed(new)      # the installed guard still runs
        if fg.studio_open(): shutil.rmtree(new, ignore_errors=True); note(error='Bambu Studio was opened meanwhile'); return 1
        if fg.stop(60, update=False) == 'still running':
            fg.log('the update waits for another day: the guard did not end'); note(error='the guard did not end'); shutil.rmtree(new, ignore_errors=True); return 1
        note(trying=version)
        if linked: shortcut_to(program(mine) + ['swap', root], os.path.join(mine, 'app'))
        try:
            shutil.rmtree(before, ignore_errors=True); renamed(root, before)
            try: renamed(new, root)
            except OSError: renamed(before, root); raise
        except OSError as e:                                                 # this computer's doing, not the version's: tried again another day
            fg.log(f'the update could not be put in place ({e.__class__.__name__}: {e}): {was} stays')
            if linked: shortcut_to(program(root) + ['listen'], ours)
            note(error=f'it could not be put in place ({e.__class__.__name__})', trying=None); shutil.rmtree(new, ignore_errors=True); return 1
    elif not whole(root) and whole(new) and same(mine, new): renamed(new, root)      # it went off between the two renames
    sound = not halfway or (whole(root) and same(mine, root))                # else the files did not reach the disk: no fault of the version's
    if sound and comes_up(root):
        if linked: shortcut_to(program(root) + ['listen'], ours)
        fg.log(f'version {version} is installed, in the place of {was}'); note(error=None, trying=None, installed=version, told=None); return 0
    fg.stop(20, update=False)
    try: put_back(root); home = root
    except OSError as e:                                                     # something holds the new version's folder: the old one runs from where it is
        fg.log(f'{was} could not be put back under its name ({e.__class__.__name__}: {e}): it runs from {before}'); home = before
    if linked: shortcut_to(program(home) + ['listen'], os.path.join(home, 'app'))
    fg.log(f'version {version} did not start: {was} is put back' if sound else f'the update to {version} was cut short: {was} is put back')
    comes_up(home)
    if not sound: note(error='it was cut short', trying=None); return 1
    note(failed=sorted({*(kept().get('failed') or []), version}), error=f'version {version} did not start, and {was} was put back', trying=None)
    return 1

def version_in(root):
    try: return re.search(r"^VERSION = '([^']+)'", open(os.path.join(root, 'app', 'filament_guard.py'), encoding='utf-8').read(), re.M).group(1)
    except (OSError, AttributeError): return 'the version before'


# ---------------------------------------------------------------- what is said of it
def news():
    """One line for the card, once for each version: this one was installed by itself; or, from source, there is a newer one."""
    held = kept()
    if held.get('installed') == fg.VERSION and held.get('told') != fg.VERSION:
        keep(told=fg.VERSION); return f"Bambu Filament Guard was updated to {fg.VERSION}"
    latest = held.get('latest')
    if not root_of() and wanted() and number(latest) and number(latest) > number(fg.VERSION) and held.get('told') != latest:
        keep(told=latest); return f'Bambu Filament Guard {latest} is out: this copy runs from source, update it with git'
    return ''

def words():
    """(mark, text) for the self-test."""
    held = kept()
    if not wanted(): return None, 'It does not update itself: turned off in the settings, or config.json or update.json cannot be read'
    if held.get('error'): return None, f"New versions: the last look failed ({held['error']})"
    if held.get('latest') in (held.get('failed') or []): return None, f"New versions: {held['latest']} is out, but did not start on this computer and is not tried again"
    if not held.get('looked'): return None, 'New versions: not looked for yet'
    when = time.strftime('%d %b %Y %H:%M', time.localtime(held['looked']))
    return True, f"New versions: last looked on {when}, the latest is {held.get('latest', '?')}" + ('' if root_of() else '; this copy runs from source and is not updated by itself')
