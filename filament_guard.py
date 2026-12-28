"""Bambu Filament Guard: warns when the spools on the printer do not hold enough filament for a sliced print.

Bambu Studio has no plugin interface, so this runs beside it. It watches the folder where Bambu Studio writes the
G-code of every plate it slices (any project, any printer preset), reads from that G-code how many grams each
filament needs, asks the printer what is left on every spool, and shows the answer as a card inside Bambu Studio's
window, under the slicing result: one line that goes away when there is enough, the full table when a filament falls
short. The card comes back beside the "Send print job" dialog while a warning stands.

  filament_guard.py install            start automatically (Startup shortcut) and start now
  filament_guard.py uninstall          remove the shortcut and stop
  filament_guard.py status | stop      is the guard running / stop it
  filament_guard.py check [FILE]       check one file now: .gcode or .gcode.3mf; no FILE = the newest slice of the
                                       running Bambu Studio. Options: --times N (N prints of it), --popup, --json,
                                       --all (FILE's plates together, as one: "Print all plates").
                                       A file with several plates: each plate, then all its plates together.
                                       Exit code 0 enough, 1 tight / unknown, 2 short, 3 not checked (also a file
                                       or a command line that cannot be read: one line says why).
  filament_guard.py compare-nozzles [FILE]  the saved project (.3mf) sliced again by Bambu Studio's command line for
                                       each nozzle size of its printer: print time and grams of each, against the
                                       current nozzle (guard_nozzle.py). No FILE = the project of the newest slice.
                                       Options: --plate N, --json. Exit code 0 compared, 3 nothing could be.
  filament_guard.py trays              the spools every known printer reports
  filament_guard.py learned [--forget [TRAY]] what was learned from previous prints, per tray (--forget: start again,
                                       for one tray only when named; --forget-weigh TRAY, --forget-dry TRAY: take back
                                       that tray's latest weigh-in, or run-dry; --printer names the printer where two
                                       have the tray, and with --forget alone has that printer only forgotten)
  filament_guard.py tag read | write | file  a spool's own OpenTag3D tag (guard_tagcard.py): read the tag on a USB reader,
                                       write to it, or do either with a phone's copy of it. Exit code 0 done, 3 not.
                                       "tag read --help", "tag write --help" and "tag file --help" name the options.
  filament_guard.py selftest           can the guard read this Bambu Studio and reach the printers? Exit code 1 = no
  filament_guard.py listen             waits for Bambu Studio and starts the guard with it (what the shortcut runs)
  filament_guard.py watch              the guard itself (what listen starts; --no-start-line: no line says so)
  filament_guard.py setup              install, and say so on a card (what Install.cmd of the packaged guard runs)
Run with "python" in front. build.py packs the guard with a Python of its own, for a computer that has none.

What it reads, and from where:
  need      G-code header "total filament weight [g]" per used filament (purge and prime tower included); type,
            colour, filament id and nozzle from the G-code's own settings block.
  printers  the serials that have a LAN access code in %APPDATA%/BambuStudio/BambuStudio.conf; the model of each from
            its serial prefix (%APPDATA%/BambuStudio/printers/*.json); the IP from the printer's own LAN announcement.
  left      the printer's status over MQTT (read only, one "report everything" request): grams left per AMS tray.
            For a spool the printer cannot measure: the amount entered on the card, counted down (guard_ledger.py).
  learned   per tray, from the prints the guard followed: how far its reading can be trusted (guard_learn.py).
  running   the job the printer runs or prepares, from the same status (name, file, layer, trays), matched to a slice
            the guard saw: what it still needs, by that slice's grams per layer (read from the whole G-code, kept in
            %LOCALAPPDATA%/BambuFilamentGuard/profiles/), is taken off the spools first. The answer is for the moment
            the checked print could start.

The access code goes from Bambu Studio's configuration to the printer's address (config.json's, or a local one that an
announcement names for it: see discover and SECURITY.md) and nowhere else: not into the log, the state file, a window
or the output. Settings: the icon's menu, or config.json (see DEFAULTS). Settings, log and state:
%LOCALAPPDATA%/BambuFilamentGuard/. The card and the icon are in guard_ui.py."""
import sys, os, re, json, ssl, time, glob, math, ctypes, hashlib, itertools, contextlib, zipfile, socket, struct, threading, queue, subprocess, argparse, tempfile, traceback, ipaddress

APP = 'BambuFilamentGuard'
VERSION = '1.6.0'
BEGAN = time.time()                                       # when this process started
HERE = os.path.dirname(os.path.abspath(__file__))
STATE_DIR = os.path.join(os.environ.get('LOCALAPPDATA') or HERE, APP)
CONFIG = os.path.join(STATE_DIR, 'config.json')
CONFIG_BEFORE = os.path.join(HERE, 'config.json')         # where the settings were up to 1.4.0: an update unzipped into a new folder left them behind
BS_DATA = os.path.join(os.environ.get('APPDATA', ''), 'BambuStudio')
MUTEX = 'Local\\' + APP
UPDATING = MUTEX + '-update'                               # held while a new version is put in place (guard_update.swap)
LISTENER = MUTEX + '-listener'                             # held by the process that waits for Bambu Studio (listen)
STARTUP_LNK = os.path.join(os.environ.get('APPDATA', ''), 'Microsoft', 'Windows', 'Start Menu', 'Programs', 'Startup', 'Bambu Filament Guard.lnk')

DEFAULTS = {
    # "Enough" asks for the need plus a reserve, because the AMS's figure is an estimate: the larger of margin_pct of
    # the need and spool_reserve_pct of a spool's full weight (30 g on a 1 kg spool), the largest spool's of those the
    # filament could be printed from; a spool whose full weight the printer does not report, or whose amount was
    # entered by hand, counts as a 1 kg spool there. The AMS counts what it feeds, so its error grows with what the
    # spool has given, and is largest when the spool is nearly empty.
    # Measured 2026-11-19 (H2D): a 1 kg spool reported at 105 g ran dry after 84-85 g of a print that needed 85.3 g.
    'margin_pct': 10,
    'spool_reserve_pct': 3,
    'colour_tolerance': 40,      # how far a spool's colour may be from the project's and still count as that colour (0..765;
                                 # Bambu's PLA Basic red and PLA Silk+ red are 31 apart, black and dark grey 190)
    # Which results open the full card, which stays until closed. Add "UNKNOWN" to be told about spools without a
    # remaining amount; remove "COLOUR" when the colours of your projects are not the colours you print in. SHORT and
    # MISSING open it whether named here or not (Guard.opening).
    'popup_on': ['SHORT', 'MISSING', 'COLOUR', 'SPLIT', 'TIGHT'],
    'ok_seconds': 8,             # a result that is not in popup_on shows as one line for this long; 0 = shows nothing
    'at_send': True,             # check again when "Send print job" opens, and show a warning beside that dialog
    'poll_seconds': 2,
    'printers': {},              # optional, per serial: {"ip": "192.168.1.50"}, or that address as plain text, when the printer is not announced on this LAN
    # Learn from previous prints, per tray, how far its reading can be trusted (guard_learn.py): the guard follows a
    # printer it has checked while it prints (read only, as for entered amounts), and a check counts a tray with less
    # where the tray's history shows its reading runs high, and a print with more where it shows prints take more. Off:
    # nothing is followed or corrected for it; what was learned is kept.
    'learn': True,
    # Experimental, with learning on: once the printer has enough scored prints and readings at empty, the reserve is
    # measured from the guard's own past forecast errors instead of the fixed one above, and may be smaller (never below
    # 5 g or 2 % of the need). Off unless turned on: it loosens a check on evidence that cannot see a change in what
    # spools read at empty (docs/learning.md, "What the measured reserve cannot see"), and nothing of the learning has
    # yet followed a real print. Off, no answer is looser than the fixed reserve and 1.3.0's rules give.
    'measured_reserve': False,
    'empty_spool_g': 250,        # the empty spool's weight the amount window starts with: the last one entered there (a Bambu spool: about 250 g)
    # Pre-flight (guard_preflight.py): a moisture-sensitive filament (PETG, PA, PC, TPU, PVA ...) in an AMS at or above this
    # humidity is flagged, with the spool's own drying temperature and time. The percentage is what the AMS reports where it
    # has a sensor for one; otherwise its 1-5 level (5 = driest, as Bambu Studio reads it) at or below humidity_warn_level.
    # Defaults of the guard's own, not Bambu's: the owner's H2D read 39 % (level 2) in an AMS holding PETG.
    'humidity_warn_pct': 30,
    'humidity_warn_level': 2,
    # Installs new releases of the guard by itself, while Bambu Studio is closed (guard_update.py): it asks GitHub once a
    # day. Off: the guard makes no internet connection.
    'auto_update': True,
}
SEVERITY = {'OK': 0, 'UNKNOWN': 1, 'TIGHT': 2, 'SPLIT': 3, 'SHORT': 4, 'MISSING': 4, 'COLOUR': 4}
BUSY = ('RUNNING', 'PAUSE', 'PREPARE', 'SLICING')         # a job is on the printer: it draws, or is about to draw, on the spools (SLICING: in Bambu's cloud, for this printer)
STATE_LOCK = threading.RLock()                            # where Windows' named mutexes are not to be had (see state_lock)
LINK_NUMBER = itertools.count(1)


def number(low, high):
    return (lambda v: type(v) in (int, float) and low <= v <= high), f'a number from {low} to {high}'

ON_OFF = (lambda v: type(v) is bool), 'true or false'
# What config.json may hold for each setting: (is this value one?, what one is, in words). A value that is none is not
# used: "poll_seconds": "2" once ended the watcher's thread, "popup_on": null every card, "learn": "off" left learning on.
SETTINGS = {'margin_pct': number(0, 1000), 'spool_reserve_pct': number(0, 100), 'colour_tolerance': number(0, 765),
            'popup_on': ((lambda v: type(v) is list and all(type(s) is str and s.upper() in SEVERITY and s.upper() != 'OK' for s in v)),   # in any case of letters; read in capitals
                         'a list of ' + ', '.join(f'"{s}"' for s in SEVERITY if s != 'OK')),
            'ok_seconds': number(0, 3600), 'at_send': ON_OFF, 'poll_seconds': number(0.2, 30), 'learn': ON_OFF, 'measured_reserve': ON_OFF, 'empty_spool_g': number(0, 5000),
            'humidity_warn_pct': number(0, 100), 'humidity_warn_level': number(1, 5), 'auto_update': ON_OFF}

def shown(value):
    """A value of config.json as it is written there, cut short."""
    text = json.dumps(value)
    return text if len(text) <= 40 else text[:39] + '…'

def fixed_addresses(held, wrong):
    """config.json's "printers" as {serial: {'ip': address}}. An address may be written {"ip": "192.168.1.50"} or as the
    plain text "192.168.1.50"; an entry that is neither is left out, and `wrong` gets a line for it."""
    if type(held) is not dict:
        wrong.append(f'printers in config.json is {shown(held)}, not {{"<serial>": {{"ip": "<address>"}}}}: the default is in use'); return {}
    out = {}
    for serial, entry in held.items():
        ip = entry.get('ip') if type(entry) is dict else entry
        if type(ip) is str and ip.strip(): out[serial] = dict(entry if type(entry) is dict else {}, ip=ip.strip())
        else: wrong.append(f'printers in config.json: the address for the printer …{serial[-4:]} is {shown(entry)}, not "<address>" or {{"ip": "<address>"}}: it is left out')
    return out

def config_held():
    """(the JSON object config.json holds, None), or ({}, why) when it cannot be read as one; ({}, None) without a file.
    A byte order mark before the JSON is fine: Windows PowerShell 5.1 and older Notepad write one."""
    try:
        with open(CONFIG, encoding='utf-8-sig') as f: held = json.load(f)
    except FileNotFoundError: return {}, None
    except ValueError as e: return {}, str(e)
    return (held, None) if type(held) is dict else ({}, 'it does not hold a JSON object')

def bring_settings(before):
    """Copies the config.json of the layout up to 1.4.0 (`before`: beside a guard's script) to where the settings are
    now, as it is, when there are none there yet; True when it did. The old file stays where an older guard reads it."""
    if os.path.exists(CONFIG) or not os.path.isfile(before): return False
    os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
    temp = f'{CONFIG}.{os.getpid()}.new'
    try:
        with open(before, 'rb') as f, open(temp, 'wb') as copy: copy.write(f.read()); copy.flush(); os.fsync(copy.fileno())
        os.replace(temp, CONFIG)
    finally:
        with contextlib.suppress(OSError): os.remove(temp)
    log(f'settings brought over from {before}')
    return True

def load_config():
    """The settings: DEFAULTS, with what config.json holds in their place; with none in the state folder yet, a
    config.json beside the script is brought over first (bring_settings). Every value is checked (SETTINGS,
    fixed_addresses): one that is not what its setting takes leaves that setting alone at its default. cfg['_wrong'] has
    a line for each, for a name that is no setting, for an address under a serial number that is no printer's in Bambu
    Studio (in any case of letters), and for a file that cannot be read (and is not there when nothing is wrong): the
    guard shows them on a card when it starts, the self-test as failures. They are logged here and never saved."""
    cfg, wrong = dict(DEFAULTS), []
    try: bring_settings(CONFIG_BEFORE); held, why = config_held()
    except OSError as e: held, why = {}, f'{e.__class__.__name__}: {e}'
    if why: wrong.append(f'config.json cannot be read ({why}): the defaults are in use')
    for key, (fits, what) in SETTINGS.items():
        if key in held and fits(held[key]): cfg[key] = held[key] if key != 'popup_on' else list(dict.fromkeys(s.upper() for s in held[key]))
        elif key in held: wrong.append(f'{key} in config.json is {shown(held[key])}, not {what}: the default is in use')
    wrong += [f'"{key}" in config.json is no setting of the guard: it is not used' for key in held if key not in SETTINGS and key != 'printers']   # "margin_pc": 25 left the margin at 10 without a word
    if 'printers' in held:
        cfg['printers'] = fixed_addresses(held['printers'], wrong)
        try: known = {s.upper() for s in bs_conf().get('access_code', {})}
        except Exception: known = None                       # which printers there are cannot be told now: the self-test says that
        wrong += [f'printers in config.json: Bambu Studio holds no LAN access code for a printer …{serial[-4:]}: its address is not used'
                  for serial in cfg['printers'] if known is not None and serial.upper() not in known]
    for line in wrong: log(line)
    if wrong: cfg['_wrong'] = wrong
    return cfg

def settings_note(cfg):
    """The card for settings that are not in use, as Card.note takes it: (headline, lines, tone). None: nothing is wrong."""
    if not cfg.get('_wrong'): return None
    return 'Settings in config.json are not in use', [(False, line + '.') for line in cfg['_wrong']] + [(None, f'The file is {CONFIG}. The guard reads it when it starts.')], 'danger'

def typed_grams(text):
    """The grams typed into a field ('1 012,5 g'), or None when that is not a number."""
    try: g = float(str(text).replace(',', '.').replace('g', '').replace(' ', ''))
    except ValueError: return None
    return g if math.isfinite(g) else None

def filament_on(scale, spool):
    """(grams of filament, None) for what the scale showed and what the empty spool weighs, both as typed; (None, what
    is wrong) when that is not an amount. An empty spool left blank is 0: the filament was weighed alone."""
    gross, tare = typed_grams(scale), typed_grams(spool) if str(spool).strip() else 0.0
    if gross is None or not 0 < gross <= 15000: return None, 'The weight on the scale: a number of grams between 1 and 15000.'
    if tare is None or not 0 <= tare <= 5000: return None, 'The empty spool: a number of grams between 0 and 5000.'
    if gross <= tare: return None, 'The scale shows no more than the empty spool weighs: no filament would be left.'
    if gross - tare > 10000: return None, 'More than 10000 g of filament: not a spool.'
    return gross - tare, None

def weigh_doubt(grams, reading):
    """'' when a spool weighed at `grams` of filament is within what a gauge can be out of the printer's `reading`, either
    way (guard_learn.DRY_MOST); else the line the weigh-in window shows in place of saving. A slipped key, another spool
    on the scale or a reading that has moved on since would be kept as what the tray reads at empty, and count every
    tray of the printer lower. Saving again takes the weight as right."""
    import guard_learn
    apart = abs(grams - reading)
    if apart <= guard_learn.DRY_MOST: return ''
    return f'{grams:.0f} g weighed, {reading:.0f} g read by the printer: {apart:.0f} g apart. Save again if the weight is right.'

class SettingsUnreadable(OSError):
    """config.json holds what cannot be read as settings (written by hand, with a comma too many): no setting is saved
    over it. The message says where reading stopped."""

def save_config(cfg, key=None):
    """Sets one setting (key) in config.json to what cfg has for it; without a key, every setting cfg has. The file is
    read again and that key alone changed in it: the guard's own copy is as old as its start, and writing that would
    undo what was edited by hand since. Only what differs from DEFAULTS is in the file (a full copy would pin today's
    defaults for good), so a setting back at its default leaves it. The new file is written beside the old one, flushed
    to the disk and put in place by a replace: a guard ended meanwhile leaves the settings as they were, not an empty
    file. A file that cannot be read (written by hand, with a comma too many) is not written over: SettingsUnreadable.
    Replaced by the one setting saved, with a copy kept beside it, it read well at the next start, and nothing then
    said that what was written in it by hand (a margin of 25, a printer's address) was no longer in use."""
    os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
    held, why = config_held()
    if why: raise SettingsUnreadable(f'config.json cannot be read ({why}), and is not written over: what was written in it by hand would be lost')
    saved = [key] if key else [k for k in DEFAULTS if k in cfg]
    for k in saved:
        if cfg[k] == DEFAULTS[k]: held.pop(k, None)
        else: held[k] = cfg[k]
    temp = f'{CONFIG}.{os.getpid()}.new'
    try:
        with open(temp, 'w', encoding='utf-8') as f: json.dump(held, f, indent=1); f.flush(); os.fsync(f.fileno())
        os.replace(temp, CONFIG)
    finally:
        with contextlib.suppress(OSError): os.remove(temp)
    left = [line for line in cfg.get('_wrong') or [] if not any(line.startswith(f'{k} in config.json is ') for k in saved)]   # what was wrong with a setting saved is no longer in the file
    if left: cfg['_wrong'] = left
    else: cfg.pop('_wrong', None)

LOST = [0]                                                # the lines guard.log did not take since the last one it took
CONTROL = re.compile(r'[\x00-\x1f\x7f-\x9f\u2028\u2029]')   # line breaks and the other control characters: none of them goes into the log

def log(msg):
    """One line into guard.log, with its time. It raises nothing: a log that could not be written (the disk full, the file
    held by another program) once cost a warning its card, and ended the watcher and the card's loop for good. The lines
    lost are counted, and the next line that is written says how many. A message is one line whatever it holds: a job
    or project name with a line break in it, from the printer or a file, forged lines of a log users paste into reports."""
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
        path, lost = os.path.join(STATE_DIR, 'guard.log'), LOST[0]
        try:
            if os.path.getsize(path) > 1_000_000: os.replace(path, path + '.1')
        except OSError: pass
        with open(path, 'a', encoding='utf-8', errors='backslashreplace') as f:
            f.write(time.strftime('%Y-%m-%d %H:%M:%S ') + (f"({lost} line{'s' if lost != 1 else ''} before this one could not be written) " if lost else '') + CONTROL.sub(' ', f'{msg}') + '\n')
        LOST[0] -= lost
    except (OSError, ValueError): LOST[0] += 1

def packaged():
    """Whether this is the packaged guard: build.py puts the scripts in app/, beside a Python and a Tcl/Tk of their own."""
    return os.path.basename(HERE) == 'app'

def missing(package):
    """What to say of a Python package the guard cannot import. Run from source: how to install it. The packaged guard
    has no pip and a Python of its own: there its folder is incomplete, and unzipping it again is what helps."""
    return f"the guard's folder is incomplete ({package} is missing): unzip the guard again" if packaged() else f'the Python package {package} is missing (pip install {package})'

class StateBusy(OSError):
    """The state folder's files could not be had: another holder kept them past the wait, or a program outside the guard
    held a file past the retries of a write."""

_K32, _MUTEXES = [], {}

def _kernel32():
    if not _K32:
        try:
            k = ctypes.WinDLL('kernel32', use_last_error=True)
            k.CreateMutexW.restype, k.CreateMutexW.argtypes = ctypes.c_void_p, (ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p)
            k.WaitForSingleObject.restype, k.WaitForSingleObject.argtypes = ctypes.c_uint32, (ctypes.c_void_p, ctypes.c_uint32)
            k.ReleaseMutex.restype, k.ReleaseMutex.argtypes = ctypes.c_int, (ctypes.c_void_p,)
        except (AttributeError, OSError): k = None
        _K32.append(k)
    return _K32[0]

@contextlib.contextmanager
def state_lock(wait=10.0):
    """Sole use of the state folder's files (state.json, learned.json, profiles/) for a read, or a read and its write:
    one holder at a time across the threads of this process and across processes (the watcher, a command beside it,
    whose read-modify-writes would otherwise undo each other). A Windows named mutex, named after the folder: the thread
    that holds it may take it again, and it is let go when its holder ends, even by a crash. StateBusy after `wait`."""
    k32 = _kernel32()
    if k32 is None:
        with STATE_LOCK: yield
        return
    name = 'Local\\' + APP + '-files-' + hashlib.sha1(os.path.abspath(STATE_DIR).lower().encode('utf-8')).hexdigest()[:16]
    handle = _MUTEXES.get(name) or k32.CreateMutexW(None, False, name)
    if not handle: raise StateBusy(f'no lock could be made for the state folder (error {ctypes.get_last_error()})')
    handle = _MUTEXES.setdefault(name, handle)                                    # kept only once made: a None kept here was StateBusy for good
    if k32.WaitForSingleObject(handle, int(wait * 1000)) not in (0, 0x80):        # 0x80: its last holder ended without letting go: ours now
        raise StateBusy(f'the state folder was held elsewhere for more than {wait:.0f} s')
    try: yield
    finally: k32.ReleaseMutex(handle)

KEPT = ('state.json', 'learned.json', 'update.json')                    # the files whose last good copy is kept beside them (<name>.bak): what they hold cannot be had
                                                          # again. A per-layer profile can, from its slice, and goes with it: it keeps none.

def held_json(path, empty):
    """What a JSON file holds, when that is of the kind of `empty` (an object); ValueError as for a file that is no JSON
    when it is not (null, a list): the guard wrote no such file, and every change of it would raise."""
    with open(path, encoding='utf-8') as f: data = json.load(f)
    if type(data) is not type(empty): raise ValueError(f'it holds a {type(data).__name__}')
    return data

def read_json(path, empty):
    """A JSON file of the state folder, read under state_lock: `empty` when there is none. A program outside the guard
    holding it is waited for, then StateBusy. A damaged file (cut short, zeros after a power cut, JSON that is no
    object) is set aside as <name>.damaged: kept in place, it would make every later read fail. In its place, or in
    place of a file that is gone (a guard ended between the two steps of a write), its last good copy is taken,
    <name>.bak (write_json): the file as it was one write earlier, where `empty` would lose every entered amount. That
    copy then is the file. Only without one is `empty` returned. The log says which."""
    name, bak = os.path.basename(path), path + '.bak'
    with state_lock():
        for attempt in range(40):
            try: return held_json(path, empty)
            except FileNotFoundError:
                if not os.path.exists(bak): return empty
                lost = f'{name} was gone'
            except PermissionError: time.sleep(0.05); continue
            except ValueError:
                with contextlib.suppress(OSError): os.replace(path, path + '.damaged')
                lost = f'{name} was damaged: set aside as {name}.damaged'
            try: data = held_json(bak, empty); os.replace(bak, path)
            except PermissionError: time.sleep(0.05); continue
            except FileNotFoundError: log(f'{lost}, starting empty'); return empty
            except ValueError:
                with contextlib.suppress(OSError): os.replace(bak, bak + '.damaged')
                log(f'{lost}, and its last good copy cannot be read either: starting empty'); return empty
            log(f'{lost}: its last good copy, {name}.bak, is used'); return data
        raise StateBusy(f'{name} is held by another program')

