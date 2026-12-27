"""Comparing nozzle sizes: the project as last saved, sliced again by Bambu Studio's own command-line slicer for each
nozzle size Bambu Studio has a profile for on the project's printer, for the print time and the grams of each filament.

It is a module of its own because driving the slicer is a job apart from judging spools (as guard_ledger and
guard_learn are). The `compare-nozzles` command and the card's "Compare nozzles" button use it; it never runs by itself.
On the card it is an extension (guard_ui.EXTENSIONS names it): imported, it registers the Nozzles tab, its button and the
action the button names, through guard_ui.register_tab, guard_ui.register_button and filament_guard.register_action.

Each size is sliced fairly. The slicer is given that size's printer profile, the print profile the printer profile names
as its standard (default_print_profile) and, for each filament, the profile of the same filament made for that printer
and nozzle: each one complete, with everything it inherits and includes written into it. Onto the print profile go the
settings changed in the project (Bambu Studio lists them in different_settings_to_system), except the ones that go with
the nozzle: layer height, first layer height and every line width stay the profile's. The current nozzle is sliced the
same way, and the project as it is once more, with nothing loaded ("as saved"), so that every row comes from the same
slicer.

Found 2026-12-16 with Bambu Studio 02.09.02.65: a system profile handed to the slicer as it is, with "inherits", carries
only the keys it sets itself, and the project's own values stand for the rest. The 0.6 nozzle then kept the project's
0.42 mm lines and 0.24 mm layers under the 0.6 profile's speeds, and read 8 h 51 m against 5 h 56 m for the 0.4. A
complete file is taken whole. What a slice's G-code says it was sliced with (nozzle, layer height, line width) is checked
against what was given, and a slice that did not take its settings is not shown."""
import os, re, sys, json, glob, time, shutil, zipfile, tempfile, threading, subprocess
import filament_guard as fg

SIZES = ('0.2', '0.4', '0.6', '0.8')        # the nozzle sizes Bambu Lab makes for its printers: one Bambu Studio has no profile for is named
AT_WORK, STOPPING = {}, threading.Event()    # {id of a comparison under way: its slicer's process, or None}; the guard is ending (stop)
TIMEOUT = 600                               # seconds one slice may take: a large plate on a 0.2 nozzle takes minutes
META = {'name', 'from', 'inherits', 'include', 'instantiation', 'setting_id', 'version', 'compatible_printers', 'compatible_printers_condition',
        'print_settings_id', 'printer_settings_id', 'filament_settings_id'}           # what names or places a profile: no setting to carry over
PROVED = ('nozzle_diameter', 'layer_height', 'line_width')                            # read back from the G-code of each slice


# ---------------------------------------------------------------- Bambu Studio and its profiles

def studio_exe(pid=None):
    """bambu-studio.exe: the running copy's, when its process id is given, else the one installed where Bambu Studio
    installs itself. None when there is none."""
    found = []
    if pid:
        try:
            import guard_ui
            found.append(guard_ui.process_path(pid))
        except Exception: pass                                               # off Windows, or the process has gone: the installed copy
    found += [os.path.join(os.environ.get(name) or '', 'Bambu Studio', 'bambu-studio.exe') for name in ('ProgramW6432', 'ProgramFiles', 'ProgramFiles(x86)')]
    return next((path for path in found if path and os.path.basename(path).lower() == 'bambu-studio.exe' and os.path.isfile(path)), None)

def profile_version(index):
    """The version a BBL.json gives its profiles, as numbers to compare ((2, 9, 0, 89)), or None."""
    try:
        with open(index, encoding='utf-8') as f: return tuple(int(n) for n in str(json.load(f).get('version', '')).split('.'))
    except (OSError, ValueError, AttributeError): return None

def profiles_root():
    """The folder of Bambu Studio's Bambu Lab profiles (BBL, beside its BBL.json): the copy Bambu Studio keeps up to date
    in %APPDATA%\\BambuStudio\\system, or the one installed with it, whichever is newer. None when neither is there."""
    exe = studio_exe()
    roots = [os.path.join(fg.BS_DATA, 'system', 'BBL')] + ([os.path.join(os.path.dirname(exe), 'resources', 'profiles', 'BBL')] if exe else [])
    have = [(version, n, root) for n, root in enumerate(roots) for version in [profile_version(root + '.json')] if version and os.path.isdir(root)]
    return max(have, key=lambda h: (h[0], -h[1]))[2] if have else None