def write_json(path, data, **how):
    """Writes a JSON file of the state folder whole (call under state_lock): to a temp file of this process and thread,
    flushed to the disk, then put in place by a replace, which a reader never sees half done. Flushed first: NTFS
    journals the rename and not the file's data, and a power cut seconds later left the new name on a file of zeros.
    The file a KEPT one replaces stays beside it as <name>.bak (a rename, not a copy), for read_json to fall back on.
    Windows refuses a replace while a program outside the guard holds the file: it is tried again for two seconds,
    then StateBusy, and the file is as it was (or is its .bak, which the next read puts back). The temp file goes
    whatever ended the write."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temp = f'{path}.{os.getpid()}.{threading.get_ident()}.new'
    try:
        with open(temp, 'w', encoding='utf-8') as f: json.dump(data, f, **how); f.flush(); os.fsync(f.fileno())
        for attempt in range(40):
            try:
                if os.path.basename(path) in KEPT and os.path.exists(path): os.replace(path, path + '.bak')
                os.replace(temp, path); return
            except PermissionError: time.sleep(0.05)
    finally:
        with contextlib.suppress(OSError): os.remove(temp)
    raise StateBusy(f'{os.path.basename(path)} could not be written: another program holds it')

def forget_copy(path):
    """Removes the last good copy of a state file (<path>.bak), for whatever has just written out of that file something
    the user asked to forget (an entered amount, a tray's history, a weigh-in): the copy still held it, and gave it
    back when the file was next damaged. The file's next write keeps a copy again. A copy that cannot be removed now
    (the folder held elsewhere) is said in the log, not raised: what was to be forgotten is out of the file itself."""
    name = os.path.basename(path)
    try:
        with state_lock(): os.remove(path + '.bak')
    except FileNotFoundError: pass
    except OSError as e: log(f'{name}.bak could not be removed ({e.__class__.__name__}): what was forgotten stays in it until {name} is next written')

def load_state():
    """The state file ({} when there is none; see read_json)."""
    return read_json(os.path.join(STATE_DIR, 'state.json'), {})

def save_state(state):
    with state_lock(): write_json(os.path.join(STATE_DIR, 'state.json'), state, indent=1)

def update_state(change):
    """Reads the state file, lets change(state) alter it, and writes it when it differs: one step, which no other thread
    or process can come between. Returns what change returns. StateBusy when the file cannot be had or written: the
    state is then as it was, and the caller is the one to try again (a count-down is not taken as done until written)."""
    with state_lock():
        state = load_state(); before = json.dumps(state, sort_keys=True)
        out = change(state)
        if json.dumps(state, sort_keys=True) != before: save_state(state)
        return out


# ---------------------------------------------------------------- what the print needs: the sliced G-code

def read_head(stream, limit=4 << 20):
    """The text of a G-code file up to the end of its settings block (about 70 kB of a file that runs to 100 MB)."""
    buf = b''
    while len(buf) < limit and b'; CONFIG_BLOCK_END' not in buf:
        chunk = stream.read(1 << 16)
        if not chunk: break
        buf += chunk
    return buf.decode('utf-8', 'replace')

def split_list(value):
    """Bambu Studio writes text lists with ';' and number lists with ','."""
    value = value.strip()
    parts = value.split(';') if (';' in value or value.startswith('"')) else value.split(',')
    return [p.strip().strip('"') for p in parts]

def parse_plate(text):
    """{'printer_model', 'time', 'layers', 'filaments': [{slot, type, fid, colour, name, grams, nozzle, density}]} from the
    head of a Bambu Studio G-code. None while the file is not complete (Bambu Studio writes the totals last). grams is
    None for a filament in use that Bambu Studio gives no weight: how much it needs cannot be told."""
    if '; HEADER_BLOCK_END' not in text or '; CONFIG_BLOCK_END' not in text: return None
    head, _, body = text.partition('; HEADER_BLOCK_END')
    def header(key):
        m = re.search(r'^; ' + re.escape(key) + r'[ \t]*:[ \t]*(.*)$', head, re.M)       # not \s: across a line end, a line without a value takes the next line for it
        return m.group(1).strip() if m else None
    def setting(key):
        m = re.search(r'^; ' + re.escape(key) + r' = (.*)$', body, re.M)
        return split_list(m.group(1)) if m and m.group(1).strip() else []
    weights = header('total filament weight [g]')
    if weights is None: return None
    totals, weights = weights, [float(w) for w in weights.split(',') if w.strip()]
    if not all(math.isfinite(w) for w in weights): raise ValueError(f'a filament total that is not an amount: "{totals}"')    # float() takes "nan" and "inf"
    types, colours, fids, names = setting('filament_type'), setting('filament_colour'), setting('filament_ids'), setting('filament_settings_id')
    used = header('filament')                      # the slots the totals belong to, e.g. "1,3,4"
    if used: slots = [int(s) for s in used.split(',') if s.strip()]
    elif len(weights) == len(types): slots = list(range(1, len(types) + 1))
    else: raise ValueError(f'{len(weights)} filament totals for {len(types)} filaments and no "; filament:" line to place them')
    if len(slots) != len(weights): raise ValueError(f'{len(weights)} filament totals for the {len(slots)} filaments in use')
    # Two nozzles (H2D, H2C): filament_map says which nozzle prints each slot, 1 = left, 2 = right. A spool can only
    # be used by the nozzle its AMS is plumbed to, so the nozzle is part of what "enough" means.
    nozzle_of = setting('filament_map') if len(setting('nozzle_diameter')) > 1 else []
    def at(lst, slot, default=''): return lst[slot - 1] if 0 < slot <= len(lst) else default
    def numbers(key):
        try: return [float(v) for v in (header(key) or '').split(',') if v.strip()]
        except ValueError: return []
    def figures(key):                              # a list of numbers of the settings block, None for what is not one
        out = []
        for v in setting(key):
            try: out.append(float(v))
            except ValueError: out.append(None)
        return out
    temps = figures('nozzle_temperature')          # the nozzle temperature each slot prints at
    lengths, densities = numbers('total filament length [mm]'), numbers('filament_density')    # for each filament in use, like the totals; for each slot
    if len(lengths) != len(weights): lengths = []
    filaments = []
    for n, (slot, grams) in enumerate(zip(slots, weights), start=1):
        if grams <= 0:
            # 0.00 g is also what Bambu Studio writes for a filament that is printed, when its profile has density 0 (a
            # profile made by hand, until one is entered). Dropped as not in use, a two-colour plate once read "enough" on
            # the other colour alone. In use: with a length above 0, whether or not "; filament:" names the slots (a header
            # without that line gives every slot a total); or named by "; filament:" and of density 0. A header without
            # that line and without a length for each total has nothing to tell a slot that is not used from one that
            # cannot be weighed: there a slot at 0 is left out, as it always was (docs/limits.md).
            if not (at(lengths, n, 0.0) > 0 or used and at(densities, slot, None) == 0): continue
            grams = None
        filaments.append({'slot': slot, 'type': at(types, slot, '?'), 'fid': at(fids, slot), 'colour': at(colours, slot, '#808080')[:7].upper(),
                          'name': re.sub(r'\s*@.*$', '', at(names, slot)), 'grams': grams,
                          'nozzle': {'1': 'left', '2': 'right'}.get(at(nozzle_of, slot)), 'density': at(densities, slot, None),
                          'temp': (lambda t: int(t) if t is not None and t == int(t) else t)(at(temps, slot, None))})
    time_line = re.search(r'total estimated time: ([^;\n]+)', head)
    layers = header('total layer number')
    return {'printer_model': (setting('printer_model') or [''])[0], 'time': time_line.group(1).strip() if time_line else '',
            'layers': int(layers) if layers and layers.isdigit() else None, 'filaments': filaments,
            # the nozzles the slice was made for, in filament_map's order (1 = left, 2 = right on two nozzles)
            'nozzle_diameters': [d for d in figures('nozzle_diameter') if d is not None], 'nozzle_types': setting('nozzle_type')}

def plates_of_file(path):
    """[(label, plate)] of a .gcode file or of every sliced plate in a .gcode.3mf; the plate is None for a plate of a 3MF
    whose G-code is not complete, which the caller has to say: left out, the rest would pass for the whole file.
    ValueError, with the reason, for a file that is not one or cannot be read: a 3MF that is damaged, cut short or
    encrypted included."""
    with open(path, 'rb') as f: zipped = f.read(2) == b'PK'  # a 3MF by how it begins: cut short, is_zipfile no longer knows it (Python 3.15), and it was then called an incomplete G-code file
    if zipped or zipfile.is_zipfile(path):
        import zlib
        out = []
        try:
            with zipfile.ZipFile(path) as z:
                names = sorted((n for n in z.namelist() if re.fullmatch(r'Metadata/plate_\d+\.gcode', n)), key=lambda n: int(re.findall(r'\d+', n)[0]))
                for n in names:
                    with z.open(n) as f: out.append(('plate ' + re.findall(r'\d+', n)[0], parse_plate(read_head(f))))
        except (zipfile.BadZipFile, zlib.error, RuntimeError, EOFError) as e: raise ValueError(f'this 3MF cannot be read ({e})')
        if not out: raise ValueError('no sliced plate in this 3MF: slice it first (a project file holds no G-code)')
        return out
    with open(path, 'rb') as f: plate = parse_plate(read_head(f))
    if not plate: raise ValueError('not a complete Bambu Studio G-code file')
    return [('', plate)]

def plates_together(plates):
    """One plate that needs what the plates of a file need together, for "Print all plates": the grams of each filament
    added up over the plates. A filament is one material, colour, product and nozzle, whichever slot it is in; without
    a weight on one plate (parse_plate) it has none in all. 'plates' of a filament: the plates it is printed on, by
    their place in the file. Each of them is a print of its own, with a start of its own (assess)."""
    sums = {}
    for n, plate in enumerate(plates, start=1):
        for f in plate['filaments']:
            key = (f['type'].upper(), f['colour'], f['fid'], f['nozzle'])
            if key not in sums: sums[key] = dict(f, plates=[n]); continue
            sums[key]['grams'] = None if None in (sums[key]['grams'], f['grams']) else sums[key]['grams'] + f['grams']
            if n not in sums[key]['plates']: sums[key]['plates'].append(n)
    return {'printer_model': plates[0]['printer_model'], 'time': '', 'layers': None, 'filaments': list(sums.values())}

def lines_of(stream, size=1 << 20):
    """The lines of a binary stream, read in large pieces: a 3MF member's own readline is too slow for 4 million lines."""
    rest = b''
    while True:
        chunk = stream.read(size)
        if not chunk: break
        lines = (rest + chunk).split(b'\n'); rest = lines.pop()
        yield from lines
    if rest: yield rest

# The lines that move filament or say where it goes, indented or not: a move or "G92" with an E, read only up to a
# comment, and an X or Y before or after the E when there is one (a move along X or Y, not of the filament alone); a
# filament selected; the start of a layer; absolute or relative extrusion. The X or Y is caught as one letter, not cut
# out of the line: a 100 MB file has two and a half million such moves. What comes before the E is read once and
# never again ("*+" and "?+" give nothing back; Python 3.11 on). Read as "any text, then an X or Y, then any text",
# a line of 60,000 characters without an E had every X and Y of it tried as that one: seconds, and four times as
# many at twice the length, on the watcher's thread. Custom G-code goes into a slice as its author wrote it.
GCODE_STEP = re.compile(rb'[ \t]*(?:G([0-3]|92)[ \t][^;EXY\n]*+([XY])?+[^;E\n]*+E([-+]?(?:\d+\.?\d*|\.\d+))(?:[^;\n]*?([XY]))?|T(\d+)|M73 L(\d+)|M8([23])(?![\d.]))')
PURGE_MARKS = (b'; FLUSH_START', b'; FLUSH_END', b'; VFLUSH_START', b'; VFLUSH_END', b';VG1')
VG1_E = re.compile(rb';VG1[^;\n]*?[ \t]E([-+]?(?:\d+\.?\d*|\.\d+))')
PROFILE_TOLERANCE = (0.02, 0.002)            # grams, and share of the total: how far a filament's sum may be from the header's

def layer_profile(stream, plate, why=None):
    """{'layers': {slot: [grams in layer 0, layer 1, ..., the last layer]}, 'purge': {slot: [of those, the purge]},
    'pushed': {slot: [of the purge, the nozzle's content charged to this filament (+) or taken off it (-)]},
    'changes': [[slot it replaced, slot loaded, nozzle (0 right or only, 1 left), layer, grams the loaded filament purged]]} for each
    filament of the plate, from its whole G-code (a 100 MB file in about two seconds), or None when the G-code is not
    understood; why, a list, then gets the reasons. The printed grams are layers less purge. A layer starts at "M73 L<n>", the number the printer reports as
    layer_num; layer 0 is what comes before. "T<n>" selects slot n + 1 (T255 and above are not filaments).
    Counted as Bambu Studio counts its header totals, measured on its 02.09.01.70 slices for the A1, P1, X1, H2, P2S,
    A2L, X2D and H3C families (each filament within 0.005 g):
      - the moves along X or Y that extrude (a positive E), anywhere in the file;
      - the purge at each filament change: the extruding moves inside "; FLUSH_START" .. "; FLUSH_END" (A1, P1, X1),
        or the ";VG1 E<n>" comments inside "; VFLUSH_START" .. "; VFLUSH_END" (the printer purges by itself: H2, P2S,
        A2L, X2D, H3C). Of a change's purge, as much as the nozzle holds (nozzle_volume, of that filament's nozzle) is
        the filament it pushes out, the rest the filament loaded; a nozzle's first filament pushes nothing out.
    Not counted: moves of the filament alone outside a purge (retract, unretract, load, prime), and an E on any other
    command. A filament whose sum is further from the header's total than PROFILE_TOLERANCE is not understood; within it,
    its lists are scaled to the total, so they add up to it exactly. None also for a file that is not the one the plate
    was read from (its totals differ), that ends before its first or its last layer, whose layers are out of order, or
    that lacks a filament's density or diameter, or the weight of a filament in use (parse_plate)."""
    def refuse(reason):
        if why is not None: why.append(reason)
    head, lines = {}, lines_of(stream)
    for line in lines:
        if line.startswith(b'; HEADER_BLOCK_END'): break
        key, colon, value = line[2:].partition(b':')
        if colon and line.startswith(b'; '): head[key.strip()] = value.strip()
    else: return refuse('it has no header')
    for line in lines:                                 # the settings block: each slot's nozzle, and what a nozzle holds
        if line.startswith(b'; CONFIG_BLOCK_END'): break
        key, equals, value = line[2:].partition(b' = ')
        if equals and key in (b'filament_map', b'nozzle_diameter', b'nozzle_volume'): head[key] = value.strip()
    else: return refuse('it has no settings block')
    def numbers(key):
        try: return [float(v) for v in head.get(key, b'').split(b',') if v.strip()]
        except ValueError: return []
    if any(f['grams'] is None for f in plate['filaments']): return refuse('a filament of it has no weight in the header')
    if [w for w in numbers(b'total filament weight [g]') if w > 0] != [f['grams'] for f in plate['filaments']]: return refuse('its totals are not the plate\'s: the file has changed')
    density, diameter, holds = numbers(b'filament_density'), numbers(b'filament_diameter'), numbers(b'nozzle_volume')
    nozzle_of = [int(z) - 1 for z in numbers(b'filament_map')] if len(numbers(b'nozzle_diameter')) > 1 else []
    mm = {}                                            # (slot, layer): [mm printed, mm purged]
    changes, change, held, since = [], None, {}, 0.0   # filament changes, (pushed out, loaded, nozzle, layer, mm purged); each nozzle's filament
    tool, layer, run, purged, absolute, at, flushing, venting = None, 0, 0.0, 0.0, False, 0.0, False, False
    step_of = GCODE_STEP.match
    for line in lines:
        if line[:1] == b';':
            if not line.startswith(PURGE_MARKS): continue
            if line.startswith(b';VG1'):
                m = VG1_E.match(line)
                if venting and m and float(m.group(1)) > 0: purged += float(m.group(1)); since += float(m.group(1))
            elif line.startswith(b'; FLUSH_'): flushing = line.startswith(b'; FLUSH_START')
            else: venting = line.startswith(b'; VFLUSH_START')
            continue
        m = step_of(line)
        if m is None: continue
        move, x_or_y, e, y_or_x, t, new_layer, mode = m.groups()
        if e is not None:
            if move == b'92': at = float(e); continue
            step = float(e)
            if absolute: step, at = step - at, step
            if step <= 0: continue
            if flushing: purged += step; since += step
            elif x_or_y or y_or_x: run += step
        elif t is not None:
            if int(t) < 255 and int(t) + 1 != tool:
                if run or purged: cell = mm.setdefault((tool, layer), [0.0, 0.0]); cell[0] += run; cell[1] += purged; run = purged = 0.0
                if change: changes.append(change + (since,))
                tool, since = int(t) + 1, 0.0
                z = nozzle_of[tool - 1] if tool <= len(nozzle_of) else 0
                change = (held[z], tool, z, layer) if held.get(z) not in (None, tool) else None; held[z] = tool
        elif new_layer is not None:
            if int(new_layer) < layer: return refuse('its layers are out of order')     # "from this layer to the end" would mean nothing
            if run or purged: cell = mm.setdefault((tool, layer), [0.0, 0.0]); cell[0] += run; cell[1] += purged; run = purged = 0.0
            layer = int(new_layer)
        else: absolute = mode == b'2'
    if run or purged: cell = mm.setdefault((tool, layer), [0.0, 0.0]); cell[0] += run; cell[1] += purged
    if change: changes.append(change + (since,))
    last = layer
    if not last: return refuse('it ends before its first layer')
    if plate.get('layers') and last != plate['layers']: return refuse(f"it ends at layer {last} of {plate['layers']}")
    if len(plate['filaments']) == 1:                  # one filament: what runs before any "T" is that one
        for (slot, n), (p, q) in list(mm.items()):
            if slot is None: cell = mm.setdefault((plate['filaments'][0]['slot'], n), [0.0, 0.0]); cell[0] += p; cell[1] += q
    for f in plate['filaments']:
        slot = f['slot']
        if slot > min(len(density), len(diameter)) or density[slot - 1] <= 0 or diameter[slot - 1] <= 0: return refuse(f'filament {slot} has no density or diameter')
    area = lambda slot: math.pi * (diameter[slot - 1] / 2) ** 2
    # The header charges a nozzle's content to the filament it held, at the change, while the spool of the filament
    # loaded supplies the whole purge. The profile follows the header (its totals are the guard's measure of the need),
    # and keeps that share apart, as 'pushed', so that the spools' own view can be had back from it.
    pushed = {}                                        # (slot, layer): mm3 of the purge that is the filament pushed out
    for out_of, into, z, n, purge_mm in changes:
        if max(out_of, into) > min(len(density), len(diameter)): continue
        volume = min(holds[z] if z < len(holds) else 0.0, purge_mm * area(into))
        pushed[out_of, n] = pushed.get((out_of, n), 0.0) + volume; pushed[into, n] = pushed.get((into, n), 0.0) - volume
    out, off, scale = {'layers': {}, 'purge': {}, 'pushed': {}}, [], {}
    for f in plate['filaments']:
        slot, total = f['slot'], f['grams']
        per_mm3 = density[slot - 1] / 1000
        printed = [mm.get((slot, n), (0.0, 0.0))[0] * area(slot) * per_mm3 for n in range(last + 1)]
        purge = [(mm.get((slot, n), (0.0, 0.0))[1] * area(slot) + pushed.get((slot, n), 0.0)) * per_mm3 for n in range(last + 1)]
        counted = sum(printed) + sum(purge)
        if abs(counted - total) > max(PROFILE_TOLERANCE[0], total * PROFILE_TOLERANCE[1]) or not counted:
            off.append(f'filament {slot} adds up to {counted:.3f} g, the header says {total:.2f} g ({counted - total:+.3f} g)'); continue
        out['layers'][slot] = [(p + q) * total / counted for p, q in zip(printed, purge)]
        out['purge'][slot] = [q * total / counted for q in purge]
        out['pushed'][slot] = [pushed.get((slot, n), 0.0) * per_mm3 * total / counted for n in range(last + 1)]
        scale[slot] = per_mm3 * total / counted
    out['changes'] = [[out_of, into, z, n, purge_mm * area(into) * scale[into]] for out_of, into, z, n, purge_mm in changes if into in scale and max(out_of, into) <= min(len(density), len(diameter))]
    if off:                                            # the accounting of another Bambu Studio version would show here, with a number
        for reason in off: refuse(reason)
        return None
    return out

def temp_roots():
    """The folders Bambu Studio may write its temporary G-code under, each once. Its temp folder is the one Windows
    gives a program (GetTempPath: %TMP%, else %TEMP%), not always the one Python goes by (%TEMP% before %TMP%, and
    TMPDIR before both): with only one of the two moved, the guard would watch a folder Bambu Studio never writes to.
    So that one, both variables', Python's, and Bambu Studio's own data folder."""
    roots, k32 = [], _kernel32()
    if k32:
        buf = ctypes.create_unicode_buffer(1024)
        if 0 < k32.GetTempPathW(len(buf), buf) < len(buf): roots.append(buf.value)
    roots += [os.environ.get('TMP'), os.environ.get('TEMP'), tempfile.gettempdir(), os.path.join(BS_DATA, 'tmp')]
    distinct = {}
    for root in roots:
        if root: distinct.setdefault(os.path.normcase(os.path.realpath(root)), os.path.abspath(root))    # one folder under two spellings would show each slice twice
    return list(distinct.values())

def temp_gcodes():
    """The G-code of every plate the running Bambu Studio copies have sliced: <temp>/bamboo_model/<day>/<time>#<pid>#<id>/
    Metadata/.<pid>.<n>.gcode (PartPlate::get_tmp_gcode_path, v02.09.01.70). With under 2 GB free in the temp folder
    Bambu Studio uses its own data folder instead. The folder's own path is taken as it is spelt (glob.escape): a
    "[" in it would otherwise be read as part of the pattern, and nothing found."""
    out = []
    for root in temp_roots():
        out += glob.glob(os.path.join(glob.escape(root), 'bamboo_model', '*', '*', 'Metadata', '.*.gcode'))
    return out

def project_title(gcode_path):
    """The project a temporary G-code belongs to: Bambu Studio notes the opened file in origin.txt of the session folder."""
    try:
        origin = open(os.path.join(os.path.dirname(os.path.dirname(gcode_path)), 'origin.txt'), encoding='utf-8', errors='replace').read().strip()
        if origin: return re.sub(r'(\.gcode)?\.3mf$', '', os.path.basename(origin), flags=re.I)
    except OSError: pass
    return 'Unsaved project'


# ---------------------------------------------------------------- what is left: the printer

class PrinterError(Exception): pass

UNKNOWN_MODEL = 'unknown model'                         # of a printer whose serial Bambu Studio's list of printers does not name

def bs_conf():
    s = open(os.path.join(BS_DATA, 'BambuStudio.conf'), encoding='utf-8', errors='replace').read()
    return json.loads(s[:s.rfind('}') + 1])                    # a checksum line follows the JSON

def model_by_serial_prefix():
    out = {}
    for path in glob.glob(os.path.join(BS_DATA, 'printers', '*.json')):
        try: d = json.load(open(path, encoding='utf-8'))
        except (OSError, ValueError): continue
        for v in (d.values() if isinstance(d, dict) else []):
            if isinstance(v, dict) and v.get('sn_prefix') and v.get('display_name'): out[v['sn_prefix']] = v['display_name']
    return out

def known_printers(conf):
    """[{'serial', 'model', 'name'}] for every printer Bambu Studio holds a LAN access code for; the one selected there
    first. name is what an answer calls the printer: its model, with the last four characters of its serial where
    another known printer is of the same model ("Bambu Lab P1S (…0002)"), so that the answer says which was asked."""
    models = model_by_serial_prefix()
    last = conf.get('app', {}).get('user_last_selected_machine')
    serials = sorted(conf.get('access_code', {}), key=lambda s: s != last)
    out = [{'serial': s, 'model': models.get(s[:3], UNKNOWN_MODEL)} for s in serials]
    for p in out: p['name'] = p['model'] + (f" (…{p['serial'][-4:]})" if sum(o['model'] == p['model'] for o in out) > 1 else '')
    return out

# A printer the guard does not hear may be off, or Windows Firewall keeps what it announces from pythonw (a network marked
# Public, a prompt answered "no"): the guard only listens, so both are the same silence, and the answer names both.
NOT_ANNOUNCED = ('not announcing itself on this network. Is it on? If it is, Windows Firewall may keep its announcements from the guard: allow the guard on private networks, '
                 'or give the printer\'s address in config.json: {"printers": {"<serial>": {"ip": "<address>"}}}. A printer with a public address must be named there: '
                 'an announcement is taken for a local address only')

def local_address(text):
    """text when it is an IPv4 address a printer on a local network can have, else None: no host name, no address of the
    internet at large, not this computer itself, no multicast, unspecified or reserved one."""
    try: a = ipaddress.ip_address(text if isinstance(text, str) else '')      # a number would be read as an address
    except ValueError: return None
    return text if a.version == 4 and not (a.is_global or a.is_loopback or a.is_multicast or a.is_unspecified or a.is_reserved) else None

BAMBU_DEVICE = ['urn', 'bambulab-com', 'device', '3dprinter']         # how a Bambu printer's announcement names its kind, before the version

def discover(want, seconds=8.0):
    """{serial: ip} of those of the printers `want` (serials) that announce themselves on the LAN (SSDP notices on UDP
    2021 / 1990). Only a notice of Bambu's kind of device counts, where it names one (NT, or ST in an answer to a
    search): other devices announce themselves on these ports too. The kind is "urn:bambulab-com:device:3dprinter"
    with a version after it (":1"), as UPnP device types have; asked for without the version, to the letter, no
    printer that sends one would ever have been found, and no announcement of a printer was at hand to test with.
    An announcement is not authenticated, and the access code is sent to the address it names. So it counts only for
    a serial that was asked for, and only with a local address (local_address): its Location, taken as it came, let
    one packet from any device on the network name a host on the internet. A device on the network that names itself
    is still taken for the printer (SECURITY.md); an address given in config.json is not looked for here at all."""
    socks, found = [], {}
    for port in (2021, 1990):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(('', port))
            try: s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, struct.pack('4sl', socket.inet_aton('239.255.255.250'), socket.INADDR_ANY))
            except OSError: pass
            s.settimeout(0.3); socks.append(s)
        except OSError: pass
    t0 = time.time()
    while socks and time.time() - t0 < seconds and not set(want) <= set(found):
        for s in socks:
            try: data, addr = s.recvfrom(4096)
            except OSError: continue
            h = {k.strip().lower(): v.strip() for k, v in (l.split(':', 1) for l in data.decode('utf-8', 'replace').splitlines() if ':' in l)}
            where, kind = local_address(h.get('location') or addr[0]), (h.get('nt') or h.get('st') or '').lower()
            if h.get('usn') in want and where and (not kind or kind.split(':')[:4] == BAMBU_DEVICE): found[h['usn']] = where
    for s in socks: s.close()
    return found

def printer_ip(serial, cfg, refresh=False):
    """The printer's IP: config.json, else the last one seen, else its LAN announcement (asked for at most every 10
    minutes, by a time of this printer's own, 'listened': one time for all kept a second printer from being looked for
    within ten minutes of the first). Of what discover heard, the address of this serial alone is kept. What an
    earlier version kept is not used and goes from the state file at this look, listened or not: an address that is no
    local one (it took whatever an announcement named), and whatever is kept under a key that is no serial Bambu
    Studio knows (it kept every USN it heard, for good: a burst of junk made the state file, read whole every 3
    seconds, hundreds of MB). While Bambu Studio's configuration cannot be read, no key is taken for such a one."""
    fixed = next((entry.get('ip') for s, entry in cfg.get('printers', {}).items() if s.upper() == serial.upper()), None)   # written in small letters, it is this printer's all the same
    if fixed: return fixed
    try: known = set(bs_conf().get('access_code', {})) | {serial}
    except Exception: known = None           # which serials are printers cannot be told now (Bambu Studio may be writing its configuration): what is kept for the others stays
    ours = lambda s: known is None or s in known
    tidy = lambda kept: {s: a for s, a in (kept.items() if isinstance(kept, dict) else ()) if ours(s) and local_address(a)}
    times = lambda kept: {s: t for s, t in (kept.items() if isinstance(kept, dict) else ()) if ours(s) and type(t) in (int, float)}
    state = load_state(); ips = tidy(state.get('ips', {}))
    listen = (refresh or serial not in ips) and time.time() - times(state.get('listened')).get(serial, 0) > (0 if serial not in ips else 600)
    if not listen and ips == state.get('ips', {}): return ips.get(serial)
    found = local_address(discover([serial]).get(serial)) if listen else None
    def change(st):
        st['ips'], st['listened'] = tidy(st.get('ips', {})), times(st.get('listened')); st.pop('discovered_at', None)   # 1.4.0's one time for all
        if listen: st['listened'][serial] = time.time()
        if found: st['ips'][serial] = found
        return st['ips'].get(serial)
    return update_state(change)

def merge(a, b):
    for k, v in b.items():
        if isinstance(v, dict) and isinstance(a.get(k), dict): merge(a[k], v)
        else: a[k] = v

def printer_link(ip, serial, code, client_id, on_report, on_refused=None):
    """A read-only link to the printer: it subscribes to the printer's status reports and asks once, at each
    connection, for all of them (pushall). Everything else on this channel needs Developer Mode and is not used.
    on_report gets the "print" part of every report, on the link's own thread. Returns the client; loop_stop() and
    disconnect() end it."""
    try: import paho.mqtt.client as mqtt
    except ImportError: raise PrinterError(missing('paho-mqtt'))
    def on_connect(c, userdata, flags, rc, *rest):
        if rc.is_failure if hasattr(rc, 'is_failure') else rc != 0:
            if on_refused: on_refused(str(rc))
            return
        c.subscribe(f'device/{serial}/report')
        c.publish(f'device/{serial}/request', json.dumps({'pushing': {'sequence_id': '0', 'command': 'pushall'}}))
    def on_message(c, userdata, msg):
        try: d = json.loads(msg.payload)
        except ValueError: return
        if isinstance(d, dict) and isinstance(d.get('print'), dict): on_report(d['print'])   # anything else is passed over: an error here ends the link's thread
    try: c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id)
    except AttributeError: c = mqtt.Client(client_id=client_id)
    c.username_pw_set('bblp', code)
    ctx = ssl.create_default_context(); ctx.check_hostname = False; ctx.verify_mode = ssl.CERT_NONE      # no public authority has signed the printer's certificate: whatever is shown is accepted (SECURITY.md)
    c.tls_set_context(ctx); c.on_connect = on_connect; c.on_message = on_message
    try: c.connect(ip, 8883, keepalive=30)
    except OSError as e: raise PrinterError(f'no connection to {ip} ({e.__class__.__name__})')
    c.loop_start()
    return c

def has_spools(status):
    """Is this status whole as far as the spools go? Only with the list of its AMS units in it (empty when there is
    none). A printer sends its report in pieces: a small piece of "ams" ahead of the whole ({"tray_now": ...}) read as a
    printer with nothing loaded, and ended every amount entered for an AMS tray. Without the list nothing is judged."""
    return isinstance(status.get('ams'), dict) and isinstance(status['ams'].get('ams'), list)

def can_judge(status):
    """Can the spools of this status be judged? With the list of its AMS units (has_spools). Or as a printer that has no
    AMS, judged on its external spool, on which no amount entered for an AMS tray ends: an external spool is named
    (vt_tray, vir_slot), and there is no "ams" at all, or the AMS data itself says that no unit exists (ams_exist_bits
    "0", as text or as a number). No capture shows whether an A1 mini or a P1 without an AMS sends the empty list:
    without this, one that does not was "the report still in pieces" at every check, for ever. "ams" without its list
    and without that word is the report in pieces."""
    if has_spools(status): return True
    ams, external = status.get('ams'), bool(status.get('vir_slot') or isinstance(status.get('vt_tray'), dict))
    return external and ('ams' not in status or (isinstance(ams, dict) and str(ams.get('ams_exist_bits')) == '0'))

def code_refused(why):
    """Is this refusal of a connection about the access code? why: the reason as the link gives it, paho 2's name for it
    or paho 1's number (4 = bad user name or password, 5 = not authorised). Any other is not: a printer that is still
    starting refuses with "Server unavailable", and the access code is right."""
    return str(why).strip().lower() in ('4', '5', 'bad user name or password', 'not authorized')

def read_status(ip, serial, code, wait=10.0):
    """The printer's full status, read once. A printer sends its report in pieces (the H2D its nozzles and its external
    holders in pieces of their own): it is read until it can be judged (can_judge) and no piece has come for half a
    second, three seconds at most after its first piece, and returned as it then is. Returned a second after the first
    piece once it had its AMS list, it left out a piece that followed a late list. The caller asks can_judge before it
    judges by it, and evaluate asks for the nozzles where the plate names one."""
    state, lock, full, refused, pieces = {}, threading.Lock(), threading.Event(), [], [0]
    def on_report(d):
        with lock: merge(state, d); pieces[0] += 1
        if 'gcode_state' in state: full.set()
    # a name of its own for every link: a printer drops the older of two links with one name, and checks do overlap
    c = printer_link(ip, serial, code, f'bambu-filament-guard-{os.getpid()}-{next(LINK_NUMBER)}', on_report, lambda rc: (refused.append(rc), full.set()))
    try:
        if not full.wait(wait): raise PrinterError(f'{ip} did not report its status')
        if refused: raise PrinterError(f'{ip} refused the access code Bambu Studio holds for it' if code_refused(refused[0]) else f'{ip} refused the connection ({refused[0]})')
        with lock: had, silent = pieces[0], 0
        for tenth in range(30):
            time.sleep(0.1)
            with lock:
                silent, had = (silent + 1 if pieces[0] == had else 0), pieces[0]
                if silent >= 5 and can_judge(state): break
        with lock: return json.loads(json.dumps(state))
    finally:
        c.loop_stop(); c.disconnect()

def nozzles_shown(status):
    """How many nozzles the status lists (device.extruder.info, where trays_of reads which AMS feeds which); 0 when it
    lists none: that piece of the report has not come, or this firmware says it elsewhere."""
    try: return len(status['device']['extruder']['info'])
    except (KeyError, TypeError): return 0

def grams_left(t):
    """Grams on a spool, or None when the printer does not know. Newer firmware reports grams (remain_g); older reports
    a percentage of the spool weight; a spool without a tag and without a measured amount reports -1 or 0 of 0."""
    def num(key):
        try: return float(t.get(key))
        except (TypeError, ValueError): return -1.0
    g, pct, weight = num('remain_g'), num('remain'), num('tray_weight')
    if g > 0: return g
    if weight > 0 and pct >= 0: return weight * pct / 100.0
    return None

def spool_id(t):
    """A spool's own id (its RFID tag) from a tray of the printer's status, or None: blank or all zeros is no tag."""
    for key in ('tray_uuid', 'tag_uid'):
        v = str(t.get(key) or '').strip()
        if v and set(v) != {'0'}: return v
    return None

def ams_label(aid):
    """An AMS as Bambu Studio names it: A..D for the AMS units counted from 0, HT-A.. for the AMS HT (ids from 128)."""
    return f'HT-{chr(65 + aid - 128)}' if aid >= 128 else chr(65 + aid)

def pos_label(code, status):
    """The tray a printer's tray number names, labelled as trays_of labels it, or None when it names none the guard can
    tell. The number is AMS id * 256 + tray, as the job's tray mapping and RefillInfo give it: 514 = AMS C, tray 3 =
    "C3" (read on the H2D, firmware 01.04). External spools: 254 and 255, alone or as the AMS id; that numbering has not
    been seen on a print."""
    if not isinstance(code, int): return None
    external = status.get('vir_slot') or ([status['vt_tray']] if isinstance(status.get('vt_tray'), dict) else [])
    ext = {str(t.get('id')): ('Ext' if i == 0 else f'Ext{i + 1}') for i, t in enumerate(external)}
    ams, tray = code >> 8, code & 0xFF
    if code in (254, 255): return ext.get(str(code))
    if ams in (254, 255): return ext.get(str(ams))
    if ams >= 128: return ams_label(ams)
    if 0 <= ams < 26 and tray < 4: return f'{ams_label(ams)}{tray + 1}'
    return None

def trays_of(status):
    """([{'label', 'type', 'fid', 'colour', 'name', 'grams', 'weight', 'nozzle', 'switch', 'spool'}], two_nozzles) for
    every loaded spool. weight is the full spool's filament in grams (tray_weight), None when the printer does not know
    it; spool the spool's tag (spool_id).
    label is the tray as Bambu Studio shows it (A1..D4, HT-A, Ext). nozzle is the one the tray's AMS feeds, where the
    printer has two, read as Bambu Studio reads it (DevFilaSystem.cpp, ParseAmsInfo): bits 8-11 of the AMS 'info' word,
    hexadecimal text, 0 = right (the main extruder), 1 = left. 0xE there is an AMS behind the Filament Track Switch
    (H2D, H2C, X2D), which feeds either nozzle (bits 24-27 are then the switch inlet it is plugged into, not a nozzle):
    its trays have switch True and nozzle None. Where the word does not say, the tray each nozzle has loaded tells,
    except behind the switch. An 'info' that is not such text tells nothing. None = either nozzle.
    An external holder is told by its id where no AMS is behind a switch: 254 the left nozzle's (Bambu Studio's
    "Ext-L"), 255 the right's ("Ext-R"); the H2D lists them in that order, so 'Ext' is its left one and 'Ext2' its
    right (amounts entered by hand are kept under these labels). With a switch an external spool counts for either
    nozzle: Bambu does not support one there, and nothing says where it would feed."""
    extruders = status.get('device', {}).get('extruder', {}).get('info', []) or []
    two = len(extruders) > 1
    side, switched = {}, set()
    for a in status.get('ams', {}).get('ams', []) or []:
        try: aid, routed = int(a['id']), (int(a.get('info', ''), 16) >> 8) & 0xF
        except (ValueError, KeyError, TypeError): continue
        if routed == 0xE: switched.add(aid)
        elif routed in (0, 1): side[aid] = 'right' if routed == 0 else 'left'
    for e in extruders:
        for key in ('snow', 'spre'):
            v = e.get(key)
            if (isinstance(v, int) and (v >> 8) < 0xFE and (v & 0xFF) < 0x10 and (v >> 8) not in side and (v >> 8) not in switched):
                side[v >> 8] = 'right' if e.get('id') == 0 else 'left'
    out = []
    def add(label, t, nozzle, switch=False):
        if not t.get('tray_type'): return
        try: weight = float(t.get('tray_weight')) or None
        except (TypeError, ValueError): weight = None
        out.append({'label': label, 'type': t['tray_type'], 'fid': t.get('tray_info_idx', ''), 'colour': '#' + (t.get('tray_color') or '808080')[:6].upper(),
                    'name': t.get('tray_sub_brands', ''), 'grams': grams_left(t), 'weight': weight, 'nozzle': nozzle if two else None,
                    'switch': switch and two, 'spool': spool_id(t)})
    for a in status.get('ams', {}).get('ams', []) or []:
        aid = int(a.get('id', 0))
        for t in a.get('tray', []) or []:
            label = ams_label(aid) if aid >= 128 else f"{ams_label(aid)}{int(t.get('id', 0)) + 1}"
            add(label, t, side.get(aid), aid in switched)
    external = status.get('vir_slot') or ([status['vt_tray']] if isinstance(status.get('vt_tray'), dict) else [])
    for i, t in enumerate(external): add('Ext' if i == 0 else f'Ext{i + 1}', t, None if switched else {'254': 'left', '255': 'right'}.get(str(t.get('id'))))
    return out, two

def refill_of(status):
    """{'on', 'groups'}: AMS auto refill as the printer reports it, read as Bambu Studio reads it (DeviceManager.cpp,
    DevFilaAutoRefillMgr.cpp).
      on      True or False; None when the status does not say. Bit 10 of 'home_flag'; without it, bit 18 of 'cfg'
              (hexadecimal text). The owner's H2D reports both.
      groups  the printer's backup groups: the spools the AMS goes on with, one after the other, when one runs out. A
              list of tray labels per group, in the order the printer lists them. [] when it reports none (no two
              spools of one filament are loaded); None when it does not report them (older firmware), and which spools
              it pairs is then the guard's guess (same_filament).
    Where bit 25 of 'fun2' (hexadecimal text) is 0, or there is no 'fun2', each extruder's 'filam_bak' holds the groups
    (device.extruder.info; on a printer with one nozzle the top-level 'filam_bak'): a bit mask per group, bit AMS id *
    4 + tray, of an AMS HT 16 + id - 128. Only bits 0-31 count, as in Bambu Studio, so an external spool (ids 254 and
    255) is never in one. Where it is 1, the top-level 'RefillInfo' lists the groups, each spool's 'pos' AMS id * 256 +
    tray (pos_label). A group with a spool the guard cannot name leaves the groups unknown (None): a group short of a
    spool would leave the running print's leftover on a spool that does not get it. Not read so, the numbering Bambu
    Studio gives an AMS Lite of mixed trays (bits 24-27) and the AMS-3H and 3P units (28 on)."""
    on = None
    try:
        if isinstance(status.get('home_flag'), int): on = bool(status['home_flag'] >> 10 & 1)
        elif status.get('cfg'): on = bool(int(str(status['cfg']), 16) >> 18 & 1)
    except ValueError: pass
    try: listed = int(str(status.get('fun2') or '0'), 16) >> 25 & 1
    except ValueError: listed = 0
    if listed:
        info = status.get('RefillInfo')
        if info is None: return {'on': on, 'groups': None}
        found = [[pos_label(s.get('pos'), status) for s in g.get('spool') or [] if isinstance(s, dict)]
                 for g in (info if isinstance(info, list) else []) if isinstance(g, dict)]
    else:
        extruders = status.get('device', {}).get('extruder', {}).get('info', []) or []
        baks = [bak for bak in [e.get('filam_bak') for e in extruders if isinstance(e, dict)] + [status.get('filam_bak')] if isinstance(bak, list)]
        if not baks: return {'on': on, 'groups': None}
        bits = {}
        for a in status.get('ams', {}).get('ams', []) or []:
            for t in a.get('tray', []) or []:
                try: aid, slot = int(a['id']), int(t.get('id', 0))
                except (ValueError, KeyError, TypeError): continue
                bits[16 + aid - 128 if aid >= 128 else aid * 4 + slot] = ams_label(aid) if aid >= 128 else f'{ams_label(aid)}{slot + 1}'
        found = [[bits.get(b) for b in range(32) if m >> b & 1] for bak in baks for m in bak if isinstance(m, int)]
    if any(label is None for g in found for label in g): return {'on': on, 'groups': None}   # a spool it cannot name: the guess, not a group short of it
    groups = []
    for g in found:
        g = list(dict.fromkeys(g))                                # in order, each tray once
        if g and g not in groups: groups.append(g)                # a group two extruders both list is one group
    return {'on': on, 'groups': groups}


# ---------------------------------------------------------------- need against left

def colour_distance(a, b):
    """0 (same) .. 765: the "redmean" distance, which follows the eye closer than plain RGB distance."""
    try: r1, g1, b1 = (int(a[i:i + 2], 16) for i in (1, 3, 5)); r2, g2, b2 = (int(b[i:i + 2], 16) for i in (1, 3, 5))
    except ValueError: return 765.0
    rm = (r1 + r2) / 2.0
    return (((512 + rm) * (r1 - r2) ** 2) / 256 + 4 * (g1 - g2) ** 2 + ((767 - rm) * (b1 - b2) ** 2) / 256) ** 0.5

def spools_together(spools, refill, amount=lambda t: t['grams']):
    """The spools of these that hold the most (amount: grams of one) and that the AMS goes on between by itself: a backup
    group of the printer's, where it reports them; else the spools of one filament (same_filament), both in an AMS, the
    guess. With auto refill off a printer may list no group: which it would pair is then the guess too."""
    on, groups = (refill or {}).get('on'), (refill or {}).get('groups')
    if on is False and not groups: groups = None
    if groups is not None: chains = [[t for t in spools if t['label'] in g] for g in groups] + [[t] for t in spools]
    else:
        in_ams = lambda t: not t['label'].startswith('Ext')
        chains = [[t] + [o for o in spools if in_ams(t) and in_ams(o) and same_filament(t, o)] for t in spools]
    return max(chains, key=lambda c: sum(amount(t) for t in c))

def assess(fil, trays, cfg, times=1, refill=None):
    """One filament of the print against the loaded spools.
    OK       one spool holds the need plus the reserve (see DEFAULTS)
    TIGHT    one spool holds the need, without the reserve; or, where none does, spools that AMS auto refill goes on
             between hold the need together, without the reserve ("tight across two spools")
    SPLIT    no single spool holds it; spools that AMS auto refill goes on between hold it and the reserve together
    SHORT    the matching spools together hold less than the need (also where their amounts are not known, and what they hold
             at most is: 'most', guard_ledger.lapse), or hold it only with a spool the AMS does not go
             on to by itself (another product or shade, the external spool, a spool outside the printer's backup
             group): those are named, with their amounts; or only across spools while AMS auto refill is off
    MISSING  no spool of this material is loaded where the print's nozzle can reach it
    COLOUR   the material is loaded, this colour of it is not: the nearest spool is named, and counts for nothing
    UNKNOWN  the matching spool reports no remaining amount, or Bambu Studio gives the filament no weight (parse_plate)
    Matching: same material type, on the nozzle that prints it, of the project's colour. Of the project's own product
    while a spool of it is loaded; otherwise of any product, since that spool can be picked at "Send print job", and
    the note then names it, whatever the answer.
    refill: refill_of's {'on', 'groups'}. The spools that hold the need together are a backup group of the printer's
    where it reports them; where it does not, the spools of one filament both in an AMS (same_filament), and the note
    says that is a guess. With auto refill off and no group listed, the guess names the spools it would go on between
    once turned on. Without refill (None) both are unknown.
    'use' ({'trays', 'why'}, with OK, TIGHT and SPLIT only): the trays to pick at "Send print job", in order. The
    spool with the least on it that holds the need and the reserve, so that near-empty spools get used up; the
    fullest, where it holds the need only; for two spools, the lower first: the AMS empties it, then goes on to the
    fuller one."""
    need = fil['grams'] * times if fil['grams'] is not None else None
    row = {'slot': fil['slot'], 'type': fil['type'], 'name': fil['name'], 'colour': fil['colour'], 'nozzle': fil['nozzle'], 'need': need,
           'trays': [], 'best': None, 'reach': None, 'total': None, 'note': ''}
    same = [t for t in trays if t['type'].upper() == fil['type'].upper()]
    reach = [t for t in same if not fil['nozzle'] or t['nozzle'] in (None, fil['nozzle'])]
    if not reach:
        row['status'] = 'MISSING'
        row['note'] = (f"{fil['type']} is loaded only for the other nozzle ({', '.join(t['label'] for t in same)})" if same else f"no {fil['type']} is loaded")
        return row
    near = [t for t in reach if colour_distance(t['colour'], fil['colour']) <= cfg['colour_tolerance']]
    if not near:                                             # the nearest spool does not stand in: blue once read "enough" on a terracotta spool
        t = min(reach, key=lambda t: colour_distance(t['colour'], fil['colour']))
        row['status'] = 'COLOUR'
        row['note'] = (f"no {fil['type']} of this colour is loaded; the nearest is {t['label']} {t['name'] or t['type']} ({t['colour']})"
                       + (f", {t['grams']:.0f} g" if t['grams'] is not None else ''))
        return row
    group = [t for t in near if fil['fid'] and t['fid'] == fil['fid']] or near
    group.sort(key=lambda t: -(t['grams'] or 0))
    row['trays'] = [{'label': t['label'], 'grams': t['grams'], 'colour': t['colour'], 'name': t['name'], 'type': t['type'], 'entered': t.get('entered'),
                     'stale': t.get('stale'), 'reads': t.get('reads'), 'reserved': t.get('reserved'), 'credited': t.get('credited'), 'evidence': t.get('evidence'),
                     'pre': t.get('pre'), 'owes': t.get('owes'), 'refills': t.get('refills'), 'beyond': t.get('beyond'), 'reading': t.get('reading'),
                     'spool': t.get('spool'), 'fid': t.get('fid'), 'weight': t.get('weight'), 'source': t.get('source')} | ({'most': t['most']} if t['grams'] is None and t.get('most') is not None else {}) for t in group]
    known = [t['grams'] for t in group if t['grams'] is not None]
    unknown, limit = [t['label'] for t in group if t['grams'] is None], {t['label']: t['most'] for t in group if t['grams'] is None and t.get('most') is not None}
    other = [t for t in group if fil['fid'] and t['fid'] and t['fid'] != fil['fid']]     # no spool of the project's product is loaded: these count in its place (a spool that names no product is not called another)
    stands_in = (' and '.join(f"{t['label']} is {t['name'] or t['type']}" for t in other) + f", another product than the project's {fil['name'] or fil['type']}") if other else ''
    if need is None:                                         # nothing to hold against the spools: not "enough", whatever they hold. The row keeps
        if known: row['best'], row['total'] = max(known), sum(known)   # its spools: the filaments that share one are not "enough" either (share_spools)
        row['status'] = 'UNKNOWN'
        row['note'] = ('Bambu Studio gives no weight for this filament' + (" (its profile's density is 0)" if fil.get('density') == 0 else '')
                       + (f'; {stands_in}' if stands_in else ''))
        return row
    row['sliced'] = need                                     # what the slicer says; the need below never falls under it
    # What was learned of the trays (guard_learn): the largest rate and loss before layer 1 of the matching spools, as
    # which of them the print draws on first cannot be read; so learning another tray first never lowers the need.
    # The loss comes at every start: once for each copy, and of "all plates together" (plates_together) for each plate
    # the filament is printed on. Added once for all of them, three plates together needed less than one by one.
    rho, pre = max(group, key=lambda t: t.get('rho') or 0), max(group, key=lambda t: t.get('pre') or 0)
    need = row['need'] = need * max(1.0, rho.get('rho') or 1.0) + (pre.get('pre') or 0) * times * len(fil.get('plates') or [1])
    if not known:
        whys = {}                                            # why each entered amount is out of date (guard_ledger.lapse): {reason: [trays]}
        for t in group:
            if t.get('stale'): whys.setdefault(t.get('why') or '', []).append(t['label'])
        row['status'] = 'UNKNOWN'
        row['note'] = ('; '.join(f"the amount entered for {', '.join(labels)} is out of date" + (f': {why}' if why else '') for why, labels in whys.items()) if whys
                       else f"{', '.join(unknown)} reports no remaining amount") + (f'; {stands_in}' if stands_in else '')
        if len(limit) == len(group):                         # nobody knows what they hold, but that it is no more than this: a shortage is certain where that is too little
            held, single = spools_together(group, refill, lambda t: t['most']), max(limit.values())
            reach = single if (refill or {}).get('on') is False else sum(t['most'] for t in held)
            if reach < need:
                row.update(status='SHORT', best=single, total=sum(limit.values()), reach=reach, most=True)
                row['note'] = f"short by at least {need - reach:.0f} g: " + ', '.join(f'{l} holds at most {g:.0f} g' for l, g in limit.items()) + (
                    '; AMS auto refill does not go on between them all' if row['total'] >= need else '') + f"; {row['note']}"
        return row
    row['best'], row['total'] = max(known), sum(known)
    # The reserve is a share of the largest full weight among the spools the filament could be printed from, not of the
    # fullest spool's: which spool is the fullest changes with what was learned of the trays, and the reserve must never
    # be smaller for that. (A 1 kg spool counted lower by another tray's run-dry once left a 250 g spool the fullest,
    # with 7.5 g for a reserve where 1.3.0 asked 30 g.) The spools are the same whatever was learned, so their largest is.
    # A spool whose full weight the printer does not report counts as a 1 kg spool, and so does one whose amount was
    # entered by hand: that figure rests on a kitchen scale and a typed empty-spool weight, and its "full weight" is
    # only the amount first entered. Either had nothing of the spool for a reserve, or 3 % of what was typed.
    full = max(max(1000.0, t.get('weight') or 0.0) if t.get('entered') or not t.get('weight') else t['weight'] for t in group)   # at least 1 kg, never less than was entered: 3 kg entered kept 90 g before, and keeps it
    reserve = max(need * cfg['margin_pct'] / 100.0, full * cfg['spool_reserve_pct'] / 100.0)
    # Measured from the guard's own past forecasts (guard_learn). In use ('margin': the setting on, and earned) it
    # replaces the fixed reserve and may be smaller, within its own minimum of 5 g and 2 % of the need. Otherwise
    # ('floor') it can only raise the fixed one: where past prints fell further short than the fixed reserve covers, the
    # answer must not be the looser of the two. The minimum is not part of that: it lifted a fixed reserve of 2 g to
    # 5 g, as "past prints", when every past print had fallen long.
    fixed, floors = reserve, [t['floor'] for t in group if t.get('floor') is not None]
    if group[0].get('margin') is not None or floors:
        import guard_learn
        floor_g, floor_share = guard_learn.RESERVE_FLOOR
        forecast = lambda q: q * (row['sliced'] + guard_learn.MARGIN_K)
        reserve = max(floor_g, floor_share * need, forecast(group[0]['margin'])) if group[0].get('margin') is not None else max(fixed, forecast(max(floors)))
    row['reserve'], row['measured'], row['raised'] = reserve, group[0].get('margin') is not None, group[0].get('margin') is None and reserve > fixed
    # Two spools hold it together only where the AMS goes on from one to the other by itself: a backup group of the
    # printer's, where it reports them; else the spools of one filament (same_filament), both in an AMS, the guess. The
    # sum of any others once read "AMS auto refill must be on" across an AMS tray and the external spool, and across
    # two products 31 apart in colour. The reserve is asked of their total as of one spool: 1 g over the need was
    # "needs two spools".
    on, groups = (refill or {}).get('on'), (refill or {}).get('groups')
    if on is False and not groups: groups = None             # as spools_together has it
    measured = [t for t in group if t['grams'] is not None]
    chain = spools_together(measured, refill)
    reach, apart = sum(t['grams'] for t in chain), [t for t in group if t['grams'] and t not in chain]
    out = f"past prints put the figure up to {reserve:.0f} g out" if row['measured'] or row['raised'] else f"the AMS's figure can be {reserve:.0f} g out"
    across = ' + '.join(t['label'] for t in chain)
    refilled = ('AMS auto refill is on' if on else 'AMS auto refill must be on') + (
        '' if groups is not None else "; which spools the AMS pairs is the guard's guess: this printer does not report it")
    beside = (f"AMS auto refill does not go on from {across} to " + ', '.join(f"{t['label']} ({t['grams']:.0f} g)" for t in apart)) if apart else ''   # named, not counted
    # beside the fullest spool and all of them: what the print gets without a spool changed by hand. With auto refill off
    # the printer feeds one spool and stops when it runs out: the fullest, not the sum of the spools it would pair (#35).
    row['reach'] = row['best'] if on is False else reach
    if row['best'] >= need + reserve: row['status'] = 'OK'
    elif row['best'] >= need: row['status'] = 'TIGHT'; row['note'] = f"{row['best'] - need:.0f} g to spare, and {out}"
    elif len(chain) > 1 and reach >= need and on is False:
        row['status'] = 'SHORT'
        row['note'] = f"only across {across}, and AMS auto refill is off: turn it on, or load a fuller spool"
    elif len(chain) > 1 and reach >= need + reserve:
        row['status'] = 'SPLIT'
        row['note'] = f"only across {'these spools' if len(chain) == len(group) else across}: {refilled}" + (f'; {beside}' if beside else '')
    elif len(chain) > 1 and reach >= need:
        row['status'] = 'TIGHT'
        row['note'] = (f"tight across {'two' if len(chain) == 2 else len(chain)} spools, {across}: {reach - need:.0f} g to spare, and {out}; {refilled}"
                       + (f'; {beside}' if beside else ''))
    elif row['total'] >= need: row['status'] = 'SHORT'; row['note'] = f"short by {need - reach:.0f} g; {beside}"
    else: row['status'] = 'SHORT'; row['note'] = f"short by {need - row['total']:.0f} g"
    if row['status'] == 'OK':
        fit = sorted((t for t in measured if t['grams'] >= need + reserve), key=lambda t: (t['grams'], t['label']))
        row['use'] = {'trays': [fit[0]['label']], 'why': 'the only spool that holds it with the reserve' if len(fit) == 1 else
                      f"of the {len(fit)} spools that hold it with the reserve, the one with the least on it: the fuller ones keep for larger prints"}
    elif row['status'] == 'TIGHT' and row['best'] >= need:
        row['use'] = {'trays': [max(measured, key=lambda t: t['grams'])['label']], 'why': 'the fullest spool: it holds the need, not the reserve'}
    elif row['status'] in ('SPLIT', 'TIGHT'):
        lower = sorted(chain, key=lambda t: (t['grams'], t['label']))
        row['use'] = {'trays': [t['label'] for t in lower], 'why': f"start on {lower[0]['label']}, the {'lower' if len(lower) == 2 else 'lowest'} spool: "
                                                                     f"the AMS empties it, then goes on to {' and '.join(t['label'] for t in lower[1:])}"}
    if row['status'] in ('SHORT', 'SPLIT', 'TIGHT'):
        if set(unknown) - set(limit): row['note'] += f"; {', '.join(l for l in unknown if l not in limit)} holds an unknown amount more"
        for l, g in limit.items(): row['note'] += f'; {l} holds at most {g:.0f} g more'
    said = [x for x in (tray_note(t) for t in group) if x]
    if rho.get('rho'): said.append(f"{rho['label']}: {rho['rho_note']}, which the need is counted by")
    if pre.get('pre'): said.append(f"{pre['label']} {pre['pre_note']}, which is added to the need")
    if said: row['note'] += ('; ' if row['note'] else '') + '; '.join(said)
    entered = [t for t in group if t.get('entered')]         # a spool the printer cannot measure: the amount is the user's, less the prints since
    if entered:
        row['note'] += ('; ' if row['note'] else '') + ', '.join(f"{t['label']} as {'read from its tag' if t.get('source') == 'tag' else 'entered'} on {time.strftime('%d %b', time.localtime(t['entered']))}" for t in entered) + ', less the prints since'
    alike = [t for t in near if t not in group]              # the same colour to the eye, another product: the user's call, so named, not counted
    if alike and row['status'] in ('SHORT', 'SPLIT', 'TIGHT'):
        row['note'] += '; similar colour: ' + ', '.join(f"{t['label']} {t['name'] or t['type']}" + (f" {t['grams']:.0f} g" if t['grams'] is not None else '') for t in alike)
    if stands_in: row['note'] += ('; ' if row['note'] else '') + stands_in
    return row