class Profiles:
    """Bambu Studio's system profiles of Bambu Lab printers, found by name through BBL.json: 'machine' (printer),
    'process' (print) and 'filament'. resolve() gives one with what it inherits and includes merged into it."""
    def __init__(self, root):
        with open(root + '.json', encoding='utf-8') as f: index = json.load(f)
        self.paths = {kind: {e['name']: os.path.join(root, e['sub_path']) for e in index.get(kind + '_list', []) if isinstance(e, dict) and 'name' in e and 'sub_path' in e}
                      for kind in ('machine', 'process', 'filament')}
        self.read = {}

    def has(self, kind, name):
        return name in self.paths[kind]

    def raw(self, kind, name):
        """The profile's own file, as it is."""
        if (kind, name) not in self.read:
            if name not in self.paths[kind]: raise ValueError(f'Bambu Studio has no {kind} profile named "{name}"')
            with open(self.paths[kind][name], encoding='utf-8') as f: self.read[kind, name] = json.load(f)
        return self.read[kind, name]

    def resolve(self, kind, name, below=()):
        """The profile with what it inherits (the parent first, so the profile's own keys win) and what it includes (the
        start G-code of a printer, kept in files of their own)."""
        if name in below: raise ValueError(f'the {kind} profile "{name}" inherits itself')
        own, out = self.raw(kind, name), {}
        if own.get('inherits'): out.update(self.resolve(kind, own['inherits'], below + (name,)))
        parts = own.get('include') or []
        for part in [parts] if isinstance(parts, str) else parts:
            out.update({k: v for k, v in self.raw(kind, part).items() if k not in META and k != 'type'})
        out.update(own)
        return out

def complete(profile):
    """A resolved profile as a settings file for the slicer: nothing left to look up, so that it is taken whole."""
    out = {k: v for k, v in profile.items() if k not in ('inherits', 'include', 'instantiation')}
    out['from'] = 'system'
    return out


# ---------------------------------------------------------------- the project and the settings of each size

def project_config(path):
    """The settings Bambu Studio saved in a project (Metadata/project_settings.config). ValueError with the reason when
    the file is no such project."""
    try:
        with zipfile.ZipFile(path) as z: config = json.loads(z.read('Metadata/project_settings.config'))
    except KeyError: raise ValueError('not a project Bambu Studio saved (no Metadata/project_settings.config in it)')
    except zipfile.BadZipFile: raise ValueError('not a project Bambu Studio saved (it is no 3MF)')
    except (OSError, ValueError, RuntimeError, EOFError) as e: raise ValueError(f'it cannot be read ({e})')
    if not isinstance(config, dict): raise ValueError('its project settings cannot be read')
    return config

def project_file(gcode_path):
    """The saved project a slice of Bambu Studio's comes from: the file origin.txt of its session folder names (see
    filament_guard.project_title). None for a project never saved, or a file that is not there now."""
    if not gcode_path: return None
    try:
        with open(os.path.join(os.path.dirname(os.path.dirname(gcode_path)), 'origin.txt'), encoding='utf-8', errors='replace') as f: origin = f.read().strip()
    except OSError: return None
    return origin if origin.lower().endswith('.3mf') and os.path.isfile(origin) else None

def nozzle_bound(key):
    """A print setting that goes with the nozzle's size: it comes from the size's own profile, whatever the project has."""
    return key in ('layer_height', 'initial_layer_print_height') or key.endswith('line_width')

def changed(config):
    """The settings changed in the project's print profile, as Bambu Studio lists them, less those that go with the nozzle."""
    listed = (config.get('different_settings_to_system') or [''])[0] or ''
    return [k for k in dict.fromkeys(listed.split(';')) if k and k in config and k not in META and not nozzle_bound(k)]

def fitted(value, like):
    """A project's value in the shape the profile has for it: a profile of Bambu Studio 2 holds many settings once per
    kind of nozzle (["120", "150"]), and a project saved by 1.10 holds them once ("200")."""
    if isinstance(like, list) and not isinstance(value, list): return [value] * max(len(like), 1)
    if isinstance(value, list) and like is not None and not isinstance(like, list): return value[0] if value else like
    return value

def at(values, i, default=''):
    return values[i] if isinstance(values, list) and 0 <= i < len(values) else default

def base_filament(prof, config, i):
    """The system profile filament i of the project rests on: its own name when that is one, else the one it inherits
    (the project's inherits_group, or the user's own preset in Bambu Studio's folder). None when there is none."""
    name = at(config.get('filament_settings_id'), i)
    parents = [name, at(config.get('inherits_group'), i + 1)]
    for path in glob.glob(os.path.join(glob.escape(fg.BS_DATA), 'user', '*', 'filament', glob.escape(name) + '.json')) if name else []:
        try:
            with open(path, encoding='utf-8') as f: parents.append(json.load(f).get('inherits') or '')
        except (OSError, ValueError, AttributeError): pass
    return next((p for p in parents if p and prof.has('filament', p)), None)

def filament_for(prof, base, machine):
    """The profile of the same filament (the name before " @") made for this printer profile, or None."""
    alias = base.split(' @')[0]
    names = [base] + [n for n in prof.paths['filament'] if n != base and n.split(' @')[0] == alias]
    return next((n for n in names if machine in (prof.resolve('filament', n).get('compatible_printers') or [])), None)

def settings_for(prof, config, size, machine, keys):
    """({'printer', 'process', 'filaments': [...]}, None): the complete settings one size is sliced with; (None, why)
    when Bambu Studio has no profile for part of it."""
    printer = prof.resolve('machine', machine)
    standard = printer.get('default_print_profile')
    if not standard or not prof.has('process', standard): return None, f'Bambu Studio has no standard print profile for the {size} nozzle'
    process = prof.resolve('process', standard)
    for k in keys: process[k] = fitted(config[k], process.get(k))
    filaments = []
    for i, name in enumerate(config.get('filament_settings_id') or []):
        base = base_filament(prof, config, i)
        if not base: return None, f'filament {i + 1}, {name}, rests on no profile of Bambu Studio'
        target = filament_for(prof, base, machine)
        if not target: return None, f"Bambu Studio has no {base.split(' @')[0]} profile for the {size} nozzle"
        filament = complete(prof.resolve('filament', target))
        if at(config.get('filament_colour'), i): filament['filament_colour'] = [config['filament_colour'][i]]    # the project's colour, as the spools are matched by it
        filaments.append(filament)
    return {'printer': complete(printer), 'process': complete(process), 'filaments': filaments}, None


# ---------------------------------------------------------------- slicing

def run_slicer(exe, project, plate, files):
    """One plate sliced by Bambu Studio's command line: {'seconds', 'grams': {filament: g}, 'error', 'took': what its
    G-code says it was sliced with, 'plate': the plate as the guard reads it}. files: {'printer', 'process',
    'filaments': [...]}, settings files to slice with, or None for the project as it is."""
    out, started, run = tempfile.mkdtemp(prefix='bfg-slice-'), time.time(), None
    def failed(why): return {'seconds': None, 'grams': {}, 'error': why}
    me = threading.get_ident()
    try:
        if STOPPING.is_set(): return failed('the guard has stopped')
        command = [exe, '--slice', str(plate), '--outputdir', out]
        if files: command += ['--load-settings', f"{files['printer']};{files['process']}", '--load-filaments', ';'.join(files['filaments'])]
        try: run = subprocess.Popen(command + [project], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    creationflags=0x08000000 if os.name == 'nt' else 0)       # CREATE_NO_WINDOW: no console flashes up from the guard
        except OSError as e: return failed(f'Bambu Studio could not be started ({e.__class__.__name__}: {e})')
        if me in AT_WORK: AT_WORK[me] = run
        if STOPPING.is_set(): run.kill()                      # stop() came while it was being started
        try: code = run.wait(timeout=TIMEOUT)
        except subprocess.TimeoutExpired:
            run.kill(); run.wait()
            return failed(f'Bambu Studio took more than {TIMEOUT // 60} minutes')
        try:
            with open(os.path.join(out, 'result.json'), encoding='utf-8') as f: result = json.load(f)
        except (OSError, ValueError): result = {}
        sliced = (result.get('sliced_plates') or [None])[0] if isinstance(result, dict) else None
        if code or result.get('return_code') or not sliced:
            why = str(result.get('error_string') or '').rstrip('.') if isinstance(result, dict) else ''
            return failed(f'Bambu Studio ended with code {code}' + (f': {why}' if why else ''))
        took, read = {}, None
        gcode = os.path.join(out, f'plate_{plate}.gcode')
        try:
            with open(gcode if os.path.exists(gcode) else (glob.glob(os.path.join(glob.escape(out), 'plate_*.gcode')) or [gcode])[0], 'rb') as f: head = fg.read_head(f)
            took = dict(re.findall(r'^; ([A-Za-z0-9_]+) = (.*)$', head.partition('; CONFIG_BLOCK_START')[2], re.M))
            read = fg.parse_plate(head)
        except (OSError, ValueError): pass
        return {'seconds': float(sliced['total_predication']), 'grams': {int(f['id']): float(f['total_used_g']) for f in sliced.get('filaments') or []},
                'error': None, 'took': took, 'plate': read}
    finally:
        shutil.rmtree(out, ignore_errors=True)
        if run is not None: tidy(run.pid, started)