def tray_note(t):
    """What became of a tray's amount before it was judged, in words: counted lower for what was learned of the tray, the
    running print's share taken off, what that print needs beyond the tray and where it comes from. Under 1 g it goes
    unsaid."""
    learned = t.get('credited') is not None and round(t['credited']) < round(t['reads'])
    owes, own, given = t.get('owes') or 0.0, t.get('reserved') or 0.0, sum(g for _, g in t.get('refills') or [])
    needs = 'takes' if t.get('whole') else 'still needs'     # the amount on its tag is from before the print: all of it comes off (evaluate)
    if not (learned or round(owes) or round(given)): return ''
    text = f"{t['label']} " + (f"holds {t['reads']:.0f} g as {'read from its tag' if t.get('source') == 'tag' else 'entered'}" if t.get('entered') else f"reads {t['reads']:.0f} g")
    if learned: text += f", counted as {t['credited']:.0f} g: {t['evidence']}"
    if round(owes - own):                                    # the running print needs more than the tray holds: the AMS goes on from another spool
        took, how = [(label, g) for label, g in t.get('taken') or [] if round(g)], t.get('backup')   # how the spools it goes on with were told (credit)
        if not round(t.get('beyond') or 0): rest = ''
        elif how == 'off': rest = (f"; {t['beyond']:.0f} g more than that" if took else '') + ', and AMS auto refill is off'
        elif took: rest = f"; {t['beyond']:.0f} g more than {'its backup spools' if how == 'printer' else 'the other spools of this filament'} hold"
        else: rest = ', and the printer pairs no other spool with it' if how == 'printer' else ', and no other spool of this filament is loaded'
        text += (f"; the running print {needs} {owes:.0f} g: {owes - own:.0f} g more than it holds"
                 + (', taken off ' + ' and '.join(f'{label}' if len(took) == 1 else f'{label} ({g:.0f} g)' for label, g in took) if took else '') + rest)
    elif round(own): text += (f"; the running print {needs} {own:.0f} g of it" if learned else f", of which the running print {needs} {own:.0f} g")
    if round(given):
        text += f"{'; and' if learned or round(owes) else ', of which'} the running print takes {given:.0f} g once " + ' and '.join(label for label, _ in t['refills']) + ' runs out'
    return text

def same_filament(a, b, groups=None):
    """Two loaded spools the AMS goes on with, one after the other, when one runs out (auto refill). groups: the groups
    it goes on by (backup_groups): where the printer reports them, only two spools of one group; with auto refill off,
    none. None: the guard's guess, the same material and colour, the same product where both name one, for the same
    nozzle (or one that may feed either). Used for what the running print needs beyond its own tray, and by assess for
    the spools that hold the checked print's need together ("needs two spools": with the guess, both must be in an AMS
    as well). Which spools match the checked print at all is assess's own, looser rule."""
    if a['label'] == b['label']: return False
    if groups is not None: return any(a['label'] in g and b['label'] in g for g in groups)
    return (a['type'].upper() == b['type'].upper() and a['colour'] == b['colour']
            and (not a['fid'] or not b['fid'] or a['fid'] == b['fid']) and (a.get('nozzle') is None or b.get('nozzle') is None or a['nozzle'] == b['nozzle']))

def backup_groups(refill):
    """The groups the AMS goes on by when a spool runs out, for same_filament, from refill_of: none while auto refill is
    off; the printer's own where it reports them; None where it does not, and same_filament guesses."""
    refill = refill or {}
    return [] if refill.get('on') is False else refill.get('groups')

def backup_order(label, others, groups, amount):
    """others, the labels of the spools the AMS may go on with once tray `label` runs out, in the order it takes them:
    where the printer reports its groups (groups: backup_groups), the order its group lists them in; where it does not,
    the fullest first (amount: {label: grams})."""
    group = next((g for g in groups or [] if label in g), None)
    return sorted(others, key=(lambda o: group.index(o) if o in group else len(group)) if group else (lambda o: -amount.get(o, 0.0)))

def credit(trays, owed, learned=None, running=None, order=None, taken=True, gone=(), refill=None):
    """What each tray is counted with, for the moment the checked print could start: its reading, corrected by what was
    learned of it (learned: guard_learn.corrections; only ever lower, and never an amount entered by hand), less what the
    print running now still needs of it (owed).
      - Off a tray the printer measures, what the running print still needs comes in the reading's grams: the sliced
        grams by the tray's learned rate (rho), where its reading falls by more than a gram for each gram sliced, as
        assess counts the checked print's own need. In sliced grams, a tray reading 700 g with 500 g still to print
        and a rate of 1.10 is counted with 200 g where its reading will come to 150 g.
      - An amount entered by hand has the running print taken off it like a reading until guard_ledger has done so
        itself: the entry's 'accounted' job is the running one, `running`, nothing was 'missed', and `taken`
        (guard_ledger.taken_off) says it is that run: never while the printer prepares the job, nor when the job the
        key was counted for has ended and this is another run of it (a LAN-only printer gives every job the id 0).
        From then on only what the ledger could take off no entered spool is owed here: what the print needs beyond
        that entry ('over') goes on to the spools the printer measures, and what an entry gave for a measured tray
        ('gave') is not taken off again.
      - What the running print needs beyond a tray's amount comes, with AMS auto refill, from the spools the AMS goes on
        with (same_filament): where the printer reports its backup groups (refill: refill_of), the others of the
        tray's group, in the printer's order; where it does not, the loaded spools of the same filament, the fullest
        first; with auto refill off, none. It is taken off them ('taken' on the tray, 'refills' on theirs); what none
        of them holds is 'beyond' (assess and the card say so), and 'backup' then says how the spools it could go on
        with were told: 'off' (auto refill is off), 'printer' (the printer's groups), absent (the guess).
      - What the print needs of a tray whose amount is not known (no tag and no entry, or an entry out of date), or of
        one that is no longer loaded (gone: such trays as the slice names their filament, with what they are owed), is
        all taken as beyond it: left out, it vanishes, and the spool the AMS has gone on with reads "enough". For a
        tray that is gone, what no loaded spool holds is its 'beyond'; of a tray of unknown amount nobody knows that.
        A tray that is gone is in no backup group the printer reports now: the print has gone on from a loaded spool
        of its filament, the guess.
    Keeps the amount before any of this ('reads') whenever something was corrected or taken off. The spools a print
    goes on with are taken in the order they would be without learning (`order`), so that no tray is ever counted
    higher for what was learned of another."""
    groups = backup_groups(refill)
    if learned: order = {t['label']: t.get('left', t['grams']) for t in credit([dict(t) for t in trays], owed, None, running, taken=taken, refill=refill)}
    counted, blind = set(), {}                                   # the entered trays guard_ledger has taken the running print off; what is owed to trays of unknown amount
    for t in trays:
        if t['grams'] is None or t.get('stale'): blind[t['label']] = owed.get(t['label'], 0.0); continue
        raw, share, fix, over = t['grams'], owed.get(t['label'], 0.0), {}, 0.0
        if not t.get('entered'): fix = (learned or {}).get(t['label'], {}); share *= max(1.0, fix.get('rho') or 1.0)
        elif not running: share = 0.0
        elif taken and t.get('accounted') == running and t.get('missed') != running: counted.add(t['label']); share, over = 0.0, min(share, t.get('over') or 0.0)
        base = fix.get('credited', raw)
        t['reading'] = raw
        if 'credited' in fix: t['credited'], t['evidence'] = base, fix['evidence']
        for key in ('pre', 'rho', 'margin', 'floor'):
            if fix.get(key) is not None: t[key], t[key + '_note'] = fix[key], fix[key + '_note']
        if share or over or base < raw: t['reads'] = raw
        if share: t['owes'], t['reserved'] = share, min(base, share)
        if over: t['owes'] = over
        t['grams'] = t['left'] = base - t.get('reserved', 0.0)
    order = order or {t['label']: t['left'] for t in trays if 'left' in t}
    by = {o['label']: o for o in trays}
    for t, pairs in [(t, groups) for t in trays] + [(t, None) for t in gone]:
        excess = blind.get(t['label'], 0.0) + (t.get('owes') or 0.0) - (t.get('reserved') or 0.0)
        if excess <= 1e-6: continue
        for o in trays:
            g = min(excess, (o.get('gave') or {}).get(t['label'], 0.0)) if o['label'] in counted else 0.0
            if g > 0: excess -= g; t.setdefault('taken', []).append((o['label'], g))
        for label in backup_order(t['label'], [o['label'] for o in trays if 'left' in o and same_filament(t, o, pairs)], pairs, order):
            o = by[label]; g = min(o['grams'], excess)
            if g <= 0: continue
            o.setdefault('reads', o['grams'])                         # not yet set: nothing was taken off it, so this is its amount
            o['grams'] -= g; excess -= g
            o.setdefault('refills', []).append((t['label'], g)); t.setdefault('taken', []).append((o['label'], g))
            if excess <= 1e-6: break
        if excess > 1e-6 and t['label'] not in blind:
            t['beyond'] = excess
            if pairs is not None: t['backup'] = 'off' if (refill or {}).get('on') is False else 'printer'
    return trays

def pick_printer(model, printers):
    """The printer a plate is checked against: of the known printers of the model it was sliced for, the one selected
    in Bambu Studio (known_printers lists it first); with a printer of another model selected there, the first of
    this model in Bambu Studio's configuration. The others of the model are not asked: the answer names the one that was."""
    return next((p for p in printers if p['model'] == model), None)

def severity(row):
    """How bad an assess row's answer is, for telling whether one answer is worse than another: SEVERITY by status,
    except that "tight across two spools" (TIGHT where no one spool holds the need) ranks above "needs two spools": it
    needs two spools and lacks the reserve as well. No new status: both stay TIGHT and SPLIT to the card and exit code."""
    across = row['status'] == 'TIGHT' and row.get('best') is not None and row.get('need') is not None and row['best'] < row['need']
    return SEVERITY['SPLIT'] + 0.5 if across else SEVERITY[row['status']]

def share_spools(rows, filaments, trays, cfg, times, refill=None):
    """Filaments that can draw on a spool in common are judged on what they need together: each alone can fit a spool
    that does not hold both. Two slots of one colour share all their spools; one spool is enough to share (a spool that
    stands in for another product, two shades within the tolerance of one spool, a spool that counts for both nozzles:
    behind the track switch, or an external one where trays_of cannot give it a nozzle; not an external holder as such).
    Which of them the print takes from the shared spool cannot be read, so each filament is judged against its own
    spools with the need of every filament it shares one with added, and the trays to pick ('use') are those for that
    need, where that answer is the worse one (severity). One that Bambu Studio gives no weight (parse_plate) adds nobody
    knows what: a filament that shares a spool with it is not "enough" either, and says which that is."""
    labels = [{t['label'] for t in row['trays']} for row in rows]
    for i, (row, fil) in enumerate(zip(rows, filaments)):
        if fil['grams'] is None: continue                    # its own row says so
        mates = [n for n in range(len(rows)) if n == i or labels[n] & labels[i]]
        with_it, unweighed = [n for n in mates if filaments[n]['grams'] is not None], [n for n in mates if filaments[n]['grams'] is None]
        shared = lambda them: ' + '.join(t['label'] for t in row['trays'] if any(t['label'] in labels[n] for n in them if n != i))
        if len(with_it) > 1:
            total = sum(filaments[n]['grams'] for n in with_it)
            starts = sorted({p for n in with_it for p in filaments[n].get('plates') or ()})    # of all plates together: the plates any of them is printed on
            joint = assess(dict(fil, grams=total, plates=starts), trays, cfg, times, refill)
            if severity(joint) > severity(row): row['status'] = joint['status']
            row['note'] = (f"filaments {', '.join(str(rows[n]['slot']) for n in with_it)} share {shared(with_it)} and need {total * times:.0f} g together"
                           + (f": {joint['note']}" if joint['note'] else ''))
            if 'use' in joint and row['status'] == joint['status']: row['use'] = joint['use']
            else: row.pop('use', None)
            row['together'] = joint['need']                  # the need its result and its note are of, and the reserve: what an ignore and
            if 'reserve' in joint: row['reserve'] = joint['reserve']   # the offer of a weigh-in go by (shortfalls, guard_learn.weigh_offer)
        if unweighed:
            if row['status'] == 'OK': row['status'] = 'UNKNOWN'; row.pop('use', None)
            one = len(unweighed) == 1
            row['note'] += ('; ' if row['note'] else '') + (f"filament{'' if one else 's'} {', '.join(str(rows[n]['slot']) for n in unweighed)} can also print from "
                                                            f"{shared(unweighed)}, and Bambu Studio gives {'it' if one else 'them'} no weight")

def uncounted(rows, drawn):
    """A print the guard could not count is on the printer, and of the trays it may draw on (drawn) nobody knows what
    will be left: no filament that rests on one of them is "enough". Such a row is UNKNOWN, and one that warns already
    keeps its warning; both say why. (Else it is the incident of 2026-11-19 over again: with a 450 g job sent from
    elsewhere on a spool reading 500 g, a 300 g plate reads "enough" on that spool, exit code 0.) Nor are its trays
    recommended ('use')."""
    for row in rows:
        on = [t['label'] for t in row['trays'] if t['label'] in drawn]
        if not on or row['status'] not in ('OK', 'TIGHT', 'SPLIT', 'SHORT'): continue
        if row['status'] == 'OK': row['status'] = 'UNKNOWN'
        row['note'] += ('; ' if row['note'] else '') + f"a print the guard could not count is drawing on {', '.join(on)}"
        row.pop('use', None)

def mark_looked(serial):
    """Notes in the state file that a check looked at the printer (learning follows it, guard_ledger.followed); not again
    within a minute, which would change nothing. A state file that cannot be written now only delays the following."""
    try:
        if time.time() - load_state().get('looked', {}).get(serial, 0) > 60: update_state(lambda st: st.setdefault('looked', {}).__setitem__(serial, time.time()))
    except OSError: pass

def evaluate(plate, cfg, title='', times=1, seen=None, profile=None):
    """{'title', 'model', 'time', 'times', 'plate', 'printer', 'rows', 'worst', 'error'}: the whole answer for one sliced plate.
    seen: a dict that carries the printers' status from one call to the next, for several plates checked in one go.
    Once the printer has answered, also 'plan' ([{'slot', 'tray'}]: the tray to pick for each filament that has one,
    from its row's 'use') and 'spools' (the trays as trays_of and credit leave them); 'printer' then holds 'refill'
    and 'groups' (refill_of).
    profile: the plate's per-layer profile where the caller has it (layer_profile); else the remembered slice's. The
    answer's 'insights' is guard_insights.of's (see there for its shape)."""
    # The worst result is "unknown" until every row is judged: an answer that ends in an error carried "OK" into
    # `check --json`, "enough" from a check that never happened to a script that reads that field alone.
    res = {'title': title, 'model': plate['printer_model'], 'time': plate['time'], 'times': times, 'plate': plate, 'printer': None, 'rows': [], 'worst': 'UNKNOWN', 'error': None}
    if all(f['grams'] is None for f in plate['filaments']):  # no row to judge: the worst of none once read "Enough filament", exit code 0
        res['error'] = 'this plate uses no filament the guard can weigh'
        return res
    try:
        conf = bs_conf(); printers = known_printers(conf)
        printer = pick_printer(plate['printer_model'], printers)
        if not printer:
            sliced, odd = f"a {plate['printer_model']}" if plate['printer_model'] else 'another printer', [p['serial'][-4:] for p in printers if p['model'] == UNKNOWN_MODEL]
            if odd:                          # it may be the very printer this plate is for: said on a card, where silence looked like "enough"
                raise PrinterError(f"the guard cannot tell which model your printer …{' or …'.join(odd)} is (Bambu Studio's list of printers does not name its serial number), "
                                   f"so this plate, sliced for {sliced}, was not checked")
            res['quiet'] = True              # sliced for a printer that is not on this LAN (or not a Bambu printer): nothing to ask, so no card
            if len(printers) == 1:           # but one line where the only printer known is of another model: the wrong preset, most likely
                res['line'] = f"Not checked: sliced for {sliced}, your printer is a {printers[0]['model']}"
            if not printers:                 # and where none is known at all, as after a first install: silence at every slice looked like a guard at work
                res['line'] = 'Not checked: Bambu Studio holds no LAN access code for a printer. Open the printer once on its Device tab'
            if 'line' in res: raise PrinterError(res['line'][:1].lower() + res['line'][1:])
            raise PrinterError(f"Bambu Studio holds no LAN access code for a {plate['printer_model'] or 'printer of this kind'}")
        status = (seen or {}).get(printer['serial'])
        if status is None:
            ip = printer_ip(printer['serial'], cfg)
            if not ip: raise PrinterError(f"the {printer['name']} is {NOT_ANNOUNCED}")
            code = conf['access_code'][printer['serial']]
            try: status = read_status(ip, printer['serial'], code)
            except PrinterError:
                new_ip = printer_ip(printer['serial'], cfg, refresh=True)       # the printer may have a new address
                if not new_ip or new_ip == ip: raise
                status = read_status(new_ip, printer['serial'], code)
        if cfg.get('learn'): mark_looked(printer['serial'])
        # A plate that names a nozzle is for a printer with two, and which of them a spool feeds is read from the list of
        # nozzles in the status. Without that list (its piece of the report not there yet, or a firmware that says it
        # elsewhere) every spool counted for either nozzle: "enough" on a spool the filament's nozzle cannot reach.
        lacks = 'spools' if not can_judge(status) else 'nozzles' if any(f.get('nozzle') for f in plate['filaments']) and nozzles_shown(status) < 2 else None
        # Only a status that was judged is kept for the next plate: kept in pieces, the second try at "Send print job"
        # got the same pieces again without the printer being asked.
        if lacks and seen: seen.pop(printer['serial'], None)
        elif seen is not None and not lacks: seen[printer['serial']] = status
        if lacks: raise PrinterError(f"the {printer['name']} did not report its {lacks}")
    except Exception as e:                   # whatever goes wrong before the printer has answered is an answer too: a card with the reason, not a line in the log
        res['error'] = str(e) if isinstance(e, PrinterError) else f'{e.__class__.__name__}: {e}'
        return res
    try:
        import guard_ledger, guard_preflight
        trays, _ = trays_of(status)
        status = dict(status); guard_ledger.note_job(printer['serial'], status)
        book = guard_ledger.before_check(printer['serial'], status)
        guard_ledger.apply(trays, printer['serial'], has_spools(status), book)   # spools the printer cannot measure get the amount entered for them
        # The answer is for the moment this print could start: what the print running now still needs is not there for
        # it (see credit: an entered amount the ledger has not yet taken it off included).
        state = load_state()
        since = guard_ledger.typed_since(book, guard_ledger.job_key(status))   # an amount entered during the print, which the ledger has not come to yet
        owed, counted = guard_ledger.owed(status, state.get('slices', []), since)
        # An amount read from a tag during the print, that the ledger has not come to yet, is what the spool held before it:
        # with only what is left to print taken off, a tag read at layer 90 of 100 said "enough" on a spool that was not.
        if counted:
            written = {t['label']: t.get('written') for t in trays if t.get('accounted') != guard_ledger.job_key(status)}
            whole = guard_ledger.since_written(status, state.get('slices', []), written)
            on = guard_ledger.gone_on(status, state.get('slices', []), written, guard_ledger.owed(status, state.get('slices', []))[0], {t['label']: t.get('excess') or 0.0 for t in trays if t['label'] not in written})
            for t in trays:
                if t['label'] in on and not t.get('stale'): t.update(stale=t['entered'], why=on[t['label']], most=max(0.0, t['grams'] - whole.get(t['label'], 0.0)), grams=None)
            owed = dict(owed, **whole)
            for t in trays:
                if t['label'] in whole: t['whole'] = True
        # What is owed to a tray that is no longer loaded: the print has gone on from another spool, of the filament the
        # slice names for that tray. Where it names none, or no loaded spool is of it, the print is not counted.
        absent = [l for l in owed if owed[l] and not any(t['label'] == l for t in trays)]
        fils = guard_ledger.filaments_of(status, state.get('slices', [])) if absent else {}
        gone = [dict(fils[l], owes=owed[l]) for l in absent if l in fils and any(t['grams'] is not None and same_filament(fils[l], t) for t in trays)]
        if len(gone) < len(absent): owed, counted, gone = {}, False, []
        running = guard_ledger.job_key(status) if status.get('gcode_state') in BUSY else None
        learned = reserve = unlearned = None
        if cfg.get('learn'):
            import guard_learn
            try: history = guard_learn.load(); learned = guard_learn.corrections(printer['serial'], trays, history, cfg)
            except Exception as e:           # what was learned may make a check stricter, never cost it: the check goes on as with learning off, and says so
                unlearned = f'what was learned from previous prints could not be used ({e.__class__.__name__}): this check is as without it'
                log(f'learning: {e.__class__.__name__}: {e}: this check is as with learning off')
        refill = refill_of(status)
        credit(trays, owed, learned, running, taken=guard_ledger.taken_off(status, state, printer['serial']), gone=gone, refill=refill)
        rows = [assess(f, trays, cfg, times, refill) for f in plate['filaments']]
        share_spools(rows, plate['filaments'], trays, cfg, times, refill)
        preflight = guard_preflight.check(status, plate, trays, cfg)   # before the print: damp filament, nozzle, temperature, abrasives, errors
        if counted is False: uncounted(rows, guard_ledger.drawn_on(status))
        if cfg.get('learn') and not unlearned:
            # The rows are judged by now. The card's words on the reserve and the offer of a weigh-in are beside the
            # answer, and what fails in them must not cost it: a 'weigh_asked' note in state.json that the guard did
            # not write once ended every check of the printer as "could not be worked out", with the settings as they come.
            try:
                reserve, offer = guard_learn.reserve_words(printer['serial'], rows, history, cfg) or None, guard_learn.weigh_offer(printer['serial'], rows, cfg, busy=status.get('gcode_state') in BUSY)
                if offer: res['weigh'] = offer
            except Exception as e:
                reserve = None; log(f'learning: {e.__class__.__name__}: {e}: this answer is without the words on its reserve and without the offer of a weigh-in')
    except Exception as e:                   # a status the guard does not understand must end as a card that says so, not as a line in the log
        res['error'] = f"the {printer['name']}'s report could not be worked out ({e.__class__.__name__}: {e})"
        return res
    dated = sorted({t['label'] for r in rows if all(t['grams'] is None for t in r['trays']) for t in r['trays'] if t.get('stale')})   # the spools of a row with no known amount (also one short by what they hold at most), their entered amount out of date
    res['printer'] = {'model': printer['model'], 'name': printer['name'], 'serial': printer['serial'], 'state': status.get('gcode_state', '?'), 'job': status.get('subtask_name', ''),
                      'percent': status.get('mc_percent'), 'layer': status.get('layer_num'), 'layers': status.get('total_layer_num'), 'counted': counted, 'dated': dated,
                      'beyond': {t['label']: t['beyond'] for t in trays + gone if round(t.get('beyond') or 0)}, 'reserve': reserve, 'unlearned': unlearned,
                      'switch': sorted({t['label'].rstrip('0123456789') for t in trays if t.get('switch')}), 'refill': refill['on'], 'groups': refill['groups']}
    res['rows'] = rows
    res['preflight'] = preflight
    res['worst'] = max((r['status'] for r in rows), key=SEVERITY.get, default='UNKNOWN')
    # The trays to pick at "Send print job" for the whole plate: the first of each filament's 'use' (assess). A filament
    # without one (not enough, not loaded, unknown) is left out: no tray of the plate is good for it.
    res['plan'] = [{'slot': r['slot'], 'tray': r['use']['trays'][0]} for r in rows if r.get('use')]
    res['spools'] = trays
    try:                                     # the insights are extra: whatever goes wrong in them, the check stands
        import guard_insights
        history = None
        if cfg.get('learn'):
            import guard_learn
            history = guard_learn.load().get(printer['serial'])
        res['insights'] = guard_insights.of(plate, status, trays, profile, history, title=title)
    except Exception as e: log(f'insights: {e.__class__.__name__}: {e}')
    try:                                     # so is what the Spools tab says beside the amounts
        air, days = guard_preflight.air(status), {x['label']: x.get('days_left') for x in (res.get('insights') or {}).get('restock') or []}
        for t in trays: t.update(air.get(t['label'], {}), days_left=days.get(t['label']))
    except Exception as e: log(f'spools: {e.__class__.__name__}: {e}')
    return res

def headline(res):
    if res['error']: return 'Filament could not be checked'
    sev = SEVERITY[res['worst']]
    if sev == 4 and not any(r['status'] == 'SHORT' for r in res['rows']): return 'A filament of this print is not loaded'
    return {0: 'Enough filament for this print', 1: 'Enough filament could not be confirmed', 2: 'Filament is tight for this print',
            3: 'No single spool holds enough filament', 4: 'Not enough filament for this print'}[sev]

STATUS_WORD = {'OK': 'enough', 'TIGHT': 'tight', 'SPLIT': 'two spools', 'SHORT': 'NOT ENOUGH', 'MISSING': 'NOT LOADED', 'COLOUR': 'COLOUR NOT LOADED', 'UNKNOWN': 'unknown'}

def tray_text(row):
    return ' + '.join(t['label'] for t in row['trays']) or '-'

def need_text(row):
    return f"{row['need']:.1f} g" if row['need'] is not None else '?'

def has_text(row):
    if row['best'] is None: return '?' if row['trays'] else '-'
    return ('at most ' if row.get('most') else '') + f"{row['best']:.0f} g" + (f" ({row['total']:.0f} g in all)" if row['total'] > row['best'] else '')

def job_text(p):
    """The printer's job and where it is, in words: " (Benchy, layer 11 of 27)"; "preparing" when the layer shown may be
    the job before's; the percentage without a layer; the name alone without either; '' without a name too."""
    if p['state'] == 'PREPARE': stage = 'preparing'
    elif isinstance(p.get('layer'), int) and p['layer'] >= 1: stage = f"layer {p['layer']}" + (f" of {p['layers']}" if p.get('layers') else '')
    else: stage = f"{p['percent']} %" if p.get('percent') is not None else ''
    words = ', '.join(x for x in (p.get('job'), stage) if x)
    return f' ({words})' if words else ''

def beyond_text(p):
    """The running print's own shortfall, in words: what it needs beyond every spool the AMS goes on with once a tray runs
    out (credit): the loaded spools of the tray's filament, or the tray's backup group where the printer reports them;
    with AMS auto refill off, beyond the tray itself."""
    if p.get('refill') is False: return ''.join(f"; it needs {g:.0f} g more than {label} holds, and AMS auto refill is off" for label, g in (p.get('beyond') or {}).items())
    if p.get('groups') is None: return ''.join(f"; it needs {g:.0f} g more of {label}'s filament than the loaded spools hold" for label, g in (p.get('beyond') or {}).items())
    return ''.join(f"; it needs {g:.0f} g more than {label} and the spools the AMS goes on with from it hold" for label, g in (p.get('beyond') or {}).items())

def known_text(p):
    """The proviso to "less what the print running there still needs" where a filament is unknown because its entered
    amount is out of date: nothing can be taken off such a spool, and the line above it must not say it was."""
    return " where a spool's amount is known" if p.get('dated') else ''

def switch_text(res):
    """The Filament Track Switch in words, for a plate printed with two nozzles on a printer that has one: which AMS
    units feed either nozzle through it, so that a spool on the other side counts. '' otherwise."""
    units = (res.get('printer') or {}).get('switch') or []
    if not units or not any(r.get('nozzle') for r in res.get('rows', [])): return ''
    names = ', '.join(units[:-1]) + ' and ' + units[-1] if len(units) > 1 else units[0]
    return f"the Filament Track Switch feeds either nozzle from AMS {names}, so {'its' if len(units) == 1 else 'their'} spools count for both"

def report_text(res):
    lines = [headline(res) + (f": {res['title']}" if res['title'] else '') + (f" x {res['times']}" if res['times'] != 1 else '')]
    if res['error']: return lines[0] + '\n  ' + res['error']
    p, busy = res['printer'], ''
    if p['state'] in BUSY:
        busy = f"{job_text(p)}: " + ('what the running print still needs is taken off the spools whose amount is known' if p.get('counted') and p.get('dated') else
                                     'the running print is counted: what it still needs is taken off its spools' if p.get('counted') else
                                     "its spools are still being used, and the guard could not count that print: the amounts are the spools' amounts now")
        busy += beyond_text(p)
    switch = switch_text(res)
    lines.append(f"  {p.get('name') or p['model']}, {p['state']}" + busy + ''.join(f'; {p[key]}' for key in ('reserve', 'unlearned') if p.get(key)) + (f'; {switch}' if switch else ''))
    for r in res['rows']:
        lines.append(f"  {r['slot']:>2} {r['type']:<8} {r['colour']} {r['name'][:22]:<22} needs {need_text(r):>9}   {tray_text(r):<10} has {has_text(r):<22} {STATUS_WORD[r['status']]}"
                     + (f"  ({r['note']})" if r['note'] else ''))
    for f in res.get('preflight') or []: lines.append(f"  {f['level'].upper():<6} {f['title']}: {f['detail']}")
    picks = [f"filament {r['slot']} {', then '.join(r['use']['trays'])}" for r in res['rows'] if r.get('use')]   # assess's 'use': res['plan'], with the spools the AMS goes on to
    if picks: lines.append('  trays to pick: ' + '; '.join(picks))
    return '\n'.join(lines)

def plan_text(res):
    """The recommended trays for "Send print job", one line each: '1  Bambu PLA Basic -> C2'. '' without a plan (res['plan'])."""
    names = {r['slot']: r['name'] or r['type'] for r in res.get('rows') or []}
    return '\n'.join(f"{x['slot']}  {names.get(x['slot'], '')} -> {x['tray']}" for x in res.get('plan') or [])

def apply_text(res, plan, filled, dialog):
    """What "Apply recommended" tells: the plan as text (the trays to pick), and, when it filled "Send print job", what went in and what did not."""
    if not plan: return 'There is no recommended plan for this plate.'
    def one(x): return f"{x['slot']} -> {x['tray']}" if isinstance(x, dict) and 'slot' in x and 'tray' in x else str(x)
    pick = plan_text(dict(res, plan=plan))
    if filled is None:
        return ('Pick these trays in "Send print job":\n' if dialog else 'Pick these trays in "Send print job" (it is not open):\n') + pick
    out = ('Put into "Send print job": ' + ', '.join(one(x) for x in filled.get('filled') or []) + '. ') if filled.get('filled') else ''
    if filled.get('failed'): out += 'Not set, pick by hand: ' + ', '.join(one(x) for x in filled['failed']) + (f" ({filled['reason']})" if filled.get('reason') else '') + '.'
    elif not out: out = filled.get('reason') or 'Nothing was set.'
    return out + '\nSend is yours to press.'

def restock_text(res):
    """The restock list of res['insights'], one spool a line, for the clipboard. '' when there is none."""
    out = []
    for x in ((res.get('insights') or {}).get('restock') or []):
        days = x.get('days_left')
        out.append(f"{x.get('label', '')} {x.get('name') or x.get('type') or ''}".strip() + (f": {x['grams']:.0f} g left" if isinstance(x.get('grams'), (int, float)) else '')
                   + (f", {x['per_week']:.0f} g a week" if isinstance(x.get('per_week'), (int, float)) else '')
                   + (f", {days:.0f} days left" if isinstance(days, (int, float)) else ', not enough history') + (f" ({x['note']})" if x.get('note') else ''))
    return '\n'.join(out)

def exit_code(res):
    if res['error']: return 3
    return {0: 0, 1: 1, 2: 1, 3: 1, 4: 2}[SEVERITY[res['worst']]]


# ---------------------------------------------------------------- the watcher

def temp_name(gcode_path):
    return re.match(r'\.(\d+)\.(\d+)\.gcode$', os.path.basename(gcode_path))

def studio_pid(gcode_path):
    """The process id of the Bambu Studio copy that sliced a temporary G-code: it is in the file's name, .<pid>.<n>.gcode."""
    m = temp_name(gcode_path)
    return int(m.group(1)) if m else None

def plate_number(gcode_path):
    """The number of a temporary G-code, counted from 1 (the name counts from 0). It tells the plates of one copy of
    Bambu Studio apart, and is not the plate's number in its project: the name's number is one count over every plate
    that copy has sliced since it started, of any project (GLOBAL_PLATE_INDEX in PartPlate::get_tmp_gcode_path, which
    the temporary project files count too). One project's two plates were 1 and 2 on 2026-12-14, and the plate of another
    sliced next, its plate 5, was 3. The printer names the file it prints by the project's plate (guard_ledger.job_plate)."""
    m = temp_name(gcode_path)
    return int(m.group(2)) + 1 if m else None

def plates_of_project(path):
    """[(index, name)] of the plates a Bambu Studio project file lists in Metadata/model_settings.config (<plate> with
    plater_id and plater_name), and the indexes slice_info.config says are sliced in it ([] when it has none); None for
    a file that cannot be read as one. Read only."""
    import xml.etree.ElementTree as ET, zlib
    try:
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
            read = lambda n: ET.fromstring(z.read(n)) if n in names else None
            settings, info = read('Metadata/model_settings.config'), read('Metadata/slice_info.config')
            sliced = [int(m.get('value')) for p in (info.iter('plate') if info is not None else []) for m in p.iter('metadata')
                      if m.get('key') == 'index' and (m.get('value') or '').isdigit()]
            sliced += [int(n.split('_')[1].split('.')[0]) for n in names if re.fullmatch(r'Metadata/plate_\d+\.gcode', n)] if not sliced else []
            listed = []
            for p in (settings.iter('plate') if settings is not None else []):
                meta = {m.get('key'): m.get('value') or '' for m in p.findall('metadata')}
                if (meta.get('plater_id') or '').isdigit(): listed.append((int(meta['plater_id']), meta.get('plater_name', '').strip()))
            return listed, sorted(set(sliced))
    except (OSError, ValueError, KeyError, zipfile.BadZipFile, ET.ParseError, RuntimeError, EOFError, zlib.error): return None

def plate_project(gcode_path):
    """{'plate_index': the plate's number in its project, 'plate_name': its name} of a temporary G-code, each only when it can be
    read: {} when neither can. The G-code names neither. Bambu Studio writes the plate's own project file beside it
    (.<pid>.<n>.3mf): the one plate it lists as sliced is the plate. Failing that, a project that was saved with one
    plate has that one (origin.txt of the session folder names it). Nothing of Bambu Studio's is written."""
    m = temp_name(gcode_path)
    if not m: return {}
    def of(path, only_sliced):
        got = plates_of_project(path) if os.path.isfile(path) else None
        if not got: return {}
        listed, sliced = got
        pick = sliced if only_sliced else [i for i, _ in listed]
        if len(pick) != 1: return {}
        name = next((n for i, n in listed if i == pick[0]), '')
        return dict({'plate_index': pick[0]}, **({'plate_name': name} if name else {}))
    found = of(os.path.join(os.path.dirname(gcode_path), f'.{m.group(1)}.{m.group(2)}.3mf'), True)
    if found: return found
    try:
        with open(os.path.join(os.path.dirname(os.path.dirname(gcode_path)), 'origin.txt'), encoding='utf-8', errors='replace') as f: origin = f.read().strip()
    except OSError: return {}
    return of(origin, False) if origin.lower().endswith('.3mf') else {}

def plate_words(res):
    """How an answer (or a slice: 'plate_index', 'plate_name', 'plate') names its plate to the owner: "plate 5 (140mm)"
    by its number in its project and its name; with no number, its name; with neither, what it holds ("PLA + PETG
    plate"); '' when it holds nothing to say. Never the number of Bambu Studio's temporary file (plate_number)."""
    index, name = res.get('plate_index'), res.get('plate_name')
    if index: return f'plate {index}' + (f' ({name})' if name else '')
    if name: return f'plate "{name}"'
    held = ' + '.join(dict.fromkeys(f['type'] for f in (res.get('plate') or {}).get('filaments') or [] if f.get('type')))
    return f'{held} plate' if held else ''

def name_plate(res, path):
    """Puts on an answer what tells its plate: Bambu Studio's process, the temporary file, when it was sliced, and the
    plate's place and name in its project. plate_no is the counter of the temporary file: a key (plate_key,
    ignore_key), never said to the owner."""
    named = plate_project(path)
    res.update(pid=studio_pid(path), plate_no=plate_number(path), gcode=path, at=time.time(), plate_index=named.get('plate_index'), plate_name=named.get('plate_name'))
    return res

def newest_gcode(pid=None):
    """The temporary G-code written last (by the Bambu Studio copy with this process id, when one is given), or None."""
    files = [p for p in temp_gcodes() if pid is None or studio_pid(p) == pid]
    try: return max(files, key=os.path.getmtime) if files else None
    except OSError: return None

def plate_at(path):
    """The plate of a G-code file, or None while it cannot be read."""
    try:
        with open(path, 'rb') as f: return parse_plate(read_head(f))
    except (OSError, ValueError): return None

def printer_for(plate):
    """The printer a plate is checked against, as Bambu Studio's configuration knows it (the printer is not asked), or
    None; None as well whatever keeps it from being told. This look only names the printer on the "Checking…" line:
    an error it let through (a configuration of another shape) ended the slice's check before evaluate, which says
    the same error on a card, was reached."""
    try: return pick_printer(plate['printer_model'], known_printers(bs_conf())) if plate else None
    except Exception: return None

def checking_text(printer):
    return f"Checking the spools on the {printer['name']}…" if printer else 'Checking the spools…'

def studio_version():
    try: return str(bs_conf().get('app', {}).get('version', ''))
    except Exception: return ''              # whatever its shape: asked while a slice is remembered, on the watcher's thread

def profile_name(title, plate_no, plate):
    """The file that holds a slice's per-layer profile, named from the slice: its title, plate, layers and grams."""
    key = json.dumps([title, plate_no, plate.get('layers'), [[f['slot'], round(f['grams'], 2)] for f in plate['filaments']]])
    return hashlib.sha1(key.encode('utf-8')).hexdigest()[:16] + '.json'

def load_profile(entry, part='layers'):
    """One part of a remembered slice's profile (see layer_profile), by slot: 'layers' [grams by layer], 'purge' or
    'pushed'; 'changes' is the list of filament changes, as layer_profile gives it. None: it has none, or the file is gone."""
    if not entry or not entry.get('profile'): return None
    try:
        kept = read_json(os.path.join(STATE_DIR, 'profiles', os.path.basename(entry['profile'])), {})[part]
        return kept if isinstance(kept, list) else {int(k): v for k, v in kept.items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError): return None

def remember_slice(title, plate_no, plate, profile=None, named=None, made=None):
    """Notes a slice that was read: which Bambu Studio version wrote it (the self-test reports that), what it needs
    of which filament (guard_ledger counts a print down from it when the printer starts a job of that name, and tells
    by the filament which spools a print has gone on from when its own tray is empty) and, when given, its per-layer
    profile (what a print of it still needs while it runs). A profile is a file of its own in profiles/, because the
    state file is read and written whole at every change: its parts as layer_profile gives them, by slot and layer.
    Kept are the 30 newest slices, each with its profile. A plate sliced again keeps its 3 newest slices that differ
    (an unchanged re-slice takes the place of its like): the job on the printer may be printed from an earlier one, and
    guard_ledger counts it by the one that needs most (versions). And no slice is let go, for either limit, that a job
    a printer was last seen with may be printed from (the state's 'on', guard_ledger.note_job): the nine-up that
    prints for a day is still there after thirty other plates. A slice that a "Send print job" offered before it was
    remembered is marked as offered then (guard_ledger.note_send). named: the plate's place and name in its project
    (plate_project), kept with the slice for what is said of it; the slice's 'plate' stays the temporary file's number,
    the key of the slice. made: when its G-code was written, the earliest for a slice remembered again unchanged; a job
    that was on the printer before then does not print it (guard_ledger.candidates)."""
    import guard_ledger
    words = plate_words(dict(named or {}, plate=plate))
    version, folder = studio_version(), os.path.join(STATE_DIR, 'profiles')
    name = profile_name(title, plate_no, plate) if profile else None
    with state_lock():
        if name:
            try:
                kept = {part: ([[a, b, z, n, round(g, 4)] for a, b, z, n, g in by_slot] if part == 'changes' else {str(s): [round(g, 4) for g in grams] for s, grams in by_slot.items()})
                        for part, by_slot in profile.items()}
                write_json(os.path.join(folder, name), kept, separators=(',', ':'))
            except OSError as e:                                     # another program holding the old file: the slice counts, without a profile
                log(f'{title}, {words or "a plate"}: its per-layer profile could not be kept ({e.__class__.__name__}): a print of it is not counted while it runs'); name = None
        def change(st):
            st['verified'] = {'version': version, 'at': time.time()}
            mine = {'title': title, 'plate': plate_no, 'layers': plate.get('layers'), 'at': time.time(),
                    'filaments': [{k: f[k] for k in ('slot', 'grams', 'type', 'colour', 'fid', 'nozzle') if k in f} for f in plate['filaments']]}
            if name: mine['profile'] = name
            mine.update({k: v for k, v in (named or {}).items() if v})
            sent = guard_ledger.offered(mine, st.get('sent'))
            if sent: mine['sent'] = sent
            same = lambda s: (s['title'], s.get('plate')) == (title, plate_no)
            held = lambda s: any(guard_ledger.fits(s, job.get('name') or '', job.get('layers')) for job in st.get('on', {}).values())
            rest = [s for s in st.get('slices', []) if not (same(s) and (s.get('layers'), s['filaments']) == (mine['layers'], mine['filaments']))]
            again = [guard_ledger.made(s) for s in st.get('slices', []) if s not in rest]
            if made or again: mine['made'] = min([made or mine['at'], *again])
            older = [s for s in rest if same(s)]
            gone = [id(s) for s in older[2:] if not held(s)]
            st['slices'] = [s for n, s in enumerate([mine] + [s for s in rest if id(s) not in gone]) if n < 30 or held(s)]
            return {s.get('profile') for s in st['slices']}
        kept = update_state(change)
        for old in (os.listdir(folder) if os.path.isdir(folder) else []):
            if old.endswith('.json') and old not in kept:
                try: os.remove(os.path.join(folder, old))
                except OSError: pass

class Watcher:
    """Finds each newly sliced plate once: a temporary G-code that has stopped changing and carries its totals.
    problems collects (path, why) for files Bambu Studio has finished and the guard cannot read."""
    def __init__(self, skip_existing=True):
        self.done, self.waiting, self.problems = {}, {}, []
        if skip_existing:
            for p in temp_gcodes(): self.done[p] = self.key(p)
    @staticmethod
    def key(path):
        try: st = os.stat(path); return (st.st_mtime_ns, st.st_size)
        except OSError: return None
    def new_plates(self):
        out = []
        for path in temp_gcodes():
            key = self.key(path)
            if key is None or self.done.get(path) == key: continue
            if self.waiting.get(path) != key or time.time() - key[0] / 1e9 < 2.0:
                self.waiting[path] = key; continue                               # still being written: look again next round
            try:
                with open(path, 'rb') as f: plate = parse_plate(read_head(f))
            except OSError: continue                                             # Bambu Studio has it open: look again next round
            except ValueError as e:
                self.done[path] = key; self.problems.append((path, str(e))); continue
            if plate is None:                                                    # totals not written yet; after three quiet minutes they will not come
                if time.time() - key[0] / 1e9 > 180: self.done[path] = key; self.problems.append((path, 'it carries no filament totals'))
                continue
            self.done[path] = key; self.waiting.pop(path, None)
            out.append((path, plate))
        return out


CLOSE_AFTER = 10                                          # seconds Bambu Studio has to be gone before the guard goes too
LISTEN_EVERY = 2.0                                        # seconds between two looks of the listener for Bambu Studio
SEND_MOST = 30                                            # the plates of a project checked again when "Send print job" opens: the ones sliced last
WEIGH_MOVED = 2.0                                         # grams a tray's reading may have moved since its card for a weigh-in to be kept against it
IGNORE_DAYS, IGNORE_GROWTH = 7, 5.0                       # "Ignore for this plate" ends after as many days, or with a filament as many grams further short
UNSAVED = 'Unsaved project'                               # what project_title calls every project that was never saved

def plate_key(res):
    """The plate an answer is for: Bambu Studio's process, the project's title, the plate's number."""
    return (res.get('pid'), res['title'], res.get('plate_no'))

def written(path):
    """When a file was last written; 0 for one that has gone meanwhile."""
    try: return os.path.getmtime(path)
    except OSError: return 0.0

def ignore_key(res):
    """(project, plate) under which "Ignore for this plate" is kept for an answer, both as the state file names them;
    None when there is nothing to tell the project by. A project that was never saved shares its title with every other
    such project (one ignored at 5 g short muted them all): it is told by the session folder of its G-code, and not at
    all when the answer comes from no temporary G-code (`check --popup`). The plate is plate_number: Bambu Studio's
    count of the temporary files it has written, not the plate's place in its project. It tells the plates of one
    running copy of Bambu Studio apart and no more, so what is kept under it says which plate it was (shortfalls)."""
    project = res['title'] if res['title'] != UNSAVED else os.path.dirname(os.path.dirname(res['gcode'])) if res.get('gcode') else None
    return (project, str(res.get('plate_no'))) if project else None

def shortfalls(res):
    """What an ignore accepts of an answer: per row its slot, its result, its material and colour, the plate's layer count,
    the row's need as sliced, and the grams it falls short by, twice: of the spools AMS auto refill goes on between,
    and of all its spools (0 where they hold the need, all of it where no spool counts). That need is the one the row
    was judged by, with the filaments that share its spools (share_spools). The second figure alone was kept before:
    an ignore at "short by 5 g; AMS auto refill does not go on from A1 to A2" stood at 95 g, since A2 held it. The
    card's "short by" is the first figure while all the spools hold the need and the second from there on, so it falls
    back to nothing where the need passes them: kept alone, an ignore at 95 g would stand with the need 105 g larger.
    The layer count and the sliced need are what is known of the plate itself: after a restart of Bambu Studio another
    plate of the project can have this plate's number (ignore_key)."""
    layers, grams = (res.get('plate') or {}).get('layers'), lambda g: g if g is None else round(g, 2)   # no need: a filament without a weight (parse_plate)
    def short(r, held): return round(max(0.0, (r.get('together') or r['need'] or 0.0) - (r[held] or 0.0)), 1)
    return [[r['slot'], r['status'], r['type'], r['colour'], layers, grams(r.get('sliced', r['need'])), short(r, 'reach'), short(r, 'total')] for r in res['rows']]

def ignore_lasts(entry):
    """Whether an ignore kept in the state file ({'at', 'rows': shortfalls}) is still in its IGNORE_DAYS. 1.4 kept a bare
    string, undated: that has lapsed."""
    return isinstance(entry, dict) and isinstance(entry.get('at'), (int, float)) and 0 <= time.time() - entry['at'] <= IGNORE_DAYS * 86400

def ignore_covers(entry, res):
    """Whether a kept ignore covers an answer: it lasts; the rows, their filaments and results and the plate's layer count
    are the ones accepted; each row's need as sliced is within IGNORE_GROWTH of what it was (the same plate, sliced
    again with little changed, not another one that has its number); and no row is more than IGNORE_GROWTH further
    short than it was, by either figure (shortfalls). An entry kept in an earlier shape, without the filament or
    without the layer count and the need, covers nothing: its plate is asked about once more."""
    if not ignore_lasts(entry): return False
    was, now = entry['rows'], shortfalls(res)
    def as_accepted(old, new):
        return (len(old) == len(new) and old[:5] == new[:5] and (old[5] == new[5] if None in (old[5], new[5]) else abs(new[5] - old[5]) <= IGNORE_GROWTH)
                and all(new[k] - old[k] <= IGNORE_GROWTH for k in (6, 7)))
    return len(was) == len(now) and all(as_accepted(old, new) for old, new in zip(was, now))


ACTIONS = {}                                              # what Guard.act does for a name the guard does not know: name -> fn(guard, res, arg)

def register_action(name, fn):
    """Adds an action for Guard.act (a button of the card, registered with guard_ui.register_button, names it). The guard's own names stand."""
    ACTIONS[name] = fn