def stop(wait=10.0):
    """The guard ends: the slicer of a comparison under way ends with it, and the comparison's thread is given the time to
    take away what it and the slicer left in the temp folder. The slicer ran on by itself, for minutes, with no one to
    read its result."""
    STOPPING.set(); end = time.monotonic() + wait
    while AT_WORK and time.monotonic() < end:
        for run in list(AT_WORK.values()):
            if run is not None and run.poll() is None: run.kill()
        time.sleep(0.05)

def tidy(pid, since):
    """Takes away the session folder Bambu Studio's command line leaves behind, <temp>/bamboo_model/<day>/<time>#<pid>#<n>:
    the project unpacked, 1.4 MB for the shoe rack (2026-12-16), five of them a comparison, and never cleared. Only the
    slicer's own goes: its process id is in the folder's name and in its lock.txt, and the folder was made after `since`,
    when the slicer started. The session of a Bambu Studio window is never touched."""
    for root in fg.temp_roots():
        for folder in glob.glob(os.path.join(glob.escape(root), 'bamboo_model', '*', f'*#{pid}#*')):
            try:
                with open(os.path.join(folder, 'lock.txt'), encoding='utf-8', errors='replace') as f: own = f.read().strip() == str(pid)
                if own and os.path.getctime(folder) >= since - 2: shutil.rmtree(folder, ignore_errors=True)
            except OSError: pass

def make_slicer(pid=None):
    """The slicer compare() runs: Bambu Studio's command line (of the running copy with this process id, when given), as
    slicer(project, plate, settings files). None when Bambu Studio is not installed."""
    exe = studio_exe(pid)
    return (lambda project, plate, files: run_slicer(exe, project, plate, files)) if exe else None

def numbers(text):
    try: return [float(v) for v in re.split(r'[,;]', str(text)) if v.strip()]
    except ValueError: return []

def not_taken(took, settings):
    """'' when the G-code says it was sliced with the nozzle, layer height and line width it was given; else the line
    that says what it was sliced with instead."""
    want = {'nozzle_diameter': settings['printer'].get('nozzle_diameter'), 'layer_height': settings['process'].get('layer_height'), 'line_width': settings['process'].get('line_width')}
    flat = lambda v: ','.join(v) if isinstance(v, list) else v
    if all(numbers(took.get(k)) and set(numbers(took.get(k))) == set(numbers(flat(v))) for k, v in want.items()): return ''
    first = lambda k: str(took.get(k) or '?').split(',')[0]
    return f"Bambu Studio did not slice with these settings: its G-code has a {first('nozzle_diameter')} nozzle, {first('layer_height')} mm layers and {first('line_width')} mm lines"

def row_of(answer, size, now, saved, settings, layer, width, keys):
    """A row of the table from what the slicer answered."""
    row = {'nozzle': size, 'now': now, 'as_saved': saved, 'layer_height': layer, 'line_width': width, 'seconds': None, 'grams': {}, 'total': None,
           'time_change': None, 'time_pct': None, 'grams_change': None, 'grams_pct': None, 'spools': None, 'error': answer.get('error'), 'gcode': None}
    took = answer.get('took')
    if took is not None:
        row['gcode'] = {k: took[k] for k in PROVED + tuple(keys) if k in took}
        if settings and not row['error']: row['error'] = not_taken(took, settings) or None
    if not row['error'] and answer.get('seconds') is not None:
        row['seconds'], row['grams'] = round(answer['seconds']), {int(k): round(g, 2) for k, g in sorted(answer.get('grams', {}).items(), key=lambda kv: int(kv[0]))}
        row['total'], row['plate'] = round(sum(row['grams'].values()), 2), answer.get('plate')
    return row