class Guard:
    """The running guard: it shows every answer, and does what the card and the icon ask for. Everything that
    touches the card runs on the Tk thread, through `todo`; asking the printer takes seconds and runs on threads of
    its own. standing = the watcher (icon, Send dialog, entered amounts); otherwise one card, for `check --popup`."""
    def __init__(self, cfg, root, standing=True):
        import guard_ui
        self.cfg, self.root, self.standing = cfg, root, standing
        self.todo, self.stopping = queue.Queue(), threading.Event()
        self.last, self.paused, self.ticks, self.sending, self.jobs = None, False, 0, set(), {}
        self.warning = None                                   # the warning on the full card, while it stands: see standing_warning
        self.held, self.icon_shows = {}, None                 # the warnings that wait for that card to go, by plate (hold); what the icon was last given
        self.blind = None                                     # what the icon says while slices cannot be read (not_checking)
        self.informed = False                                 # was it looked up whether there is an update to tell of (greet)
        self.busy, self.greeted = {}, False                   # the checks someone waits for, by what started them: (their line, its text)
        self.told = set()                                     # what was said in the log once, and is not said again in this run
        self.looking = None                                   # the look at the printers when the guard starts (look_at_printers)
        self.away, self.listened, self.closed = None, False, False   # since when Bambu Studio is gone; has a listener been running; did the guard end for that (go_with_studio)
        self.watcher = None                                   # the thread that watches for slices, once it runs (watch_slices)
        self.card = guard_ui.Card(root, act=self.act, on_close=None if standing else root.quit)
        self.card.empty_spool = cfg['empty_spool_g']
        self.card.alone = not standing                        # no watcher behind this card: its amount window looks whether one runs
        self.tray = guard_ui.Tray(self) if standing else None

    # -- showing an answer
    def ignored(self, res):
        """Whether the answer's finding is ignored for its plate. What cannot be looked up is not: a state file held
        elsewhere at that moment once left a warning as a line in the log, with no card."""
        key = ignore_key(res)
        if not key: return False
        try:
            plates = load_state().get('ignored', {}).get(key[0])
            return isinstance(plates, dict) and ignore_covers(plates.get(key[1]), res)
        except OSError as e: log(f"{res['title']}: what is ignored could not be looked up ({e.__class__.__name__}: {e}): shown as not ignored"); return False
        except (TypeError, LookupError, AttributeError): return False   # a state, or an entry, no version of the guard wrote ignores nothing

    def popup_on(self):
        """The results popup_on names, in capitals: as the guard reads the list, and as the menu ticks it. A name that is
        no result to warn of is said in the log, once in a run; so is a value that is no list, read as the default."""
        on, known = self.cfg.get('popup_on'), [s for s in SEVERITY if s != 'OK']
        names = [str(s).upper() for s in on] if isinstance(on, list) else list(DEFAULTS['popup_on'])
        odd = ([f'names "{s}", which is no result to warn of ({", ".join(known)})' for s in names if s not in known] if isinstance(on, list)
               else ['is not a list of results: the default is used'])
        for what in odd:
            if what not in self.told: self.told.add(what); log(f'popup_on in config.json {what}')
        return names

    def opening(self, res):
        """The results among an answer's rows that open the full card. SHORT and MISSING do whatever popup_on holds: a list
        written by hand to add UNKNOWN replaced the whole default, and turned the "not enough" card off. The others do
        when popup_on names them; OK never does (its card would stand like a warning's, in every other answer's way).
        Any such row opens the card, not the worst row alone: COLOUR ranks with SHORT, and a COLOUR row that was not to
        be warned of hid the SHORT row after it."""
        on = (set(self.popup_on()) | {'SHORT', 'MISSING'}) - {'OK'}
        return [r['status'] for r in res['rows'] if r['status'] in on]

    def rank(self, res):
        """How much an answer asks to be seen, for choosing among a project's plates: (2, the severity of its worst row
        that opens the card) when it opens the card by itself, which an ignored one ('ignored', as set on it) does not;
        (1, 0) for a plate that could not be checked, which is not a fine one; (0, its severity) for the rest, a line at
        most, and (0, -1) for a plate sliced for a printer the guard has none to ask about."""
        if res['error']: return (0, -1) if res.get('quiet') else (1, 0)
        opening = [] if res.get('ignored') else self.opening(res)
        return (2, max(SEVERITY[s] for s in opening)) if opening else (0, SEVERITY[res['worst']])

    def on_icon(self):
        """The answer the icon stands for: the last one shown, or a warning that still waits to be shown (held) when that
        is the worse. So the icon is green only when no plate that was checked has a warning that was neither shown nor
        ignored."""
        waits = max(list(self.held.values()), key=self.rank, default=None)   # a list: the icon's menu asks from a thread of its own
        return waits if waits and (not self.last or self.rank(waits) > self.rank(self.last)) else self.last

    def last_text(self):
        res = self.on_icon()
        if self.paused or self.blind: return 'Checks are paused' if self.paused else self.blind
        if not res: return 'No slice checked yet'
        return f"{headline(res)} · {res['title']}" + (f", {plate_words(res)}" if plate_words(res) else '')

    def show_icon(self):
        """The icon's colour and tooltip: those of the answer it stands for (on_icon); grey, and saying so, while checks
        are paused (an answer asked for from the icon then turned it green, as if slices were being checked) and while
        slices cannot be read (not_checking)."""
        import guard_ui
        res = self.on_icon(); now = ('muted' if self.paused or self.blind or not res else guard_ui.tone_of(res), self.last_text())
        if self.tray and now != self.icon_shows: self.icon_shows = now; self.tray.set(*now)
        if self.tray: self.tray.refresh()

    def not_checking(self, lines=None, pid=None):
        """Bambu Studio wrote a slice the guard cannot read: the icon goes grey and says "Filament is not being checked",
        until a slice reads again (take_slice). It kept the colour and tooltip of the last answer, green as may be,
        while no slice was checked. lines: the card that says why, shown once for a Bambu Studio version."""
        self.blind = 'Filament is not being checked'; self.show_icon()
        if lines: self.say(self.blind, lines, 'danger', pid)

    def standing_warning(self):
        """The warning whose card still stands: (its plate: Bambu Studio's process, the project, the plate number; its
        rank; its card's window; the answer), or None."""
        return self.warning if self.warning and self.card.is_open() and self.card.win is self.warning[2] else None

    def say(self, headline, lines, tone='muted', pid=None, beside=None, buttons=()):
        """A card of the guard's own, which is no answer (guard_ui's note). There is one card at a time: a warning whose
        place it takes is not ended by it, but waits (held) and shows again when this card has gone. "Filament is not
        being checked" or "This setting was not kept" once took a "Not enough" for good."""
        stands = self.standing_warning()
        if stands: self.held[stands[0]] = stands[3]
        self.card.note(headline, lines, tone, pid, beside, buttons)

    def hold(self, res):
        """An answer that may not take a standing warning's place. A warning is kept, the latest of its plate, and shows
        when that card has gone (next_held): held back and dropped, it was never shown at all. A fine answer ends what
        was kept of its plate."""
        if self.rank(res)[0]: self.held[plate_key(res)] = res
        else: self.held.pop(plate_key(res), None)
        self.show_icon()

    def next_held(self):
        """Shows the worst of the warnings that waited, as the answer it is; its card says how old it is."""
        return self.deliver(self.held.pop(max(self.held, key=lambda plate: self.rank(self.held[plate]))))

    def show_held(self):
        """Every 0.4 s on the Tk thread: with no card in the way (the standing one closed by the user) and no check under
        way, the next warning that waited shows."""
        if self.held and not self.card.is_open() and not self.busy: self.next_held()

    def deliver(self, res, full=False, beside=None):
        """One answer: the full card for a warning (and whenever it is asked for), one line that goes away otherwise.
        beside: the "Send print job" dialog, next to which only a warning is worth a card. True when the full card shows.
        A warning's card that stands (a plate that could not be checked counts as one) gives way to a new answer for its
        own plate of its own Bambu Studio, to a worse answer, to a warning beside "Send print job" (every plate was
        checked again for it) and to what the user asks for; to nothing else. Another plate's fine answer, or another
        Bambu Studio's, once put a line that went after 8 seconds in its place and turned the icon green: now it does
        not show, and the icon keeps the warning's colour. Another plate's warning that may not take its place waits
        (hold), and shows when the standing card has gone."""
        res.setdefault('at', time.time())                     # when it was checked, where the check did not say (`check --popup`): a card that shows it later says so
        if not res['error']: res['ignored'] = self.ignored(res)
        rank, plate, stands = self.rank(res), plate_key(res), self.standing_warning()
        own = bool(stands) and stands[0] == plate
        if stands and not full and not own and (not rank[0] if beside else rank <= stands[1]): return self.hold(res)
        self.held.pop(plate, None); self.last = res; self.show_icon()
        if full or rank[0]:
            self.card.show(res, beside=beside, hold=not full)
            self.warning = (plate, rank, self.card.win, res) if rank[0] else None
            return True
        if own and self.held: self.card.close(); return self.next_held()   # its plate is fine now: the worst that waited behind it shows, not this plate's line
        if not beside and self.cfg['ok_seconds'] and not res['error']: self.card.show(res, brief=self.cfg['ok_seconds'], hold=True)
        elif res.get('line') and not beside and self.cfg['ok_seconds']: self.card.line(res['line'], 'muted', self.cfg['ok_seconds'], res.get('pid'), hold=True)   # a plate that is not checked, and why (evaluate)
        elif own: self.card.close()                           # its plate is fine now and no line takes the card's place: it must not go on saying otherwise
        if own or not beside: self.warning = None

    # -- what the card and the icon ask for
    def later(self, work, then, otherwise=None):
        """work() on a thread of its own, then(its result) on the Tk thread; otherwise() there when work failed."""
        def run():
            try: out = work()
            except Exception as e:
                if otherwise: self.todo.put(otherwise)
                log(f'error: {e.__class__.__name__}: {e}')
                return
            self.todo.put(lambda: then(out))
        threading.Thread(target=run, daemon=True).start()

    def act(self, name, res, arg=None):
        import guard_ledger
        if name == 'recheck': self.recheck(res, self.card.beside)
        elif name == 'details': self.deliver(res, full=True)
        elif name == 'ignore':
            on, key = not res.get('ignored'), ignore_key(res)
            if not key: return
            def change(st):                                   # what has lapsed goes with every change: a session folder is never seen again
                kept = {p: {n: e for n, e in plates.items() if ignore_lasts(e)} for p, plates in st.get('ignored', {}).items() if isinstance(plates, dict)}
                if on: kept.setdefault(key[0], {})[key[1]] = {'at': time.time(), 'rows': shortfalls(res)}
                else: kept.get(key[0], {}).pop(key[1], None)
                st['ignored'] = {p: plates for p, plates in kept.items() if plates}
            update_state(change)
            log(f"{res['title']}" + (f", {plate_words(res)}" if plate_words(res) else '') + ': this finding is '
                + (f'ignored for {IGNORE_DAYS} days, unless it changes or grows by more than {IGNORE_GROWTH:g} g' if on else 'no longer ignored'))
            if on: self.card.close()
            else: self.deliver(res, full=True, beside=self.card.beside)
        elif name == 'spool':                                 # the empty spool's weight typed in the amount window: the next one starts with it
            if not arg or arg <= 0: return                    # 0 is the filament weighed alone, not a spool: as the next window's start it put 250 g too much on the next spool
            self.card.empty_spool = arg
            if arg != self.cfg.get('empty_spool_g'):
                try: self.keep('empty_spool_g', arg)          # the amount is stored by now, and a folder that cannot be written must not cost it
                except OSError as e: log(f"the empty spool's weight, {arg:g} g, could not be kept in config.json ({e.__class__.__name__}): it is used until the guard stops")
        elif name == 'amount':
            tray, grams = arg
            guard_ledger.enter(res['printer']['serial'], tray, grams); self.recheck(res, self.card.beside)
        elif name == 'asked':                                 # asked from within the card as it shows: a state file that cannot be written now must not
            import guard_learn                                # cost the card. The offer then may come again.
            try: guard_learn.asked(res['printer']['serial'], arg['label'])
            except OSError as e: log(f"{arg['label']}: that a weigh-in was offered could not be noted ({e.__class__.__name__}: {e}): it may be offered again")
        elif name == 'weigh': self.weigh_in(res, *arg)
        elif name == 'tab':
            if self.card.tab != arg: self.card.select(arg)
        elif name == 'copy': self.copy(res, arg)
        elif name == 'all_plates': self.all_plates(res)
        elif name == 'apply': self.apply(res)
        elif name in ACTIONS:
            try: ACTIONS[name](self, res, arg)
            except Exception as e:                            # an action added from outside must not end the guard's loop
                log(f'the action {name} failed: {e.__class__.__name__}: {e}'); self.card.tell(f'That did not work ({e.__class__.__name__}).', 'danger')

    def copy(self, res, tab=None):
        """The plain-text answer on the clipboard; on the Insights tab, the restock list."""
        text = restock_text(res) if tab == 'insights' else report_text(res)
        if not text: self.card.tell('Nothing to copy.'); return
        self.root.clipboard_clear(); self.root.clipboard_append(text)
        self.card.tell('Restock list copied.' if tab == 'insights' else 'Answer copied.')

    def all_plates(self, res):
        """Checks the plates of the project together, as one: every plate the Bambu Studio of this card has sliced in it."""
        path = newest_gcode(res.get('pid'))
        if not path: self.card.tell('No sliced plate found.', 'warn'); return
        self.card.tell('Checking all plates…')
        def then(out):
            if isinstance(out, dict) and 'rows' in out:
                out.setdefault('pid', res.get('pid')); out.setdefault('at', time.time()); self.deliver(out, full=True, beside=self.card.beside)
            else: self.card.tell(str(out) if out else 'Nothing to report.')
        self.later(lambda: check_sliced(path, self.cfg), then, lambda: self.card.tell('The plates could not be checked together; the log has why.', 'danger'))

    def apply(self, res):
        """"Apply recommended": checks the plate again, as the plan would print it, and takes the advice. When "Send print job" is open
        the trays are put into it (guard_send.fill); otherwise they are shown to pick by hand. Never presses Send, never asks the
        printer anything beyond the check, and notes in the state file that the advice was taken."""
        import guard_ui
        def work():
            new = self.again(res)
            if new.get('error'): new = res                    # the printer could not be asked now: the advice of the card stands
            plan = new.get('plan') or []                      # none now is an answer: the card's trays may hold too little since
            dialogs = guard_ui.send_dialogs() if plan else {}
            filled, guard_send = None, None
            if dialogs:
                try: import guard_send
                except ImportError: pass
                if guard_send:
                    pid = res.get('pid') if res.get('pid') in dialogs.values() else next(iter(dialogs.values()))
                    filled = guard_send.fill(pid, plan, new)          # the fresh answer: fill checks the dialog shows this plate, and names the trays
            summary = getattr(guard_send, 'summary', None) if filled is not None else None
            return new, plan, next(iter(dialogs), None), filled, (summary(filled) if summary else None)
        def then(out):
            new, plan, dialog, filled, said = out
            beside = dialog if dialog and guard_ui.visible(dialog) else (self.card.beside if guard_ui.visible(self.card.beside) else None)
            self.deliver(new, full=True, beside=beside)
            text = said or apply_text(new, plan, filled, bool(dialog))
            self.card.tell(text, 'warn' if not plan or (filled or {}).get('failed') else 'ok')
            log(f"{res['title']}: apply recommended: " + text.replace('\n', ' | '))
            if plan:
                try: update_state(lambda st: st.setdefault('advice', {}).__setitem__(res['title'], {'at': time.time(), 'plan': plan, 'filled': bool(filled and filled.get('filled'))}))
                except OSError as e: log(f'that the advice was taken could not be noted ({e.__class__.__name__}: {e})')
        self.card.tell('Checking the plate as the plan would print it…')
        self.later(work, then, lambda: self.card.tell('The plate could not be checked again; the log has why.', 'danger'))

    def weigh_in(self, res, tray, grams, told=None):
        """A weigh-in saved in its window: kept only against a reading the printer gives now. It was set against the reading
        of the card it came from, however old: C3 at 105 g on the card, a print, the spool weighed at 20 g, and the tray
        was kept as one that reads 105 g with 20 g on it, which counted every tray of the printer 85 g lower. The printer
        is asked again; the weigh-in is kept, against the reading it gives, when no job is on the printer and the tray
        holds the same spool (tag, material, colour) at a reading within WEIGH_MOVED of the one the window showed.
        Otherwise nothing is kept. The window has stayed open with the weight typed, and is told why and what to do
        (told, see guard_ui.Card); where it has gone meanwhile, a card says why and offers the new check to weigh from.
        A weigh-in refused takes back the note that one was offered (guard_learn.unasked): "Check again, then weigh
        from the new card" led to a card without "Weigh C3…", for a week. One that is kept notes the offer anew, or the
        next card would ask for the spool just weighed."""
        import guard_ui, guard_learn
        label, beside = tray['label'], self.card.beside
        where = lambda: beside if guard_ui.visible(beside) else None
        def refuse(why, do='Save again in a moment.'):
            log(f'{label}: weigh-in not saved: {why}')
            try: guard_learn.unasked(res['printer']['serial'], label)
            except OSError as e: log(f'{label}: that its weigh-in was refused could not be noted ({e.__class__.__name__}: {e}): it may not be offered again this week')
            if told and told(f'{why}: weigh-in not saved. {do}'): return
            self.say('Weigh-in not saved', [(False, f'{why}: weigh-in not saved. Check again, then weigh from the new card.')], 'warn', res.get('pid'), where(),
                     buttons=[('Check again', lambda: self.recheck(res, where()))])
        def then(new):
            now = None if new['error'] else next((t for r in new['rows'] for t in r['trays'] if t['label'] == label), None)
            if new['error']: return refuse(f"The printer could not be asked what {label} reads now ({new['error']})")
            if new['printer']['state'] in BUSY: return refuse(f"The {new['printer']['model']} is printing, and {label}'s reading is moving", 'Weigh the spool from a new check when the print is over.')
            if not now or now.get('reading') is None or (now.get('spool'), now['type'].upper(), now['colour']) != (tray.get('spool'), tray['type'].upper(), tray['colour']):
                return refuse(f'{label} no longer holds the spool that card showed', 'Put the spool back in its tray and, once the printer has read it, save again.')
            if abs(now['reading'] - tray['reading']) > WEIGH_MOVED:
                return refuse(f"{label} read {tray['reading']:.0f} g on that card and reads {now['reading']:.0f} g now", 'Check again, then weigh from the new card.')
            try: guard_learn.weigh(res['printer']['serial'], label, now['reading'], grams,
                                   {'id': now.get('spool'), 'type': now['type'], 'colour': now['colour'], 'fid': now.get('fid'), 'weight': now.get('weight')})
            except OSError as e: return refuse(f'The weigh-in of {label} could not be written ({e.__class__.__name__})')
            self.act('asked', res, tray)
            if told: told('')
            self.recheck(res, where())
        self.later(lambda: self.again(res), then, lambda: refuse(f'The printer could not be asked what {label} reads now'))

    def again(self, res):
        """The plate of an answer, checked again now: the new answer, with what tells its plate carried over. An answer
        for a G-code that could not be read (not_read) has no plate: the file is read again, and the answer stands
        while it still cannot be."""
        plate = res['plate'] or (plate_at(res['gcode']) if res.get('gcode') else None)
        new = evaluate(plate, self.cfg, res['title'], res['times']) if plate else dict(res)
        new.update(pid=res.get('pid'), plate_no=res.get('plate_no'), plate_index=res.get('plate_index'), plate_name=res.get('plate_name'), gcode=res.get('gcode'), at=time.time()); return new

    @staticmethod
    def not_read(path, why):
        """The answer for a sliced plate whose G-code could not be read: one that could not be checked, which is not a
        fine one (rank), with nothing of the plate in it but where it is."""
        return name_plate({'title': project_title(path), 'model': '', 'time': '', 'times': 1, 'plate': None, 'printer': None, 'rows': [], 'worst': 'UNKNOWN', 'error': why}, path)

    def recheck(self, res, beside=None):
        import guard_ui
        where = lambda: beside if guard_ui.visible(beside) else None
        def then(new):                                        # the card first, here as after a slice: nothing of the log may hold back an answer
            try: self.deliver(new, full=True, beside=where())
            finally: log('checked again: ' + report_text(new).replace('\n', ' | '))
        self.later(lambda: self.again(res), then, lambda: self.deliver(res, full=True, beside=where()))

    def check_newest(self, pid=None, beside=None):
        """From the icon: the newest slice, as a full card. At "Send print job" (beside): every plate of the project the
        sending Bambu Studio has sliced, because which of them is being sent cannot be read; the answer that most asks
        to be seen (rank) shows, when it is a warning, and names its plate. Of more than SEND_MOST plates the ones
        sliced last are checked, and what shows says how many were not: silence beside the dialog means every sliced
        plate is fine. The plates read there are what could go: guard_ledger.note_send keeps them."""
        import guard_ui, guard_ledger
        key = None if beside else 'icon'                      # beside the dialog only a warning shows: no line while it is checked
        if key in self.busy: self.checking(key, self.busy[key][1]); return     # asked again while its check runs: it says so, and starts nothing
        newest = newest_gcode(pid)
        if not newest:
            if beside: guard_ledger.sends_unknown()                              # a sliced file opened from the disk: what is sent is not known
            else: self.say('No sliced plate found', [(None, 'Slice a plate in Bambu Studio first.')])
            return
        folder = os.path.dirname(newest)
        plates = sorted((p for p in temp_gcodes() if os.path.dirname(p) == folder), key=written, reverse=True) if beside else [newest]
        paths, older = plates[:SEND_MOST], len(plates[SEND_MOST:])
        if key: self.checking(key, checking_text(printer_for(plate_at(newest))), studio_pid(newest))
        def work():
            seen, out, unread, failed, offer = {}, [], [], {}, []
            for path in paths:
                try:
                    with open(path, 'rb') as f: plate = parse_plate(read_head(f))
                except (OSError, ValueError) as e:                       # one plate that cannot be read does not cost the others their check
                    log(f'cannot read the slice {path}: {e.__class__.__name__}: {e}'); unread.append(f'it cannot be read ({e})')
                    if beside: out.append(self.not_read(path, f"the G-code of {plate_words(plate_project(path)) or 'a plate'} cannot be read ({e})"))   # at the dialog it is a plate that was not checked,
                    continue                                                                                                      # and shows as one: silence there means every plate is fine
                if plate is None:
                    unread.append('Bambu Studio is still writing it')
                    if beside: out.append(self.not_read(path, f"Bambu Studio is still writing the G-code of {plate_words(plate_project(path)) or 'a plate'}"))
                    continue
                if not plate['filaments']: continue
                title, model = project_title(path), plate['printer_model']
                offer.append((title, plate_number(path), dict(plate, made=written(path))))
                # A check that fails is tried once more: one reading that timed out once dropped the plate being sent. A
                # printer that gave no reading either time is not asked again for each plate (30 plates, 10 s a try):
                # its other plates get that answer.
                res = dict(failed[model], plate=plate, time=plate['time']) if model in failed else evaluate(plate, self.cfg, title, seen=seen)
                if res['error'] and not res.get('quiet') and model not in failed:
                    res = evaluate(plate, self.cfg, title, seen=seen)
                    if res['error'] and not seen: failed[model] = res
                name_plate(res, path)
                if not res['error']: res['ignored'] = self.ignored(res)
                out.append(res)
            if beside and offer and not unread and not older:                    # every plate that can go was read: kept, to tell apart the slices a job fits alike
                try: guard_ledger.note_send(offer)
                except Exception as e: log(f'the plates that could go at "Send print job" could not be kept ({e.__class__.__name__}: {e})')
            elif beside: guard_ledger.sends_unknown()                            # one of those not read may be the one that is sent
            return (max(out, key=self.rank) if out else None), unread, out        # the newest of those that most ask to be seen
        def then(found):
            res, unread, out = found
            try:
                for r in out:                                                     # what waited of these plates is as old as their last slice: this is their answer now
                    if plate_key(r) in self.held: self.hold(r)
                if res is not None and older:
                    res['unchecked'] = older; log(f"{res['title']}: {len(plates)} sliced plates, of which the {older} sliced first were not checked when \"Send print job\" opened")
                if beside and not guard_ui.visible(beside):                       # the dialog has closed meanwhile, as after a quick click on Send:
                    if res is not None and self.rank(res)[0]: self.deliver(res)   # a warning found is still one, and shows as after a slice
                elif res is not None and self.deliver(res, full=not beside, beside=beside): pass
                elif res is not None and older and not self.standing_warning():   # nothing to warn of among those checked, and no warning standing: the rest still has to be said
                    self.say('Not every plate was checked', [
                        (None, f"{res['title']} has {len(plates)} sliced plates. The {SEND_MOST} sliced last were checked now, with nothing to warn of; "
                               f"the {older} sliced before them {'were' if older != 1 else 'was'} not checked."),
                        (None, 'Slice a plate again to have it checked.')], 'warn', studio_pid(newest), beside)
                elif res is None and unread and not beside:                       # asked for from the icon: an answer, not a line that goes
                    self.say('Filament could not be checked', [(False, f'The newest slice ({project_title(newest)}): {unread[0]}.'),
                                                               (None, 'Slice it again, or check again in a moment. The log has the file.')], 'danger', studio_pid(newest))
            finally:
                self.checked(key)
                for r in out: log(('at "Send print job": ' if beside else 'checked on request: ') + report_text(r).replace('\n', ' | '))
        self.later(work, then, lambda: self.checked(key))

    def checking(self, key, text, pid=None, asked=True):
        """Says at once that a check someone waits for is under way, in a line the answer replaces. key: what started
        it. asked: the user asked for it, and its answer is a full card; otherwise (a new slice) the line is held while
        Bambu Studio is minimised, and a full card that stands is left alone, since the answer may leave it standing."""
        shown = self.busy.get(key, (None,))[0]
        if shown is not None and self.card.win is shown and self.card.is_open(): return
        if not asked and self.card.is_open() and not self.card.one_line: self.busy[key] = (None, text); return
        self.busy[key] = (self.card.line(text, pid=pid, hold=not asked), text)

    def checked(self, key):
        """The check key started has ended: its line goes, unless an answer has taken its place."""
        shown = self.busy.pop(key, (None,))[0]
        if shown is not None and self.card.win is shown and self.card.is_open(): self.card.close()

    def greet(self):
        """Once in a run of the guard, the first time Bambu Studio runs: a line saying that the guard is running, which
        goes by itself (held, like every such line, while Bambu Studio is minimised). Not when one line for "enough" is
        turned off: quiet was asked for. greeted is set from the start when setup started the guard: its card says so."""
        import guard_ui
        pid = None if self.greeted and self.informed else next(iter(guard_ui.studio_windows()), None)
        if pid is None: return
        if not self.informed:                                                    # an update is said also by a guard that has no start line to say
            self.informed = True
            import guard_update
            text = guard_update.news()
            if text: self.greeted = True; self.card.line(text, 'ok', self.cfg['ok_seconds'] or DEFAULTS['ok_seconds'], pid, hold=True); return
        if self.greeted: return
        self.greeted = True
        if self.cfg['ok_seconds'] and not self.card.is_open():
            self.card.line(f'Bambu Filament Guard {VERSION} is watching for sliced plates', 'ok', self.cfg['ok_seconds'], pid, hold=True)

    def forget_learned(self, sure=False):
        """From the icon's menu. It asks first, on a card, and forgets when "Forget" is chosen there (sure): one slip of the
        mouse beside Quit once emptied what a spool run dry and weeks of prints had taught. The card that confirms says
        where guard_learn.forget has kept the history as it was."""
        import guard_learn
        if not sure:
            self.say('Forget what was learned?', [
                (None, 'What the guard learned of every tray, from the prints it followed, is set aside, and it starts again from nothing.'),
                (None, 'Until it has learned again, a tray whose reading runs high is counted as it reads.')],
                buttons=[('Forget', lambda: self.forget_learned(True)), ('Keep', self.card.close)])
            return
        aside = guard_learn.path() + '.forgotten'
        try: kept = aside in guard_learn.forget()
        except OSError as e:
            log(f'what was learned could not be forgotten: {e.__class__.__name__}: {e}')
            self.say('What was learned could not be forgotten',
                     [(False, f'Its file could not be written ({e.__class__.__name__}): nothing was changed. Try again in a moment.')], 'danger'); return
        self.say('What was learned is forgotten', [(None, 'The guard learns again from the next prints it follows.')]
                 + ([(None, f'What it had learned is kept as {aside}: one copy, until something is forgotten again.')] if kept else []))

    def check_last(self):
        """The icon's click: the plate the icon names (on_icon) is checked again, and the fresh answer shows. The answer
        as it was is not shown again: hours old, after a print that had taken 120 g, its card read "Enough", "as the
        printer reports them now". A click while the check runs says so again and starts no second one; with no answer
        yet, the newest slice is checked."""
        res = self.on_icon()
        if not res or not res.get('plate'): self.check_newest(); return
        if 'icon' in self.busy: self.checking('icon', self.busy['icon'][1]); return
        self.checking('icon', checking_text(printer_for(res['plate'])), res.get('pid'))
        def then(new):
            try: self.deliver(new, full=True)
            finally: self.checked('icon'); log('checked again: ' + report_text(new).replace('\n', ' | '))
        self.later(lambda: self.again(res), then, lambda: self.checked('icon'))

    def run_selftest(self):
        def then(lines):
            bad = any(mark is False for mark, _ in lines)
            self.say('Self-test found a problem' if bad else 'Self-test: the guard works', lines, 'danger' if bad else 'ok')
        self.later(lambda: selftest(self.cfg), then)

    def keep(self, key, value):
        """Puts a setting in force and writes config.json. OSError when that cannot be written: the setting is in force all
        the same, until the guard stops."""
        self.cfg[key] = value; save_config(self.cfg, key); log(f'setting {key} = {value}')

    def set_option(self, key, value):
        """A setting changed from the icon's menu. With config.json not writable (the guard's folder read-only, the file
        held elsewhere) it raised out of the menu: a line in the log, and nothing to say that the next start forgets it.
        Nothing is raised; the log and a card say that it was not kept."""
        try:
            self.keep(key, value); self.note_updates(key, None)
            if key == 'auto_update': self.updates_kept(value)
        except SettingsUnreadable as e:                       # written by hand since the guard started, and not JSON: left as it is
            holds = self.updates_unkept(key, value)
            log(f"setting {key} = {value}: not kept, {e}: {holds or 'in force until the guard stops'}")
            self.say('This setting was not kept', [*([(False, holds)] if holds else []), (False, f'{e}.'),
                                                   (None, ('' if holds else 'The setting is in force until the guard stops. ') + f'To keep it, put the file right and change the setting again: {CONFIG}')], 'warn')
        except OSError as e:
            holds = self.updates_unkept(key, value)
            log(f"setting {key} = {value}: not kept, config.json could not be written ({e.__class__.__name__}): {holds or 'in force until the guard stops'}")
            self.say('This setting was not kept', [*([(False, holds)] if holds else []), (False, f'config.json could not be written ({e.__class__.__name__}): is it read-only, or held by another program?'),
                                                   *([] if holds else [(None, 'The setting is in force until the guard stops; at its next start it is as config.json has it.')])], 'warn')
        if self.tray: self.tray.refresh()

    def note_updates(self, key, value):
        """Updates turned off where config.json cannot be written are off all the same: the listener, another process that reads
        that file alone, goes by this note. value None: config.json has it, and the note goes. True when update.json is as
        value asks."""
        if key != 'auto_update': return
        import guard_update
        off = True if value is False else None
        try: guard_update.keep(off=off); return True         # not by kept(): a held file reads there as one without the note
        except Exception as e: log(f"the note in update.json that updates are off could not be {'written' if off else 'removed'} ({e.__class__.__name__}: {e})")

    def updates_kept(self, value):
        """config.json has "auto_update" as chosen, and the listener also goes by the note in update.json, which may not have
        gone: the menu's tick is set to what holds, and a card says where that is not what was chosen."""
        import guard_update
        on = self.cfg['auto_update'] = guard_update.wanted()
        if on == value: return
        log('updates stay off: config.json has them on, and the guard does not read them as on')
        self.say('Updates stay off', [(False, 'The guard cannot read update.json or config.json, or could not remove its note in update.json that they are off.'),
                                      (None, 'Is one of them read-only, or held by another program? Tick "Install updates automatically" again in a moment.')], 'warn')

    def updates_unkept(self, key, value):
        """For "auto_update" that config.json did not take: what holds now, which is not "the setting, until the guard stops"
        (the listener reads the file and the note, not this guard's settings); '' for every other setting. The menu's tick
        is set to what holds."""
        if key != 'auto_update': return ''
        import guard_update
        noted = self.note_updates(key, value)
        on = self.cfg[key] = guard_update.wanted()
        if value is False:
            try: held, why = config_held()
            except OSError as e: held, why = {}, str(e)
            if not on and (noted or (not why and held.get('auto_update', True) is not True)): return 'Updates are off all the same, and stay off until you turn them on here.'
            if not on and why: return 'Updates are off only while config.json cannot be read: that they are to be off could not be written.'
            self.cfg[key] = True                             # on, or off only while another program holds update.json
            return 'Updates stay on: that they are to be off could not be written anywhere. Quit the guard and run "stop" to keep it off the internet.'
        return 'Updates are on.' if on else 'Updates stay off: that they are to be on could not be written.'

    def toggle_warning(self, status):
        on = [s for s in self.popup_on() if s in SEVERITY and s != 'OK']     # a name that is no result is not written back: config.json would not be taken with it
        self.set_option('popup_on', [s for s in on if s != status] if status in on else on + [status])

    def toggle_autostart(self):
        """The menu's "Start automatically". There is one Startup shortcut, and it may be another copy's (a newer one,
        installed from another folder): removed from here, that copy no longer started with Windows. As for uninstall,
        only a shortcut that points into this folder is removed; another is left alone, and a card says so."""
        starts = autostart()
        if starts is None or (starts is True and switched_off()):               # asked for here, so Windows' own switch goes on too
            make_shortcut()
            if switched_off(): approval(bytes([2] + [0] * 11))
            with contextlib.suppress(FileNotFoundError): os.remove(os.path.join(STATE_DIR, 'stop-listening'))
            start(start_line=False)
            if listening():                                                      # unticked a moment ago, it may have read that and be ending
                threading.Thread(target=lambda: (time.sleep(2 * LISTEN_EVERY), start(start_line=False)), daemon=True).start()
        elif starts is True:                                                     # the listener goes too, else the guard still came with Bambu Studio until the next logon
            os.remove(STARTUP_LNK)
            if listening(): open(os.path.join(STATE_DIR, 'stop-listening'), 'w').close()
        else: self.card.note('The Startup shortcut was left alone', [(None, 'Where it points could not be read, so it was not removed.')] if not starts else [
            (None, f"It starts another copy of the guard, in {starts}: that copy's own menu, or its Uninstall.cmd, removes it."),
            (None, 'To have this copy start with Windows in its place, install it: Install.cmd in its folder, or "install".')])
        if self.tray: self.tray.refresh()

    def toggle_pause(self):
        self.paused = not self.paused; log('checks paused' if self.paused else 'checks resumed'); self.show_icon()

    def open_log(self):
        os.startfile(os.path.join(STATE_DIR, 'guard.log'))

    def quit(self):
        self.stopping.set()

    # -- the two loops
    def take_slice(self, path, plate):
        """A newly sliced plate: checked and handed to the Tk thread, then remembered with its per-layer profile, read
        from the same file. The check comes first: the card does not wait for the profile, and a re-slice of the plate
        that is printing would otherwise replace the slice, and the profile, that the running print is counted from."""
        title, plate_no, profile, waiting = project_title(path), plate_number(path), None, False
        named = plate_project(path); words = plate_words(dict(named, plate=plate))
        if self.blind: self.blind = None; self.todo.put(self.show_icon)          # a slice that reads: slices are being checked again
        try:
            if not self.paused and plate['filaments']:
                printer = printer_for(plate)
                if printer and self.cfg['ok_seconds']:                          # no line for a check that ends in silence (a printer not on this LAN), nor for a quiet guard
                    waiting = True; self.todo.put(lambda: self.checking('slice', checking_text(printer), studio_pid(path), asked=False))
                res = name_plate(evaluate(plate, self.cfg, title), path)
                self.todo.put(lambda: self.deliver(res))
                log(report_text(res).replace('\n', ' | '))
        finally:                                                                 # the slice is remembered whatever became of the check: guard_ledger counts from it
            if waiting: self.todo.put(lambda: self.checked('slice'))
            if plate['filaments']:
                try:
                    why = []
                    with open(path, 'rb') as f: profile = layer_profile(f, plate, why)
                    if profile is None: log(f"{title}, {words or 'a plate'}: no per-layer profile ({'; '.join(why)}): a print of it is not counted while it runs")
                except Exception as e:                                           # the profile is extra: whatever happens to the file, the slice is remembered
                    log(f'{title}, {words or "a plate"}: no per-layer profile ({e.__class__.__name__}: {e}): a print of it is not counted while it runs')
            remember_slice(title, plate_no, plate, profile, named, made=written(path) or None)

    def poll_seconds(self):
        """The watcher's pause between two looks: poll_seconds, or the default when that is no positive number ("2" ended
        the watcher after its first round, null made it wait for ever)."""
        s = self.cfg.get('poll_seconds')
        return min(s, threading.TIMEOUT_MAX) if isinstance(s, (int, float)) and not isinstance(s, bool) and s > 0 else DEFAULTS['poll_seconds']

    def watch_slices(self):
        """The watcher's own thread: every newly sliced plate is read, checked and handed to the Tk thread. Nothing that
        happens in a round ends it, its pause included: without this thread no slice is checked and the stop flag is
        never seen, while the icon stays. It notes itself as `watcher`, and pump starts another should it end all the same."""
        self.watcher = threading.current_thread()
        watcher, stop_flag, told, looked = None, os.path.join(STATE_DIR, 'stop'), set(), False
        while not self.stopping.is_set():
            try:
                try:
                    if os.path.exists(stop_flag): self.stopping.set(); break
                    watcher = watcher or Watcher()
                    if not looked: looked = True; self.catch_up(watcher)
                    for path, plate in watcher.new_plates():
                        if os.path.exists(stop_flag): self.stopping.set(); break  # between plates too: "slice all" is a check of seconds for each, and a stop waits 10 s
                        try: self.take_slice(path, plate)
                        except Exception as e: log(f'error: {e.__class__.__name__}: {e}')   # one plate that fails does not cost the others of this round their check
                    for path, why in watcher.problems:
                        version = studio_version(); log(f'cannot read the slice {path} of Bambu Studio {version}: {why}')
                        lines = None if version in told else [(False, f'Bambu Studio {version} wrote a slice the guard cannot read: {why}.'),
                                                              (None, 'Its prints are not checked until the guard is updated. The log has the file.')]
                        told.add(version)                                        # the card once for each Bambu Studio version; the log and the icon every time
                        self.todo.put(lambda lines=lines, pid=studio_pid(path): self.not_checking(lines, pid))
                    watcher.problems.clear()
                finally: self.stopping.wait(self.poll_seconds())                 # after a round that failed too (no loop without a pause); at once when stopping
            except Exception as e:                                               # the watcher outlives any one bad file or network hiccup
                log(f'error: {e.__class__.__name__}: {e}')

    def look_at_printers(self):
        """Asks each printer what it prints, once, when the guard starts: on a thread of its own, as a printer that is off
        takes seconds. Started before anything can find Bambu Studio gone: the guard stays until it has ended."""
        import guard_ledger
        self.looking = threading.Thread(target=guard_ledger.look_at_printers, args=(self.cfg,), daemon=True); self.looking.start()

    def catch_up(self, watcher):
        """What happened before this guard started, once, on the watcher's thread: the plates the open Bambu Studio copies
        have sliced are remembered with the time each was made, without a card. A plate sliced before the guard started and sent after it would else be counted by an earlier slice."""
        import guard_ui, guard_ledger
        try: open_now = set(guard_ui.studio_windows())
        except Exception: open_now = set()
        for path in sorted((p for p in watcher.done if studio_pid(p) in open_now), key=written)[-SEND_MOST:]:
            if self.stopping.is_set(): return
            try:
                plate = plate_at(path)
                if not plate or not plate['filaments']: continue
                title, number = project_title(path), plate_number(path)
                needs = {'title': title, 'layers': plate.get('layers'), 'filaments': plate['filaments']}
                if any(s['title'] == title and s.get('plate') == number and s.get('profile') and guard_ledger.alike(s, needs) for s in load_state().get('slices', [])): continue
                with open(path, 'rb') as f: profile = layer_profile(f, plate)
                remember_slice(title, number, plate, profile, plate_project(path), made=written(path))
            except Exception as e: log(f'{path}: sliced before the guard started, and not remembered: {e.__class__.__name__}: {e}')

    def look_around(self):
        """Every 0.4 s on the Tk thread: has "Send print job" opened? Is Bambu Studio running (then the icon shows; and
        the guard goes when it has closed)? Does a printer with entered amounts need following?"""
        import guard_ui, guard_ledger
        dialogs = guard_ui.send_dialogs()
        for handle, pid in dialogs.items():
            if handle in self.sending: continue
            if self.cfg['at_send'] and not self.paused: self.check_newest(pid, beside=handle)
            else: guard_ledger.sends_unknown()
        self.sending = set(dialogs)
        if self.ticks % 5 == 0:
            is_open = bool(guard_ui.studio_windows())
            if self.tray: self.tray.visible(is_open)
            self.go_with_studio(is_open)
        if self.ticks % 5 == 0: self.greet()
        if self.ticks % 25 == 1: self.follow()

    def follow(self):
        """Starts a follower for each printer that is to be followed (guard_ledger.followed) and has none."""
        import guard_ledger
        for serial in guard_ledger.followed(self.cfg):
            if serial not in self.jobs or not self.jobs[serial].is_alive():
                self.jobs[serial] = guard_ledger.JobWatch(serial, self.cfg); self.jobs[serial].start()

    def go_with_studio(self, is_open):
        """Ends the guard when Bambu Studio has closed: CLOSE_AFTER seconds later, so that one started again at once keeps
        its guard, and not before a print that is followed has been recorded (JobWatch.at_work). Only where the listener
        runs, or ran when this guard began: without it nothing would start the guard again with Bambu Studio."""
        if is_open: self.away = None; return
        self.listened = self.listened or listening()
        if not self.listened: return
        now = time.monotonic(); self.away = self.away or now
        if now - self.away < CLOSE_AFTER: return
        if self.looking and self.looking.is_alive(): return                      # what the printers print is not known yet
        self.follow()                                                            # a print the start-up look has just found has no follower yet
        if any(job.at_work() for job in self.jobs.values()):
            if 'at work' not in self.told: self.told.add('at work'); log('Bambu Studio has closed: the guard goes when the print it follows is over')
            return
        log('Bambu Studio has closed'); self.closed = True; self.stopping.set()

    def pump(self):
        if self.stopping.is_set(): self.root.quit(); return
        try:
            self.ticks += 1
            while True:
                try: job = self.todo.get_nowait()
                except queue.Empty: break
                try: job()
                except Exception as e: log(f'error: {e.__class__.__name__}: {e}')    # one failing request does not end the guard
            for step in (self.card.follow, self.show_held, self.look_around if self.standing else None):
                try: step and step()
                except Exception as e:                                           # nor does one failing step stop the other; said once a minute at most
                    if self.ticks % 150 == 1: log(f'error: {e.__class__.__name__}: {e}')
            if self.watcher and not self.watcher.is_alive() and self.ticks % 25 == 0:   # looked at every 10 s: a watcher that ended is one that is started again
                log('the watcher had ended: started again'); self.watcher = threading.Thread(target=self.watch_slices, daemon=True); self.watcher.start()
        finally: self.root.after(400, self.pump)                                 # whatever happened above: without the next round there is no card, no menu and no Quit

    def loop(self):
        try: self.root.after(400, self.pump); self.root.mainloop()
        finally:                                              # whatever ended the loop: the icon's thread is no daemon, and left running it kept a dead guard looking alive
            if self.tray: self.tray.stop()
            if 'guard_nozzle' in sys.modules: sys.modules['guard_nozzle'].stop()     # a comparison under way: its slicer would run on without the guard
            if 'guard_reader' in sys.modules: sys.modules['guard_reader'].finish()   # a tag under the pages of a write: ended here it would be cut short
            for job in self.jobs.values(): job.stopped.set()