def number_of(value):
    found = numbers(value[0] if isinstance(value, list) and value else value)
    return found[0] if found else None

def compare(project, plate, slicer, root):
    """The comparison for one plate of a saved project: {'project', 'title', 'plate', 'printer', 'current', 'saved_at',
    'changed', 'rows', 'left_out', 'error'}. Each row is one nozzle size sliced by slicer(project, plate, files), the
    last one the project as it is; left_out names each size that was not, and why. ValueError when the file is no
    project of a printer Bambu Studio has Bambu Lab profiles for."""
    config = project_config(project)
    prof, model = Profiles(root), str(config.get('printer_model') or '')
    shape = re.compile(re.escape(model) + r' (\d+(?:\.\d+)?) nozzle')
    machines = {m.group(1): name for name in prof.paths['machine'] for m in [shape.fullmatch(name)] if m and model}
    if not machines: raise ValueError(f"Bambu Studio has no Bambu Lab profiles for the {model or 'printer of this project'}: its nozzle sizes cannot be compared")
    current, keys = str(config.get('printer_variant') or at(config.get('nozzle_diameter'), 0)), changed(config)
    out = {'project': project, 'title': re.sub(r'(\.gcode)?\.3mf$', '', os.path.basename(project), flags=re.I), 'plate': plate, 'printer': model, 'current': current,
           'saved_at': os.path.getmtime(project), 'changed': keys, 'rows': [], 'left_out': [], 'error': None, 'spools': None}
    folder = tempfile.mkdtemp(prefix='bfg-nozzles-'); AT_WORK[threading.get_ident()] = None
    try:
        for size in sorted(set(SIZES) | set(machines), key=float):
            if size not in machines:
                out['left_out'].append({'nozzle': size, 'why': f'Bambu Studio has no profile for the {model} with a {size} nozzle'}); continue
            settings, why = settings_for(prof, config, size, machines[size], keys)
            if why: out['left_out'].append({'nozzle': size, 'why': why}); continue
            files = {}
            for kind in ('printer', 'process'):
                files[kind] = os.path.join(folder, f'{size} {kind}.json')
                with open(files[kind], 'w', encoding='utf-8') as f: json.dump(settings[kind], f)
            files['filaments'] = []
            for n, filament in enumerate(settings['filaments'], start=1):
                files['filaments'].append(os.path.join(folder, f'{size} filament {n}.json'))
                with open(files['filaments'][-1], 'w', encoding='utf-8') as f: json.dump(filament, f)
            out['rows'].append(row_of(slicer(project, plate, files), size, size == current, False, settings,
                                      number_of(settings['process'].get('layer_height')), number_of(settings['process'].get('line_width')), keys))
        out['rows'].append(row_of(slicer(project, plate, None), current, True, True, None, number_of(config.get('layer_height')), number_of(config.get('line_width')), keys))
    finally: shutil.rmtree(folder, ignore_errors=True); AT_WORK.pop(threading.get_ident(), None)
    base = next((r for r in out['rows'] if r['now'] and not r['as_saved'] and r['seconds']), None)
    for r in out['rows']:
        if base and r is not base and r['seconds'] is not None:
            r['time_change'], r['grams_change'] = r['seconds'] - base['seconds'], round(r['total'] - base['total'], 1)
            r['time_pct'] = round(100.0 * r['time_change'] / base['seconds'], 1)
            r['grams_pct'] = round(100.0 * r['grams_change'] / base['total'], 1) if base['total'] else None
    if not any(r['seconds'] for r in out['rows']): out['error'] = 'no nozzle size could be sliced'
    return out

def against_spools(out, cfg):
    """Each row's grams against the spools loaded now, all from one reading of the printer (evaluate, as a check does):
    the worst result, in the row's 'spools'. When the printer cannot be asked, out['spools'] says why, once."""
    seen = {}
    for r in out['rows']:
        plate = r.pop('plate', None)
        if not plate or out['spools']: continue
        res = fg.evaluate(plate, cfg, out['title'], seen=seen)
        if res['error']: out['spools'] = res['error']
        else: r['spools'] = res['worst']