def sole_guard(name=MUTEX):
    """The named mutex that makes this process the one running guard (or, by another name, the one setup at work): its
    handle, or None when another process holds it (0 when Windows made none: the guard runs all the same)."""
    k32 = ctypes.WinDLL('kernel32', use_last_error=True); k32.CreateMutexW.restype = ctypes.c_void_p
    handle = k32.CreateMutexW(None, False, name)
    if ctypes.get_last_error() != 183: return handle or 0
    let_go(handle)                                                               # ERROR_ALREADY_EXISTS: one guard is enough. Kept open, this handle would hold the name when the other has gone
    return None

def let_go(handle):
    """Gives back a mutex sole_guard made: the name is free for the next process as soon as no handle to it is open."""
    if handle: ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(handle))

def watch(start_line=True):
    handle = guard = None
    try:
        handle = sole_guard()
        if handle is None: return 0
        import guard_ui
        os.makedirs(STATE_DIR, exist_ok=True)
        stop_flag = os.path.join(STATE_DIR, 'stop')
        if os.path.exists(stop_flag):
            if listening() or os.path.getmtime(stop_flag) > BEGAN: return 0      # it is for this guard too, asked while it was starting
            os.remove(stop_flag)
        note_folder(); renew_shortcut()
        update_state(lambda st: st.__setitem__('since', time.time()))            # from now on the guard sees what is sliced and what the printers start
        import guard_update
        cfg = load_config(); cfg['auto_update'] = guard_update.wanted()          # the menu's tick says what the listener does, also where it was turned off in update.json alone
        guard = Guard(cfg, guard_ui.make_root()); guard.greeted = not start_line
        note = settings_note(guard.cfg)
        if note: guard.todo.put(lambda: guard.card.note(*note))                  # the guard runs on defaults the user did not choose: said at once, not only in the log
        log(f'watching for sliced plates (pid {os.getpid()}, guard {VERSION}, Bambu Studio {studio_version() or "not found"})')
        guard.look_at_printers()
        threading.Thread(target=guard.watch_slices, daemon=True).start()
        guard.loop()
        log('stopped')
        with contextlib.suppress(OSError): update_state(lambda st: st.__setitem__('until', time.time()))   # a job first seen by a command after this was not seen to start
        return 0
    except Exception as e:                   # pythonw has no console: without this line, a guard that Tk, the icon or a file ended at its start left no trace
        at = traceback.extract_tb(e.__traceback__)[-1]
        log(f'the guard has stopped on an error: {e.__class__.__name__}: {e} ({os.path.basename(at.filename)}, line {at.lineno})')
        return 1
    finally:
        let_go(handle)
        # The listener saw Bambu Studio open again while this guard still held its mutex, and started none.
        if handle is not None and guard and guard.closed and studio_open(): start_guard(start_line=False)

def note_folder():
    """Notes this process and the folder it runs from, for uninstall (guard_folder)."""
    with open(os.path.join(STATE_DIR, 'guard.pid'), 'w', encoding='utf-8') as f: f.write(f'{os.getpid()}\n{HERE}\n')

def renew_shortcut():
    """A shortcut of this copy made before 1.5.0 starts the guard itself, which then neither closes with Bambu Studio nor
    updates itself: it is made to start the listener, and that is started. For files updated without `install`."""
    try:
        if not listening() and autostart() is True and shell_link(STARTUP_LNK)[1].split()[-1:] == ['watch']: make_shortcut(); start(start_line=False)
    except (OSError, ValueError, AttributeError) as e: log(f'the Startup shortcut could not be renewed: {e.__class__.__name__}: {e}')

def studio_open():
    import guard_ui
    return bool(guard_ui.studio_windows())

def listen(start_line=True):
    """What the Startup shortcut runs: waits for Bambu Studio, and starts the guard when it opens. The guard ends by itself
    when Bambu Studio closes (Guard.go_with_studio). It is started on the change from closed to open, not whenever none
    runs: a guard that was quit from its menu stays away until Bambu Studio is next opened. start_line: the first guard
    says that it runs. While Bambu Studio is closed, the listener also sees to updates (guard_update)."""
    handle = sole_guard(LISTENER)
    if handle is None: return 0
    flags = [os.path.join(STATE_DIR, name) for name in ('stop', 'stop-listening')]
    was_open, said, updater = False, set(), None
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
        for flag in flags:
            with contextlib.suppress(FileNotFoundError): os.remove(flag)
        note_folder(); log(f'waiting for Bambu Studio (pid {os.getpid()}, guard {VERSION})')
        while not any(map(os.path.exists, flags)):
            try:
                now_open = studio_open()
                if now_open and not was_open: start_guard(start_line); start_line = False
                was_open = now_open
                if updater is None:
                    import guard_update
                    updater = guard_update.Updater()
                updater.look(idle=not now_open and not guard_runs())
            except Exception as e:                                               # said once each: a listener that ended would leave no guard until the next logon
                what = f'{e.__class__.__name__}: {e}'
                if what not in said: said.add(what); log(f'the listener goes on after an error: {what}')
            time.sleep(LISTEN_EVERY)
        with contextlib.suppress(FileNotFoundError): os.remove(flags[1])
        log('no longer waiting for Bambu Studio')
        return 0
    finally: let_go(handle)

def guard_folder():
    """The folder the running guard was started from, which watch() notes under its process id in guard.pid; '' when
    that is not known (no such file, or one of a guard up to 1.4.0, which noted its process id alone)."""
    try:
        with open(os.path.join(STATE_DIR, 'guard.pid'), encoding='utf-8') as f: return (f.read().splitlines() + ['', ''])[1].strip()
    except (OSError, ValueError): return ''

def here(folder):
    """Is `folder` the one this guard's script is in, as Windows tells folders apart?"""
    return bool(folder) and os.path.normcase(os.path.abspath(folder)) == os.path.normcase(HERE)

def autostart():
    """Which copy of the guard the Startup shortcut starts: None when there is no shortcut, True when this one, else the
    folder of the other (an update unzipped beside this one and installed, or this one never installed), '' when
    where it points cannot be read. That a shortcut exists says nothing of this copy."""
    if not os.path.exists(STARTUP_LNK): return None
    points = shortcut_folder()
    return True if here(points) else points

_STARTS = [None, False]                                   # the Startup shortcut's file as it was when last read, and whether it starts this copy

def starts_here():
    """Does the Startup shortcut start this copy? For the tick at "Start automatically" in the icon's menu, which stood
    for any shortcut, another copy's too. The menu asks at every change of the icon, on the guard's own thread, so
    the shortcut is read again only when its file has changed."""
    try: st = os.stat(STARTUP_LNK)
    except OSError: return False
    mark = (STARTUP_LNK, st.st_mtime_ns, st.st_size)
    if _STARTS[0] != mark: _STARTS[:] = [mark, autostart() is True]
    return _STARTS[1] and not switched_off()

APPROVED = r'Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\StartupFolder'

def approval(new=None):
    """Windows' own switch for the Startup shortcut (Task Manager, Startup apps): its value in the registry, None where there
    is none. new: writes that value."""
    try:
        import winreg
        name = os.path.basename(STARTUP_LNK)
        if new is not None:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, APPROVED) as key: winreg.SetValueEx(key, name, 0, winreg.REG_BINARY, new)
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, APPROVED) as key: return winreg.QueryValueEx(key, name)[0]
    except (OSError, ImportError): return None

def switched_off():
    """Has the user switched the shortcut off in Windows? It is then there, and Windows does not start it: from 2026-12-23
    the guard did not run, and "status" said that it starts automatically. The first byte is even for on, odd for off."""
    value = approval()
    return bool(value) and value[0] % 2 == 1

SWITCHED_OFF = 'It will not start with Windows: it is switched off in Task Manager, Startup apps. Switch it on there, or tick "Start automatically" in the icon\'s menu.'

def held_by_one(name):
    h = ctypes.windll.kernel32.OpenMutexW(0x00100000, False, name)                 # SYNCHRONIZE
    if h: ctypes.windll.kernel32.CloseHandle(h)
    return bool(h)

def guard_runs():
    """Does the guard itself run: the one that checks and counts, while Bambu Studio is open?"""
    return held_by_one(MUTEX)

def listening():
    """Does the listener run, which starts the guard with Bambu Studio?"""
    return held_by_one(LISTENER)

def is_running():
    """Is there anything of the guard to stop: the guard or its listener?"""
    return guard_runs() or listening()

def let_update_end():
    """Waits for an update under way, two minutes at most. It stops and starts the listener and moves the shortcut itself: asked
    in the middle of it, "stop" found nothing to stop, and then one came."""
    for _ in range(480):
        if not held_by_one(UPDATING): return
        time.sleep(0.25)

def stop(wait=10.0, update=True):
    """Asks the running guard and its listener to stop and waits for both to go: 'not running', 'stopped', or 'still running' after `wait`
    seconds. It is asked by the stop flag, which its watcher looks for between plates: a guard in the middle of a check
    (some 13 s for a printer that is off, and "slice all" brings several) goes when that ends, and the flag stands."""
    if update: let_update_end()
    if not is_running(): return 'not running'
    open(os.path.join(STATE_DIR, 'stop'), 'w').close()
    for _ in range(int(wait * 4)):
        if not is_running(): return 'stopped'
        time.sleep(0.25)
    return 'still running' if is_running() else 'stopped'

STOP_WORDS = {'not running': 'was not running', 'stopped': 'stopped', 'still running': 'still running: it stops when its current check ends'}


# ---------------------------------------------------------------- self-test

def selftest(cfg):
    """[(True = works, False = does not, None = cannot be told now, text)]: can the guard read this Bambu Studio and
    reach its printers? Run it after a Bambu Studio update. It fails when no known printer answered. Whatever it meets,
    it ends in lines: from the icon it runs without a console, and an error it let through showed nothing at all."""
    out = [(False, line) for line in cfg.get('_wrong') or []]
    try: selftest_lines(cfg, out)
    except Exception as e:
        log(f'self-test: {e.__class__.__name__}: {e}'); out.append((False, f'The self-test could not finish ({e.__class__.__name__}: {e})'))
    return out

def selftest_lines(cfg, out):
    import guard_ui, guard_ledger
    try: conf = bs_conf()
    except (OSError, ValueError) as e:
        out.append((False, f"Bambu Studio's configuration cannot be read ({e.__class__.__name__}): is Bambu Studio installed for this Windows user?")); return
    version = str(conf.get('app', {}).get('version', '?'))
    out.append((True, f'Bambu Studio {version}: its configuration is readable'))
    verified, newest = load_state().get('verified') or {}, newest_gcode()
    if newest:
        try:
            with open(newest, 'rb') as f: plate = parse_plate(read_head(f))
            if plate: out.append((True, f"Newest slice ({project_title(newest)}): {len(plate['filaments'])} filament(s), {sum(f['grams'] or 0 for f in plate['filaments']):.0f} g"))
            else: out.append((None, 'Newest slice: Bambu Studio is still writing it'))
        except (OSError, ValueError) as e: out.append((False, f'Newest slice cannot be read: {e}'))
    elif verified.get('version') == version:
        out.append((True, f"Slices of this version have been read, last on {time.strftime('%d %b %Y', time.localtime(verified['at']))}"))
    else: out.append((None, 'No slice of this Bambu Studio version has been read yet: slice any plate to test it'))
    printers, answered = known_printers(conf), 0
    if not printers: out.append((False, 'Bambu Studio holds no LAN access code for a printer: open the printer once on its Device tab'))
    for p in printers:
        if p['model'] == UNKNOWN_MODEL:
            out.append((False, f"The printer …{p['serial'][-4:]}: the guard cannot tell which model it is (Bambu Studio's list of printers does not name its serial number): "
                               'plates sliced for it are not checked')); continue
        try:
            ip = printer_ip(p['serial'], cfg)
            if not ip: raise PrinterError(f'it is {NOT_ANNOUNCED}')
            status = read_status(ip, p['serial'], conf['access_code'][p['serial']])
            if not can_judge(status): raise PrinterError('it did not report its spools')
            trays, _ = trays_of(status); guard_ledger.apply(trays, p['serial'], has_spools(status))
            out.append((True, f"{p['name']}: {len(trays)} spool(s), {sum(t['grams'] is not None for t in trays)} with a known amount")); answered += 1
        except PrinterError as e: out.append((False if 'refused the access code' in str(e) else None, f"{p['name']}: {e}"))
        except Exception as e: out.append((False, f"{p['name']}: {e.__class__.__name__}: {e}"))     # one printer's error does not cost the others their line
    if printers and not answered: out.append((False, 'No known printer answered: a plate cannot be checked until one does'))
    import guard_learn
    history = guard_learn.load()
    jobs = [j for trays in history.values() for h in trays.values() for j in h.get('jobs', [])]
    out.append((True if cfg.get('learn') else None, f"Learning from prints is {'on' if cfg.get('learn') else 'off'}: {len(jobs)} tray record(s) of past prints, "
                f"{sum(1 for j in jobs if j.get('sound'))} sound (\"learned\" says more)"))
    out.append((True, 'Bambu Studio is running: the card shows in its window') if guard_ui.studio_windows() else (None, 'Bambu Studio is not running: the card shows when it is'))
    out.append((True, 'The guard is running') if guard_runs() else (True, 'The guard waits for Bambu Studio to open') if is_running() else (False, 'The guard is not running: "install" starts it'))
    import guard_update
    out.append(guard_update.words())
    starts = autostart()
    out.append((None, 'It does not start automatically') if starts is None else (None, SWITCHED_OFF) if starts is True and switched_off() else (True, 'It starts automatically') if starts is True
               else (None, f'It starts another copy, in {starts}' if starts else 'A Startup shortcut is there, but where it points cannot be read'))


# ---------------------------------------------------------------- installing

def pythonw():
    exe = os.path.join(os.path.dirname(sys.executable), 'pythonw.exe')
    return exe if os.path.exists(exe) else sys.executable