# ---------------------------------------------------------------- in words

def duration(seconds):
    """'1d 17h 41m', '6h 39m', '45m', '42s'."""
    s = int(round(abs(seconds))); d, s = divmod(s, 86400); h, s = divmod(s, 3600); m, s = divmod(s, 60)
    return f'{d}d {h}h {m}m' if d else f'{h}h {m}m' if h else f'{m}m' if m else f'{s}s'

def label(r):
    return 'as saved' if r['as_saved'] else f"{r['nozzle']} now" if r['now'] else r['nozzle']

def grams_text(r):
    each = r['grams']
    return f"{r['total']:.1f} g" + (f" ({', '.join(f'{slot}: {g:.1f} g' for slot, g in each.items())})" if len(each) > 1 else '')

def percent(p):
    """'+26 %'; below one in a hundred with its tenth ('-0.2 %'), where a whole number read "-0 %"."""
    return f'{p:+.1f} %' if abs(p) < 1 else f'{p:+.0f} %'

def change_text(r):
    """The change against the current nozzle: '-15m (-25 %), +10.0 g (+10 %)'; '' for the row it is measured against."""
    if r['time_change'] is None: return ''
    grams = f"{r['grams_change']:+.1f} g" + (f" ({percent(r['grams_pct'])})" if r['grams_pct'] is not None else '')
    return f"{'-' if r['time_change'] < 0 else '+'}{duration(r['time_change'])} ({percent(r['time_pct'])}), {grams}"

def saved_text(out):
    return time.strftime('at %H:%M on %d %b', time.localtime(out['saved_at']))

def notes(out):
    """The lines under the table: what was not compared, how each size was sliced, which file, and the spools."""
    lines = []
    if out['left_out']: lines.append('Not compared: ' + '; '.join(f"{x['nozzle']} ({x['why']})" for x in out['left_out']) + '.')
    lines.append('Each size is sliced from its own standard print profile, layer height and line widths included, with what was changed in the project'
                 + (f": {', '.join(out['changed'])}." if out['changed'] else ': nothing.') + ' "As saved" is the project as it is.')
    lines.append(f"From {os.path.basename(out['project'])} as saved {saved_text(out)}: what was changed in Bambu Studio since is not in it.")
    if out['spools']: lines.append(f"Spools not checked: {out['spools']}.")
    return lines

def compare_text(out):
    lines = [f"Nozzle sizes for {out['title']}, plate {out['plate']}, on the {out['printer']} (a {out['current']} nozzle now)",
             f"  {'nozzle':<9} {'layer':>8}  {'time':>11}  filament, and the change against the {out['current']} nozzle"]
    for r in out['rows']:
        if r['seconds'] is None: lines.append(f"  {label(r):<9} not sliced: {r['error']}"); continue
        layer = f"{r['layer_height']:.2f} mm" if r['layer_height'] else '?'
        lines.append((f"  {label(r):<9} {layer:>8}  {duration(r['seconds']):>11}  {grams_text(r):<12}" + (f"  {change_text(r)}" if change_text(r) else '')
                      + (f"  {fg.STATUS_WORD[r['spools']]}" if r['spools'] else '')).rstrip())
    return '\n'.join(lines + ['  ' + line for line in notes(out)])

def comparison(project, plate, cfg, pid=None):
    """compare() with the slicer and the profiles of the Bambu Studio installed (of the running copy with this process id,
    when given), each row checked against the spools loaded now; {'error': why} alone when nothing could be compared."""
    slicer, root = make_slicer(pid), profiles_root()
    if not slicer: return {'error': "Bambu Studio's command-line slicer (bambu-studio.exe) was not found: is Bambu Studio installed?"}
    if not root: return {'error': "Bambu Studio's printer profiles were not found"}
    try: out = compare(project, plate, slicer, root)
    except ValueError as e: return {'error': f'{project}: {e}'}
    against_spools(out, cfg)
    return out

def command(a, cfg):
    """The `compare-nozzles` command: the table as text, or (--json) the whole comparison. Returns the exit code: 0 when
    a size was compared, 3 with one line of why (with --json, {"error": ...}) when none could be."""
    def not_compared(why): print(json.dumps({'error': why}) if a.json else why); return 3
    if a.file: project, plate = a.file, a.plate or 1
    else:
        newest = fg.newest_gcode()
        if not newest: return not_compared('no sliced plate found: slice in Bambu Studio first, or name a saved project (.3mf)')
        project, plate = project_file(newest), a.plate or fg.plate_project(newest).get('plate_index')
        if not project: return not_compared('the project of the newest slice was never saved: save the project first, the comparison slices the saved file')
        if not plate: return not_compared(NO_PLATE)
    out = comparison(project, plate, cfg)
    if 'rows' not in out: return not_compared(out['error'])
    print(json.dumps(out, indent=1) if a.json else compare_text(out))
    return 3 if out['error'] else 0


# ---------------------------------------------------------------- on the card: the Nozzles tab, its button, and what the button does

UNSAVED = 'The project of this plate is not saved, or not where Bambu Studio opened it: save it, and Compare nozzles slices the saved file.'
NO_PLATE = "Which plate of the saved project this is could not be read from what Bambu Studio wrote, and the comparison will not guess: name it with --plate (compare-nozzles), or slice the project's plate on its own."
NO_SLICE = 'Nozzle sizes are compared from the saved project of a plate Bambu Studio sliced; this answer is of no such plate.'

def project_of(res):
    """(project, plate, why) for the answer a card shows: the saved project of its slice (origin.txt of the session
    folder) and the slice's plate; (None, None, why) when there is no saved file to slice again."""
    gcode = res.get('gcode')
    project = project_file(gcode)
    if project:
        plate = res.get('plate_index')                       # the plate's place in its project: the file's own number (fg.plate_number) is not it
        return (project, plate, None) if plate else (None, None, NO_PLATE)
    return None, None, UNSAVED if gcode and fg.plate_number(gcode) else NO_SLICE

def can_compare(res):
    """Whether the card offers "Compare nozzles": an answer of a saved project's plate, with no comparison of it running."""
    return not res['error'] and not (res.get('nozzles') or {}).get('running') and project_of(res)[0] is not None

def badge(res):
    """The mark of the Nozzles tab: none before a comparison, '…' while one runs, the sizes compared, '!' when none could be."""
    n = res.get('nozzles')
    if not n: return None
    if n.get('running'): return '…', 'muted'
    if n.get('error'): return '!', 'danger'
    return str(sum(1 for r in n['rows'] if r['seconds'] is not None and not r['as_saved'])), 'muted'