def own_command(*args):
    """The command line that runs this guard without a console: pythonw (the one beside the running Python) and this script."""
    return [pythonw(), os.path.abspath(__file__), *args]

def spawn(cmd, folder):
    return subprocess.Popen(cmd, cwd=folder, close_fds=True, creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)

def start(start_line=True):
    """Starts the listener, which starts the guard as soon as Bambu Studio is open."""
    if not listening(): spawn(own_command('listen', *([] if start_line else ['--no-start-line'])), HERE)

def start_guard(start_line=True):
    if not guard_runs(): spawn(own_command('watch', *([] if start_line else ['--no-start-line'])), HERE)

def shell_link(lnk, make=None):
    """Makes a shortcut file (make: the program, its arguments, the folder it starts in, a description) or reads one,
    through Windows' own IShellLinkW, and returns (program, arguments, folder) as the file holds them. The guard asked
    PowerShell's WScript.Shell for this until 1.5.0, which writes a shortcut in the ANSI code page: a guard unzipped
    into "Łódź" on an English Windows got a shortcut into "Lódz", a folder that is not there, and did not start with
    Windows. It also cost a PowerShell start at every install and status, and failed where a policy blocks PowerShell.
    Raises OSError when Windows refuses, or this is not Windows."""
    if not hasattr(ctypes, 'OleDLL'): raise OSError('a shortcut is made and read by Windows')
    ole, void, text = ctypes.OleDLL('ole32'), ctypes.c_void_p, ctypes.c_wchar_p
    def guid(name): g = (ctypes.c_byte * 16)(); ole.CLSIDFromString(text(name), g); return g
    def method(obj, n, *types, gives=ctypes.HRESULT):                        # the n-th entry of a COM object's table of methods
        return ctypes.WINFUNCTYPE(gives, void, *types)(ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(void)))[0][n])
    started = ctypes.windll.ole32.CoInitialize(None) in (0, 1)              # any other answer: this thread has COM in its own way, which serves
    link, file = void(), void()
    try:
        ole.CoCreateInstance(guid('{00021401-0000-0000-C000-000000000046}'), None, 1, guid('{000214F9-0000-0000-C000-000000000046}'), ctypes.byref(link))
        method(link, 0, void, ctypes.POINTER(void))(link, guid('{0000010B-0000-0000-C000-000000000046}'), ctypes.byref(file))   # its IPersistFile
        if make:
            for n, value in zip((20, 11, 9, 7), make): method(link, n, text)(link, value)   # SetPath, SetArguments, SetWorkingDirectory, SetDescription
            method(file, 6, text, ctypes.c_int)(file, lnk, 1)                # Save
        else: method(file, 5, text, ctypes.c_uint32)(file, lnk, 0)           # Load
        got = [ctypes.create_unicode_buffer(4096) for _ in range(3)]
        for how in (4, 0):                                                   # GetPath: as it was written (SLGP_RAWPATH), else as Windows finds it
            if not got[0].value: method(link, 3, text, ctypes.c_int, void, ctypes.c_uint32)(link, got[0], 4096, None, how)
        method(link, 10, text, ctypes.c_int)(link, got[1], 4096); method(link, 8, text, ctypes.c_int)(link, got[2], 4096)   # GetArguments, GetWorkingDirectory
        return tuple(b.value for b in got)
    finally:
        for obj in (file, link):
            if obj: method(obj, 2, gives=ctypes.c_ulong)(obj)               # Release
        if started: ctypes.windll.ole32.CoUninitialize()

def shortcut_folder():
    """The folder the Startup shortcut starts a guard from (its working directory: where that guard's script is), or ''
    when there is no shortcut or it cannot be read."""
    if not os.path.exists(STARTUP_LNK): return ''
    try: return shell_link(STARTUP_LNK)[2]
    except (OSError, ValueError, AttributeError): return ''

SHORTCUT_SAYS = 'Warns when the loaded spools do not hold enough filament for a sliced print'

def make_shortcut():
    """The Startup shortcut. It starts the listener, which waits for Bambu Studio and starts the guard with it."""
    cmd = own_command('listen')
    shell_link(STARTUP_LNK, (cmd[0], subprocess.list2cmdline(cmd[1:]), HERE, SHORTCUT_SAYS))

def no_printer_yet():
    """What keeps every plate from being checked however well the guard is installed, as a line for setup's card and for
    `install`: Bambu Studio holds no access code for a printer, or its configuration is not there. None when a printer
    is known, and when that cannot be told (a configuration of another shape: every check then says so on a card)."""
    try: return None if known_printers(bs_conf()) else 'Bambu Studio holds no LAN access code for a printer yet: open the printer once on its Device tab in Bambu Studio. No plate is checked until then.'
    except (OSError, ValueError): return "Bambu Studio's configuration was not found: is Bambu Studio installed for this Windows user? No plate is checked until it holds a LAN access code for a printer."
    except Exception: return None

def install(start_line=True):
    """Makes the guard start automatically, from where it is, and starts it. start_line: the guard says so on a card of
    its own, once Bambu Studio is open; setup, which says it on its card, turns that off. Returns (does the guard it
    started run?, what there is to say besides, as lines of setup's card: [(mark, text)]). The settings of a copy
    installed before, up to 1.4.0 beside its script, are brought over when there are none yet: the shortcut still
    points into that copy's folder, so it is read before it is made to point here. A shortcut that cannot be made
    (Windows refuses it: a Startup folder that cannot be written, a policy) is said and logged, and the guard is
    started all the same: it then runs until Windows is next started. A guard that already runs (it may be an older
    version) is asked to stop and waited for, a minute at most: started while that one still ran, the new one would
    end at once, and the old one go when its check ended, with no guard left. One that does not go is left running,
    and said to be the one that runs."""
    said, before, shortcut = [], shortcut_folder(), ''
    try:
        if before and bring_settings(os.path.join(before, 'config.json')): said.append((True, f'Your settings are kept: config.json was brought over from {before}.'))
    except OSError as e: said.append((False, f'Your settings in {before} could not be brought over ({e.__class__.__name__}): the defaults are in use.'))
    try: make_shortcut(); print('starts automatically:', STARTUP_LNK)
    except OSError as e:
        shortcut = f'the Startup shortcut could not be made ({e.__class__.__name__}: {e})'
        log(shortcut); print(shortcut)
    lacking = no_printer_yet()
    if lacking: print('  ' + lacking)
    else:                                    # a printer is known, or that cannot be told: what goes wrong from here is not a missing Bambu Studio (a state file held elsewhere once read so)
        try:
            cfg = load_config()
            for p in known_printers(bs_conf()):
                ip = printer_ip(p['serial'], cfg, refresh=True)
                print(f"  {p['name']}: " + (ip or 'not announcing itself on this network now (it is looked for again when a plate is sliced)'))
        except Exception as e: print(f'  the printers could not be listed ({e.__class__.__name__}: {e}): the guard looks for them when a plate is sliced')   # the list is for the eye: the guard is started all the same
    was, ours, logfile = guard_folder(), False, os.path.join(STATE_DIR, 'guard.log')
    if stop(60) == 'still running':
        with contextlib.suppress(OSError): os.remove(os.path.join(STATE_DIR, 'stop'))    # it is not replaced, so it is not left to stop later either
        time.sleep(2)                                                            # unless it has just read the flag: then it goes now, and ours is started
    if not is_running():
        time.sleep(0.5); start(start_line)
        for _ in range(60):
            if is_running(): break
            time.sleep(0.25)
        time.sleep(1.5); ours = is_running()                                     # still there after its start: one that Tk or the icon ended at once does not run
        print('watcher running' if ours else f'watcher did NOT start: {logfile} may say why, or run it with "watch" to see')
        if not ours: said.append((False, f'The guard did not start. The log may say why: {logfile}.'))
    else:
        start(start_line)                                                        # its listener may have ended, and the next Bambu Studio is this copy's
        said.append((False, f"The guard that was already running{f' (from {was})' if was else ''} has not stopped, and is still the one that runs. Quit it from its icon's menu, then open Install.cmd again."))
    if not shortcut and switched_off(): said.append((False, SWITCHED_OFF))
    if shortcut: said.append((False, ('It runs now but will not start with Windows: ' if ours else 'It will not start with Windows: ') + shortcut + '.'))
    for mark, text in said: print(text)
    return ours, said

def uninstall():
    """Removes the Startup shortcut and stops the guard, where they are this folder's own. There is one shortcut and one
    running guard for the Windows user: after an update unzipped beside the old copy and installed, both are the new
    copy's, and the uninstall of the old folder took them, so that no guard ran from then on. What is another folder's,
    or cannot be told, is left alone and named."""
    let_update_end(); points, runs = shortcut_folder(), guard_folder()
    if not os.path.exists(STARTUP_LNK): print('no Startup shortcut')
    elif here(points): os.remove(STARTUP_LNK); print('shortcut removed')
    elif points: print(f'the Startup shortcut starts the guard in {points}, not this copy: left alone')
    else: print(f'the Startup shortcut could not be read: left alone ({STARTUP_LNK})')
    if not is_running(): print('was not running')
    elif here(runs): print(STOP_WORDS[stop()])
    elif runs: print(f'the running guard was started from {runs}, not from this folder: left alone ("stop" stops it)')
    else: print('it is not known from which folder the running guard was started: left alone ("stop" stops it)')
    print(f'settings, entered amounts, what was learned and the log stay in {STATE_DIR}: delete it, this folder, and the version before (this folder\'s name with .previous) where there is one, to remove every trace')

def setup():
    """Install, and say so on a card: for someone who started the packaged guard with a double click and sees no console.
    The install can take a minute and more (it waits for a guard that runs to go, and listens eight seconds for each
    printer that is off): a line says at once that it is under way, the install runs behind it on a thread of its own,
    and the card takes the line's place. A second double click meanwhile must not install beside the first: setup
    holds a named mutex of its own while it installs (the guard's own is held by whichever guard runs), and one that
    finds it held leaves; the line of the first is on the screen."""
    plain_output()                                                               # pythonw has no console to print to
    mutex = sole_guard(MUTEX + '-setup')
    while mutex is None and held_by_one(UPDATING): time.sleep(0.5); mutex = sole_guard(MUTEX + '-setup')   # an update holds it for a minute; then this install follows
    if mutex is None: return 0
    def installed(start_line=False):         # no console shows it: whatever kept install from its end is said on the card, and in the log
        try: return install(start_line)
        except Exception as e:
            log(f'install failed: {e.__class__.__name__}: {e}')
            return False, [(False, f"It could not be installed ({e.__class__.__name__}: {e}). The log is {os.path.join(STATE_DIR, 'guard.log')}.")]
    try:
        import guard_ui
        root = guard_ui.make_root(); card = guard_ui.Card(root)                  # closing the line does not end setup: the install behind it would end with it
        card.line('Installing Bambu Filament Guard…')
    except Exception as e:                   # Tk that does not start costs the card, not the install; the guard then says itself that it runs
        log(f'setup: its card cannot be shown ({e.__class__.__name__}: {e}): the install goes on without it')
        installed(start_line=True); let_go(mutex)
        return 0
    done = queue.Queue()
    threading.Thread(target=lambda: done.put((installed(), no_printer_yet())), daemon=True).start()
    def tick():
        card.follow()
        if not done.empty():
            (running, said), lacking = done.get(); failed = any(mark is False for mark, _ in said)
            other = not running and is_running()                                 # a guard runs, and it is not the one this install started: the one that ran before did not go
            let_go(mutex); card.on_close = root.quit                             # the next double click installs again; closing this card ends setup
            # With no printer known the tick at "It checks every plate" was untrue: no slice then showed anything at all.
            card.note('The guard that ran before is still the one that runs' if other else 'Bambu Filament Guard did not start' if not running
                      else 'Bambu Filament Guard runs, but is not fully installed' if failed
                      else 'Bambu Filament Guard is installed, but knows no printer yet' if lacking else 'Bambu Filament Guard is installed', [
                *([(False, lacking) if lacking else (True, "It checks every plate you slice in Bambu Studio and shows the answer in Bambu Studio's window."),
                   (True, 'Its icon, a spool, is in the notification area while Bambu Studio runs: settings, self-test, quit.')] if running else []), *said,
                (None, f'It runs from this folder, so the folder has to stay: {os.path.dirname(HERE) if os.path.basename(HERE) == "app" else HERE}'),
                (None, 'To remove it: Uninstall.cmd in that folder, then delete the folder.')], 'warn' if other or running and (failed or lacking) else 'danger' if not running else 'ok')
        root.after(400, tick)
    tick(); root.mainloop()
    return 0


def number_of_prints(text):
    """--times: 1 or more. 0 and -1 were taken as given, and read "enough" for a plate one print of which is short."""
    try: n = int(text)
    except ValueError: n = 0
    if n < 1: raise argparse.ArgumentTypeError(f'{text!r} is not a number of prints (1 or more)')
    return n

def unread(title, why, times=1):
    """An answer that is only a reason: nothing could be checked."""
    return {'title': title, 'model': '', 'time': '', 'times': times, 'plate': None, 'printer': None, 'rows': [], 'worst': 'UNKNOWN', 'error': why}

def check_all(path, cfg, times=1, seen=None, found=None):
    """The answer for all plates of a sliced file together, for "Print all plates": the plates' grams added up
    (plates_together) and checked once, as one plate. found: plates_of_file(path), when the caller has read it. A file
    that cannot be read, or has a plate whose G-code is not complete, gives an answer with the reason as its 'error'."""
    title = os.path.basename(path) + ' all plates together'
    try: found = found or plates_of_file(path)
    except (OSError, ValueError) as e: return unread(title, f'{path}: {e}', times)
    cut = [label for label, plate in found if not plate]
    if cut: return unread(title, f"the G-code of {', '.join(cut)} is not complete in the file: what all plates need together cannot be told", times)
    return evaluate(plates_together([plate for _, plate in found]), cfg, title, times, seen)

def check_sliced(path, cfg):
    """The answer for all plates of the project Bambu Studio has open, together: those sliced in the session `path`, one
    plate's temporary G-code, belongs to. check_all reads a file that holds every plate; given the G-code of one, it
    answered for that one alone, "enough" for 30 g where the project needs 430 g."""
    paths = sorted((p for p in temp_gcodes() if os.path.dirname(p) == os.path.dirname(path)), key=lambda p: plate_number(p) or 0) or [path]
    plates = [(p, plate_at(p)) for p in paths]
    title = f"{project_title(path)}: {len(paths)} sliced plate{'s' if len(paths) != 1 else ''} together"
    cut = [plate_words(plate_project(p)) or os.path.basename(p) for p, plate in plates if plate is None]
    if cut: return unread(title, f"the G-code of {', '.join(cut)} cannot be read: what all plates need together cannot be told")
    used = [plate for _, plate in plates if plate['filaments']]
    if not used: return unread(title, 'no sliced plate uses filament')
    return evaluate(plates_together(used), cfg, title)

def number_of_plate(text):
    """--plate of compare-nozzles: a plate of the project, counted from 1 as Bambu Studio shows them."""
    try: n = int(text)
    except ValueError: n = 0
    if n < 1: raise argparse.ArgumentTypeError(f'{text!r} is not a plate number (1 or more)')
    return n

def check(a, cfg):
    """The `check` command: the answer for each plate of a file (and for all its plates together), or for the newest
    slice, as text or as JSON. Returns the exit code: 2 when an answer is not enough or not loaded, else 3 when one could
    not be checked, else 1, else 0; 3 with one line of why (with --json, {"error": ...}) when there is nothing to check."""
    def not_checked(why): print(json.dumps({'error': why}) if a.json else why); return 3
    if a.all and not a.file: return not_checked('--all needs the file whose plates it adds up')
    if a.file:
        try: found = plates_of_file(a.file)
        except (OSError, ValueError) as e: return not_checked(f'{a.file}: {e}')
        plates = [(os.path.basename(a.file) + (' ' + label if label else ''), plate) for label, plate in found]
    else:
        newest = newest_gcode()
        if not newest: return not_checked('no sliced plate found: slice in Bambu Studio first, or name a .gcode / .gcode.3mf file')
        try:
            with open(newest, 'rb') as f: plate = parse_plate(read_head(f))
        except (OSError, ValueError) as e: return not_checked(f'the newest slice ({project_title(newest)}) cannot be read: {e}')
        if not plate: return not_checked('Bambu Studio is still writing its newest slice')
        plates = [(project_title(newest), plate)]
    seen = {}
    results = [] if a.all else [evaluate(plate, cfg, title, a.times, seen) if plate else unread(title, 'the G-code of this plate is not complete in the file', a.times) for title, plate in plates]
    # "Print all plates" needs the sum: each plate alone can fit a spool that does not hold them all, and exit code 0
    # for such a file once sent a script on. The same reading of the printer serves every answer (seen). A plate
    # that could not be read has no part in the sum, so there is none.
    if len(plates) > 1 or a.all: results.append(check_all(a.file, cfg, a.times, seen, found))
    if not a.file: name_plate(results[0], newest)
    print(json.dumps(results, indent=1) if a.json else '\n'.join(report_text(r) for r in results))
    # "Not enough" (2) comes before "could not be checked" (3): by the larger number a file with one plate short and one
    # plate not complete ended in 3, and a script that stops on 2 went on.
    worst = max(results, key=lambda r: {2: 3, 3: 2}.get(exit_code(r), exit_code(r)))
    if a.popup:
        import guard_ui
        guard = Guard(cfg, guard_ui.make_root(), standing=False)
        guard.deliver(worst, full=True); guard.loop()
    return exit_code(worst)

def plain_output():
    """Makes printing unable to fail on what is printed. Without a console (pythonw) there is nowhere to print: the
    output goes to nothing. To nothing, and through a pipe, Python writes in the ANSI code page, and a Windows user
    name, a folder or a project named outside it raised UnicodeEncodeError: for C:\\Users\\Łukasz on an English Windows
    that ended Install.cmd once the shortcut was made, before any guard was started. Such a character is written "?"."""
    if sys.stdout is None: sys.stdout = sys.stderr = open(os.devnull, 'w', encoding='utf-8', errors='replace')
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            with contextlib.suppress(Exception): stream.reconfigure(errors='replace')

def main(argv=None):
    plain_output()
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0]); sub = ap.add_subparsers(dest='cmd')
    c = sub.add_parser('check'); c.add_argument('file', nargs='?'); c.add_argument('--times', type=number_of_prints, default=1)
    c.add_argument('--popup', action='store_true'); c.add_argument('--json', action='store_true')
    c.add_argument('--all', action='store_true', help='only all plates of the file together, as one ("Print all plates")')
    n = sub.add_parser('compare-nozzles'); n.add_argument('file', nargs='?'); n.add_argument('--plate', type=number_of_plate); n.add_argument('--json', action='store_true')
    tag = sub.add_parser('tag'); ways = tag.add_subparsers(dest='way', required=True)
    for name in ('read', 'write', 'file'):
        t = ways.add_parser(name)
        if name == 'file':
            t.add_argument('file', help='the tag as a phone app saved it: a memory dump, .bin or .nfc')
            t.add_argument('--save', metavar='FILE', help='where the changed copy goes, in the same form: what the phone then writes to the tag')
        if name != 'write': t.add_argument('--into', metavar='TRAY', help="enter the tag's amount for this tray (e.g. A3)")
        if name != 'read':
            t.add_argument('--from', dest='tray', metavar='TRAY', help="write this tray's amount; a tag without a spool on it becomes that spool's")
            t.add_argument('--grams', type=float, help='write this amount: what is on the spool now; with --from it is entered for that tray too')
            t.add_argument('--prints', action='store_true', help='write the prints the guard has counted since the tag was last written')
            t.add_argument('--dried', nargs='?', const='', metavar='DATE', help='note a drying, today or on this day (2026-12-24)')
            t.add_argument('--again', action='store_true', help='finish a write that was cut short')
            t.add_argument('--replace', action='store_true', help='with --from: also on a tag that holds another message (a link, a contact), which is then gone')
        if name != 'file': t.add_argument('--wait', type=float, default=30.0, metavar='SECONDS', help='how long to wait for a tag (30)')
        t.add_argument('--printer', help='the printer, by model, serial or the last four characters of its serial, when more than one has that tray'); t.add_argument('--json', action='store_true')
    for name in ('watch', 'listen'): sub.add_parser(name).add_argument('--no-start-line', action='store_true')
    learned = sub.add_parser('learned'); forgets = learned.add_mutually_exclusive_group()
    forgets.add_argument('--forget', nargs='?', const='', metavar='TRAY', help='forget what was learned: everything, or one tray (e.g. C3)')
    forgets.add_argument('--forget-weigh', metavar='TRAY', help="take back that tray's latest weigh-in (e.g. C3): the rest of what was learned stays")
    forgets.add_argument('--forget-dry', metavar='TRAY', help="take back that tray's latest run-dry (e.g. C3), when it was none: the rest of what was learned stays")
    learned.add_argument('--printer', help='with --forget TRAY, --forget-weigh TRAY or --forget-dry TRAY: the printer, by model, serial or the last four characters of its serial, when more than one has that tray; with --forget alone: forget that printer only')
    sub.add_parser('starts'); sub.add_parser('swap').add_argument('folder')     # for an update (guard_update.py), not for a person
    for name in ('install', 'uninstall', 'setup', 'status', 'stop', 'trays', 'selftest'): sub.add_parser(name)
    try: a = ap.parse_args(argv)
    except SystemExit as e: raise SystemExit(3 if e.code == 2 else e.code)        # argparse ends a command line it cannot read with 2, which is "not enough" to a script that gates on `check`
    if a.cmd == 'watch': return watch(start_line=not a.no_start_line)
    if a.cmd == 'listen': return listen(start_line=not a.no_start_line)
    if a.cmd in ('starts', 'swap'):
        import guard_update
        return guard_update.starts() if a.cmd == 'starts' else guard_update.swap(a.folder)
    if a.cmd == 'install':
        let_update_end(); mutex = sole_guard(MUTEX + '-setup')                    # as setup: no update, and no other install, beside it
        if mutex is None: print('another install is under way'); return 1
        try: return 0 if install()[0] else 1
        finally: let_go(mutex)
    if a.cmd == 'uninstall': return uninstall()
    if a.cmd == 'setup': return setup()
    if a.cmd == 'stop': print(STOP_WORDS[stop()]); return 0
    if a.cmd == 'status':
        starts = autostart()
        print('watcher running' if guard_runs() else 'watcher running (waiting for Bambu Studio to open)' if is_running() else 'watcher not running', '| starts automatically:',
              'no' if starts is None else 'no, switched off in Task Manager, Startup apps' if starts is True and switched_off() else 'yes' if starts is True else f'another copy, in {starts}' if starts else 'a shortcut that cannot be read', '| log:', os.path.join(STATE_DIR, 'guard.log'))
        return 0
    cfg = load_config()
    if a.cmd == 'selftest':
        lines = selftest(cfg)
        for mark, text in lines: print({True: '[ok]', False: '[!!]', None: '[--]'}[mark], text)
        return 1 if any(mark is False for mark, _ in lines) else 0
    if a.cmd == 'learned':
        import guard_learn
        try: names = {p['serial']: p['name'] for p in known_printers(bs_conf())}    # the model, with the end of the serial where two share one
        except (OSError, ValueError): names = {}
        if a.forget is not None or a.forget_weigh or a.forget_dry:
            try: print(guard_learn.forget_weigh(a.forget_weigh, a.printer, names) if a.forget_weigh else guard_learn.forget_dry(a.forget_dry, a.printer, names) if a.forget_dry
                       else guard_learn.forget(a.forget or None, a.printer, names), 'is forgotten'); return 0
            except ValueError as e: print(e); return 1
        try: lines = guard_learn.report(guard_learn.load(), names, cfg.get('learn'), cfg)
        except Exception as e:               # a history that cannot be shown must still say so, and how to start again
            log(f'learned: {e.__class__.__name__}: {e}')
            print(f'What was learned cannot be shown ({e.__class__.__name__}: {e}). "learned --forget" starts again from nothing.'); return 1
        print('\n'.join(lines)); return 0
    if a.cmd == 'trays':
        import guard_ledger
        try: conf = bs_conf(); printers = known_printers(conf)
        except Exception as e: print(f"Bambu Studio's configuration cannot be read ({e.__class__.__name__}): is Bambu Studio installed for this Windows user?"); return 1
        if not printers: print('Bambu Studio holds no LAN access code for a printer: open the printer once on its Device tab'); return 1
        for p in printers:
            try:
                ip = printer_ip(p['serial'], cfg)
                if not ip: raise PrinterError(NOT_ANNOUNCED)
                status = read_status(ip, p['serial'], conf['access_code'][p['serial']])
                if not can_judge(status): raise PrinterError('did not report its spools')
                trays, two = trays_of(status); guard_ledger.apply(trays, p['serial'], has_spools(status))
            except PrinterError as e: print(f"{p['name']}: {e}"); continue
            except Exception as e: print(f"{p['name']}: {e.__class__.__name__}: {e}"); continue      # one printer's error does not cost the others their answer
            print(f"{p['name']} ({ip}), {status.get('gcode_state')}")
            for t in trays:
                amount = 'entered amount out of date' if t.get('stale') else 'amount unknown' if t['grams'] is None else f"{t['grams']:.0f} g" + (' (read from its tag)' if t.get('source') == 'tag' else ' (entered by hand)' if t.get('entered') else '')
                where = 'either nozzle (track switch)' if t.get('switch') else f"{t['nozzle']} nozzle" if t['nozzle'] else ''
                print(f"  {t['label']:<5} {t['type']:<8} {t['name'][:18]:<18} {t['colour']}  {amount}" + (f"  {where}" if two and where else ''))
        return 0
    if a.cmd == 'check':
        # Whatever happens, a script gets one line and "not checked" (3): a traceback ends Python with 1, which is
        # "tight". And the line is printed whatever it holds: through a pipe the output is in the ANSI code page, where
        # a project named outside it once ended the check in UnicodeEncodeError; such characters show as "?".
        if hasattr(sys.stdout, 'reconfigure'): sys.stdout.reconfigure(errors='replace')
        try: return check(a, cfg)
        except Exception as e:
            why = ' '.join(f'the check failed ({e.__class__.__name__}: {e})'.split())
            print(json.dumps({'error': why}) if a.json else why); return 3
    if a.cmd == 'compare-nozzles':                           # as for check: one line and exit code 3 whatever goes wrong (plain_output: and printed whatever it holds)
        import guard_nozzle
        try: return guard_nozzle.command(a, cfg)
        except Exception as e:
            why = ' '.join(f'the comparison failed ({e.__class__.__name__}: {e})'.split())
            print(json.dumps({'error': why}) if a.json else why); return 3
    if a.cmd == 'tag':                                       # as for check: one line and exit code 3 whatever goes wrong
        import guard_tagcard
        try: return guard_tagcard.command(a, cfg)
        except Exception as e:
            why = ' '.join(f'the tag could not be used ({e.__class__.__name__}: {e})'.split())
            print(json.dumps({'error': why}) if a.json else why); return 3
    ap.print_help(); return 0

if __name__ == '__main__':
    import filament_guard                 # run as the module the other files import, so there is one copy of its state and its lock
    sys.exit(filament_guard.main())