def build_tab(parent, res, card):
    """The Nozzles tab: what Compare nozzles does, before it is pressed; the turning ring while it runs; then the table,
    drawn like the Check tab's (a hairline under the heads, the figures right, a bar of each size's print time against
    the longest, the spools' result in a pill), and the notes under it."""
    import tkinter as tk
    import guard_ui as ui
    n, px, small, row = res.get('nozzles'), card.px, ui.FONT['small'], [0]
    def line(text, colour='muted', **how):
        card._label(parent, text, colour, small, wrap=ui.WRAP, row=row[0], column=0, **how); row[0] += 1
    def marked(tone, text, colour):                                     # a mark beside its words: the state is never colour alone
        box = tk.Frame(parent, bg=card.t['surface']); box.grid(row=row[0], column=0, sticky='w'); row[0] += 1
        (card.spinner(box, row=0, column=0) if tone == 'spin' else card.mark(box, tone, row=0, column=0)).grid(padx=(0, px(ui.PAD['sm'])))
        card._label(box, text, colour, small, wrap=ui.WRAP - ui.SIZE['mark'] - ui.PAD['sm'], row=0, column=1)
    if not n:
        why = project_of(res)[2]
        return line(why or 'Compare nozzles slices the saved project again with Bambu Studio, once for each nozzle size, and shows the print time '
                           'and filament of each against the nozzle it has now. It takes seconds for a small plate and minutes for a large one.')
    if n.get('running'): return marked('spin', 'Comparing the nozzle sizes… Bambu Studio slices the saved project once for each size; the table shows here when it is done.', 'muted')
    if 'rows' not in n: return marked('danger', n['error'][:1].upper() + n['error'][1:] + '.', 'danger')
    t, gap, top = card.t, px(ui.PAD['lg']), px(ui.PAD['sm'])
    spools = any(r['spools'] for r in n['rows'])
    longest = max([r['seconds'] for r in n['rows'] if r['seconds']] or [1])
    heads = ('Nozzle', 'Layer', 'Time', '', 'Filament', 'Change') + (('Spools',) if spools else ())
    right = (1, 2, 4)                                                   # the columns of figures stand right
    table = tk.Frame(parent, bg=t['surface']); table.grid(row=0, column=0, sticky='w'); row[0] = 1
    for col, head in enumerate(heads):
        card._label(table, head, 'muted', small, row=0, column=col, sticky='e' if col in right else 'w', padx=(0, gap))
    tk.Frame(table, bg=t['divider'], height=px(ui.SIZE['hairline'])).grid(row=1, column=0, columnspan=len(heads), sticky='ew', pady=(px(ui.PAD['xs']), 0))
    for i, r in enumerate(n['rows'], start=2):
        card._label(table, label(r), 'text', ui.FONT['body'], r['now'] and not r['as_saved'], row=i, column=0, padx=(0, gap), pady=(top, 0))
        if r['seconds'] is None:
            card._label(table, f"Not sliced: {r['error']}", 'danger', small, wrap=ui.WRAP // 2, row=i, column=1, columnspan=len(heads) - 1, pady=(top, 0)); continue
        change = r['time_change']
        cells = ((1, f"{r['layer_height']:.2f} mm" if r['layer_height'] else '?'), (2, duration(r['seconds'])), (4, grams_text(r)), (5, change_text(r) or '-'))
        for col, text in cells:
            card._label(table, text, 'text', ui.FONT['body'], row=i, column=col, sticky='e' if col in right else 'w', padx=(0, gap), pady=(top, 0))
        card.bar(table, r['seconds'] / longest, 'muted' if change is None or r['as_saved'] else 'ok' if change < 0 else 'warn', row=i, column=3, padx=(0, gap), pady=(top, 0))
        if spools:
            word, tone = ui.STATUS_LOOK.get(r['spools'], ('-', 'muted'))
            card.pill(table, word, tone, row=i, column=6, sticky='w', pady=(top, 0))
    if n['error']: line(n['error'][:1].upper() + n['error'][1:] + '.', 'danger', pady=(px(ui.PAD['md']), 0))
    for k, text in enumerate(notes(n)): line(text, pady=(px(ui.PAD['md']) if k == 0 else px(ui.PAD['xxs']), 0))

def redraw(guard, res):
    """The card drawn again when it still shows this answer in full: its tab, and the Nozzles tab's mark. A card that shows
    another answer by now is left as it is; the comparison stays with its answer, and shows with it."""
    card = guard.card
    if card.is_open() and card.res is res and not card.one_line: card.select(card.tab)

def compare_on_card(guard, res, arg=None):
    """What "Compare nozzles" does: the comparison of the plate the card shows, on a thread of its own (guard.later), so
    that no check waits for it. res['nozzles'] holds {'running': True} until it is done, then the comparison, or
    {'error': why}; the Nozzles tab shows it. Pressed again while it runs, it does nothing."""
    if (res.get('nozzles') or {}).get('running'): return
    project, plate, why = project_of(res)
    if not project: res['nozzles'] = {'error': why}; return redraw(guard, res)
    res['nozzles'] = {'running': True}; redraw(guard, res)
    def done(out):
        res['nozzles'] = out
        fg.log(f"{out.get('title') or res['title']}, plate {plate}: nozzle sizes " + (
            'compared: ' + ', '.join(f"{label(r)} {duration(r['seconds'])} {r['total']:.0f} g" for r in out['rows'] if r['seconds'] is not None)
            if not out.get('error') else f"not compared: {out['error']}"))
        redraw(guard, res)
    guard.later(lambda: comparison(project, plate, guard.cfg, res.get('pid')), done, lambda: done({'error': 'the comparison failed: the log has why'}))


if sys.platform == 'win32':                     # the card is Windows' own: guard_ui calls the Windows API as it is imported
    import guard_ui
    guard_ui.register_tab('nozzles', 'Nozzles', build_tab, badge, order=50)
    guard_ui.register_button('nozzles', 'Compare nozzles', 'nozzles', can_compare, tab='nozzles')
fg.register_action('nozzles', compare_on_card)
