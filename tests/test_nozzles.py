"""Comparing nozzle sizes (guard_nozzle): the saved project sliced again for each nozzle size, through `compare-nozzles`
with a stand-in for Bambu Studio's command line (seam A), and once with the real one when it is installed (seam B)."""
import os
import copy
import glob
import json
import time
import zipfile
import subprocess

import pytest

import filament_guard as fg
import guard_nozzle as gn
from helpers import CFG, BLUE, gcode, running, blue_reads, project_3mf

MODEL = 'Bambu Lab X1 Carbon'
WIDTHS = {'0.2': '0.22', '0.4': '0.42', '0.6': '0.62', '0.8': '0.82'}
LAYERS = {'0.2': '0.1', '0.4': '0.2', '0.6': '0.3', '0.8': '0.4'}


def profiles(tmp_path, sizes=('0.4', '0.6', '0.8'), filaments=None):
    """A BBL folder as Bambu Studio has it, cut down: per nozzle size a printer profile, its standard print profile (with
    the layer height and line widths of a base it inherits) and a PLA Basic profile, each inheriting a common one.
    filaments: the sizes that have a PLA Basic profile (all of them unless named). Returns the folder."""
    root, index = tmp_path / 'system' / 'BBL', {'machine_list': [], 'process_list': [], 'filament_list': []}
    def put(kind, name, **data):
        (root / kind).mkdir(parents=True, exist_ok=True)
        (root / kind / f'{name}.json').write_text(json.dumps(dict(data, type=kind, name=name, **{'from': 'system'})), encoding='utf-8')
        index[kind + '_list'].append({'name': name, 'sub_path': f'{kind}/{name}.json'})
    put('machine', 'fdm_machine_common', retraction_length=['0.8'], machine_start_gcode='G28')
    put('machine', f'{MODEL} 0.4 nozzle template machine_start_gcode', instantiation='false', machine_start_gcode='G28 ; the 0.4 start')
    put('process', 'fdm_process_common', sparse_infill_density='15%', sparse_infill_pattern='grid', wall_loops='2', enable_support='0', outer_wall_speed=['200', '200'])
    put('filament', 'Bambu PLA Basic @base', inherits='fdm_filament_pla', filament_id='GFA00')
    put('filament', 'fdm_filament_pla', filament_type=['PLA'], filament_max_volumetric_speed=['21'])
    for size in sizes:
        machine = f'{MODEL} {size} nozzle'
        put('machine', machine, inherits='fdm_machine_common', instantiation='true', printer_model=MODEL, printer_variant=size, nozzle_diameter=[size],
            default_print_profile=f'Standard @BBL X1C {size} nozzle', include=[f'{MODEL} 0.4 nozzle template machine_start_gcode'] if size == '0.4' else [])
        put('process', f'fdm_process_nozzle_{size}', inherits='fdm_process_common', layer_height=LAYERS[size], initial_layer_print_height=LAYERS[size],
            line_width=WIDTHS[size], outer_wall_line_width=WIDTHS[size], sparse_infill_line_width=WIDTHS[size])
        put('process', f'Standard @BBL X1C {size} nozzle', inherits=f'fdm_process_nozzle_{size}', instantiation='true', compatible_printers=[machine],
            outer_wall_speed=['120', '150'] if size != '0.4' else ['200', '200'])
        if filaments is None or size in filaments:
            put('filament', 'Bambu PLA Basic @BBL X1C' + (f' {size} nozzle' if size != '0.4' else ''), inherits='Bambu PLA Basic @base', instantiation='true',
                compatible_printers=[machine], filament_max_volumetric_speed=['2' if size == '0.2' else '21'])
    (root.parent / 'BBL.json').write_text(json.dumps(dict(name='Bambulab', version='02.09.00.89', **index)), encoding='utf-8')
    return str(root)

def project(tmp_path, name='Rack.3mf', changed='layer_height;outer_wall_line_width;sparse_infill_density;sparse_infill_pattern', filaments=1, **more):
    """A project as Bambu Studio saves it, for a 0.4 X1C, with PLA Basic and the changes named in `changed`."""
    config = dict({'printer_model': MODEL, 'printer_variant': '0.4', 'nozzle_diameter': ['0.4'], 'printer_settings_id': f'{MODEL} 0.4 nozzle',
                   'print_settings_id': 'Standard @BBL X1C 0.4 nozzle', 'filament_settings_id': ['Bambu PLA Basic @BBL X1C'] * filaments,
                   'filament_colour': ['#161616'] * filaments, 'inherits_group': [''] * (filaments + 2), 'different_settings_to_system': [changed] + [''] * (filaments + 1),
                   'layer_height': '0.24', 'outer_wall_line_width': '0.5', 'sparse_infill_density': '5%', 'sparse_infill_pattern': 'zig-zag', 'wall_loops': '3'}, **more)
    path = tmp_path / name
    with zipfile.ZipFile(path, 'w') as z: z.writestr('Metadata/project_settings.config', json.dumps(config))
    return str(path)

class Slicer:
    """Bambu Studio's command line, stood in for: what it answers for each nozzle size ('saved' for the project as it
    is), and the settings it was given for each (read from the files: None for the project as it is)."""
    def __init__(self, answers): self.answers, self.got, self.order = answers, {}, []
    def __call__(self, project, plate, files):
        if files is None: key, got = 'saved', None
        else:
            got = {kind: json.load(open(path, encoding='utf-8')) for kind, path in files.items() if kind != 'filaments'}
            got['filaments'] = [json.load(open(path, encoding='utf-8')) for path in files['filaments']]
            key = got['printer']['printer_variant']
        self.got[key] = got; self.order.append((key, plate))
        return self.answers[key]

ANSWERS = {'0.4': {'seconds': 3600, 'grams': {1: 100.0}}, '0.6': {'seconds': 2700, 'grams': {1: 110.0}}, '0.8': {'seconds': 3000, 'grams': {1: 130.0}},
           'saved': {'seconds': 3240, 'grams': {1: 95.0}}}

@pytest.fixture
def studio(tmp_path, monkeypatch):
    """The stand-in for Bambu Studio's command line, with the profiles above; no printer is asked."""
    root, slicer = profiles(tmp_path), Slicer(copy.deepcopy(ANSWERS))
    monkeypatch.setattr(gn, 'profiles_root', lambda: root); monkeypatch.setattr(gn, 'make_slicer', lambda pid=None: slicer)
    monkeypatch.setattr(fg, 'bs_conf', lambda: (_ for _ in ()).throw(FileNotFoundError('no Bambu Studio configuration here')))
    return slicer

def lines_of(out):
    return {line.split()[0] + (' now' if ' now ' in line else ''): line for line in out.splitlines() if line.startswith('  0.') or line.startswith('  as saved')}


def test_each_size_shows_its_time_and_grams_against_the_current_nozzle(state, tmp_path, studio, capsys):
    assert fg.main(['compare-nozzles', project(tmp_path)]) == 0
    out = capsys.readouterr().out
    rows = lines_of(out)
    assert out.splitlines()[0] == f'Nozzle sizes for Rack, plate 1, on the {MODEL} (a 0.4 nozzle now)'
    assert '1h 0m' in rows['0.4 now'] and '100.0 g' in rows['0.4 now'] and '%' not in rows['0.4 now']   # the row the others are measured against
    assert '45m' in rows['0.6'] and '110.0 g' in rows['0.6'] and '-15m (-25 %)' in rows['0.6'] and '+10.0 g (+10 %)' in rows['0.6']
    assert '50m' in rows['0.8'] and '-10m (-17 %)' in rows['0.8'] and '+30.0 g (+30 %)' in rows['0.8']
    assert '54m' in rows['as'] and '-6m (-10 %)' in rows['as'] and '-5.0 g (-5 %)' in rows['as']        # the project as it is, sliced by the same slicer
    assert '0.20 mm' in rows['0.4 now'] and '0.30 mm' in rows['0.6'] and '0.24 mm' in rows['as']        # the layer height each was sliced with
    assert studio.order == [('0.4', 1), ('0.6', 1), ('0.8', 1), ('saved', 1)]

def test_each_size_starts_from_its_own_profile_and_keeps_what_was_changed_in_the_project(state, tmp_path, studio):
    """The CLI kept the project's 0.4 line widths and 0.24 mm layers under the 0.6 profile's speeds, and read the 0.6
    as slower (8 h 51 m against 5 h 56 m): each size has to come from its own profile, complete."""
    fg.main(['compare-nozzles', project(tmp_path)])
    six = studio.got['0.6']
    assert six['printer']['nozzle_diameter'] == ['0.6'] and six['printer']['name'] == f'{MODEL} 0.6 nozzle'
    assert six['printer']['retraction_length'] == ['0.8'] and 'inherits' not in six['printer'] and 'include' not in six['printer']   # complete: what it inherits is in the file
    assert six['process']['name'] == 'Standard @BBL X1C 0.6 nozzle' and 'inherits' not in six['process']
    assert (six['process']['layer_height'], six['process']['initial_layer_print_height']) == ('0.3', '0.3')    # changed in the project, but they go with the nozzle
    assert (six['process']['line_width'], six['process']['outer_wall_line_width']) == ('0.62', '0.62')
    assert (six['process']['sparse_infill_density'], six['process']['sparse_infill_pattern']) == ('5%', 'zig-zag')   # the project's own changes
    assert six['process']['wall_loops'] == '2' and six['process']['outer_wall_speed'] == ['120', '150']   # not changed in the project: the profile's
    assert [f['name'] for f in six['filaments']] == ['Bambu PLA Basic @BBL X1C 0.6 nozzle'] and six['filaments'][0]['filament_colour'] == ['#161616']
    now = studio.got['0.4']
    assert now['process']['layer_height'] == '0.2' and now['process']['sparse_infill_density'] == '5%'   # the current nozzle is sliced the same way
    assert now['printer']['machine_start_gcode'] == 'G28 ; the 0.4 start'                              # with what its profile includes
    assert studio.got['saved'] is None                                                                  # and the project as it is, with nothing loaded

def test_a_size_without_a_profile_is_left_out_and_named(state, tmp_path, monkeypatch, capsys):
    root, slicer = profiles(tmp_path, filaments=('0.4', '0.6')), Slicer(copy.deepcopy(ANSWERS))
    monkeypatch.setattr(gn, 'profiles_root', lambda: root); monkeypatch.setattr(gn, 'make_slicer', lambda pid=None: slicer)
    monkeypatch.setattr(fg, 'bs_conf', lambda: {})
    assert fg.main(['compare-nozzles', project(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert set(lines_of(out)) == {'0.4 now', '0.6', 'as'} and [key for key, _ in slicer.order] == ['0.4', '0.6', 'saved']
    assert f'Not compared: 0.2 (Bambu Studio has no profile for the {MODEL} with a 0.2 nozzle); 0.8 (Bambu Studio has no Bambu PLA Basic profile for the 0.8 nozzle).' in out

def test_one_size_that_fails_leaves_the_others_shown(state, tmp_path, studio, capsys):
    studio.answers['0.8'] = {'seconds': None, 'grams': {}, 'error': 'Bambu Studio ended with code 254: Slicing failed'}
    assert fg.main(['compare-nozzles', project(tmp_path)]) == 0
    rows = lines_of(capsys.readouterr().out)
    assert 'not sliced: Bambu Studio ended with code 254: Slicing failed' in rows['0.8'] and '-15m (-25 %)' in rows['0.6']

def test_a_slice_that_did_not_take_the_settings_is_not_shown(state, tmp_path, studio, capsys):
    """What the G-code says it was sliced with is checked against the settings given: a Bambu Studio that quietly kept
    the project's 0.4 lines would otherwise read as a 0.6 again."""
    studio.answers['0.6'] = dict(ANSWERS['0.6'], took={'nozzle_diameter': '0.6', 'layer_height': '0.24', 'line_width': '0.42'})
    studio.answers['0.8'] = dict(ANSWERS['0.8'], took={'nozzle_diameter': '0.8', 'layer_height': '0.4', 'line_width': '0.82', 'sparse_infill_density': '5%'})
    fg.main(['compare-nozzles', project(tmp_path), '--json'])
    rows = {r['nozzle']: r for r in json.loads(capsys.readouterr().out)['rows']}
    assert rows['0.6']['seconds'] is None and rows['0.6']['error'] == 'Bambu Studio did not slice with these settings: its G-code has a 0.6 nozzle, 0.24 mm layers and 0.42 mm lines'
    assert rows['0.8']['error'] is None and rows['0.8']['gcode'] == {'nozzle_diameter': '0.8', 'layer_height': '0.4', 'line_width': '0.82', 'sparse_infill_density': '5%'}

def test_json_gives_the_rows(state, tmp_path, studio, capsys):
    assert fg.main(['compare-nozzles', project(tmp_path, filaments=2), '--json']) == 0
    out = json.loads(capsys.readouterr().out)
    assert (out['printer'], out['current'], out['plate'], out['changed']) == (MODEL, '0.4', 1, ['sparse_infill_density', 'sparse_infill_pattern'])
    six = next(r for r in out['rows'] if r['nozzle'] == '0.6')
    assert (six['seconds'], six['total'], six['time_change'], six['time_pct'], six['grams_change'], six['grams_pct'], six['now']) == (2700, 110.0, -900, -25.0, 10.0, 10.0, False)
    assert six['layer_height'] == 0.3 and six['line_width'] == 0.62 and six['grams'] == {'1': 110.0}
    assert [r['nozzle'] for r in out['rows']] == ['0.4', '0.6', '0.8', '0.4'] and out['rows'][-1]['as_saved'] and out['left_out'] == [
        {'nozzle': '0.2', 'why': f'Bambu Studio has no profile for the {MODEL} with a 0.2 nozzle'}]
    assert len(studio.got['0.6']['filaments']) == 2                                                     # a profile for each of the project's filaments

def test_grams_of_each_filament_and_their_total(state, tmp_path, studio, capsys):
    for key, (a, b) in {'0.4': (60.0, 40.0), '0.6': (66.0, 44.0), '0.8': (80.0, 50.0), 'saved': (57.0, 38.0)}.items(): studio.answers[key]['grams'] = {1: a, 2: b}
    fg.main(['compare-nozzles', project(tmp_path, filaments=2)])
    assert '110.0 g (1: 66.0 g, 2: 44.0 g)' in lines_of(capsys.readouterr().out)['0.6']

def test_nothing_compared_ends_in_one_line_and_exit_code_3(state, tmp_path, studio, capsys):
    model = tmp_path / 'Model.3mf'                                                                     # a 3MF made elsewhere: the model, no settings
    with zipfile.ZipFile(model, 'w') as z: z.writestr('3D/3dmodel.model', '<model/>')
    assert fg.main(['compare-nozzles', str(model)]) == 3
    assert capsys.readouterr().out.strip() == f'{model}: not a project Bambu Studio saved (no Metadata/project_settings.config in it)'
    text = tmp_path / 'notes.3mf'; text.write_text('not a project')
    assert fg.main(['compare-nozzles', str(text)]) == 3 and capsys.readouterr().out.strip() == f'{text}: not a project Bambu Studio saved (it is no 3MF)'
    for key in ANSWERS: studio.answers[key] = {'seconds': None, 'grams': {}, 'error': 'Bambu Studio ended with code 1'}
    assert fg.main(['compare-nozzles', project(tmp_path), '--json']) == 3
    assert json.loads(capsys.readouterr().out)['error'] == 'no nozzle size could be sliced'
    assert fg.main(['compare-nozzles', project(tmp_path, printer_model='Creality K1')]) == 3
    assert 'Bambu Studio has no Bambu Lab profiles for the Creality K1' in capsys.readouterr().out

def test_without_a_file_the_project_of_the_newest_slice_is_compared(state, tmp_path, studio, monkeypatch, capsys):
    """The project Bambu Studio has open is named in origin.txt of the slice's session folder; the plate is the slice's."""
    saved = project(tmp_path)
    meta = tmp_path / 'bamboo_model' / 'Thu_Nov_19' / '01_02_03#1#9' / 'Metadata'; meta.mkdir(parents=True)
    (meta.parent / 'origin.txt').write_text(saved); (meta / '.1.2.gcode').write_text(gcode())
    monkeypatch.setattr(fg, 'newest_gcode', lambda pid=None: str(meta / '.1.2.gcode'))
    assert fg.main(['compare-nozzles']) == 3 and 'will not guess' in capsys.readouterr().out    # the file's number (3) is not the plate's: with no project plate, no plate is sliced
    project_3mf(meta / '.1.2.3mf', 5)
    assert fg.main(['compare-nozzles']) == 0
    assert studio.order[0] == ('0.4', 5) and 'plate 5' in capsys.readouterr().out
    (meta.parent / 'origin.txt').write_text('')                                                         # a project never saved
    assert fg.main(['compare-nozzles']) == 3 and 'save the project first' in capsys.readouterr().out

def test_each_size_is_checked_against_the_loaded_spools(state, tmp_path, studio, monkeypatch, capsys):
    """A bigger nozzle that needs more filament can run a spool dry the current one would not."""
    def plate(grams): return fg.parse_plate(gcode(weights=f'{grams:.2f}', used='1', colours='#0A2989', ids='GFA00', types='PLA'))
    for key, grams in {'0.4': 100.0, '0.6': 110.0, '0.8': 140.0, 'saved': 95.0}.items():                # against 135 g: 30 g of reserve on a 1 kg spool
        studio.answers[key] = dict(studio.answers[key], grams={1: grams}, plate=plate(grams))
    asked = []; running(monkeypatch, blue_reads(135)); monkeypatch.setattr(fg, 'read_status', lambda *a, **k: asked.append(1) or blue_reads(135))
    fg.main(['compare-nozzles', project(tmp_path)])
    rows = lines_of(capsys.readouterr().out)
    assert rows['0.4 now'].endswith('enough') and rows['0.6'].endswith('tight') and rows['0.8'].endswith('NOT ENOUGH') and len(asked) == 1   # one reading of the printer

def test_spools_that_cannot_be_checked_say_why_once(state, tmp_path, studio, capsys):
    for key in ANSWERS: studio.answers[key] = dict(studio.answers[key], plate=fg.parse_plate(gcode(weights='10.00', used='1')))
    fg.main(['compare-nozzles', project(tmp_path)])
    assert capsys.readouterr().out.count('Spools not checked: FileNotFoundError: no Bambu Studio configuration here.') == 1


def test_no_colour_is_written_out_in_the_module():
    import re
    with open(gn.__file__, encoding='utf-8') as f: assert not re.search(r'#[0-9A-Fa-f]{6}\b', f.read())


# ---------------------------------------------------------------- the slicer's own leftovers

def test_the_slicer_takes_away_the_session_folder_its_run_leaves(tmp_path, monkeypatch):
    """Bambu Studio's command line leaves the project unpacked in <temp>/bamboo_model/<day>/<time>#<pid>#<n> (1.4 MB for
    the shoe rack, five of them a comparison): its own folder goes, also after a slice that took too long; the session
    of a Bambu Studio window stays."""
    day = tmp_path / 'temp' / 'bamboo_model' / 'Wed_Dec_16'
    window = day / '09_00_00#23784#3'; window.mkdir(parents=True); (window / 'lock.txt').write_text('23784')
    class Run:
        """bambu-studio.exe --slice, stood in for: its session folder, and a result.json in --outputdir."""
        pid, killed = 40440, False
        def __init__(self, command, **how):
            self.returncode = 0
            folder = day / f'18_46_37#{self.pid}#3'; (folder / 'Metadata').mkdir(parents=True); (folder / 'lock.txt').write_text(str(self.pid))
            with open(os.path.join(command[command.index('--outputdir') + 1], 'result.json'), 'w', encoding='utf-8') as f:
                json.dump({'sliced_plates': [{'total_predication': 61.5, 'filaments': [{'id': 1, 'total_used_g': 2.25}]}]}, f)
        def wait(self, timeout=None): return 0
        def kill(self): self.killed = True
    monkeypatch.setattr(fg, 'temp_roots', lambda: [str(tmp_path / 'temp')]); monkeypatch.setattr(gn.subprocess, 'Popen', Run)
    got = gn.run_slicer('bambu-studio.exe', 'Rack.3mf', 1, None)
    assert (got['seconds'], got['grams'], got['error']) == (61.5, {1: 2.25}, None)
    assert [p.name for p in day.iterdir()] == ['09_00_00#23784#3']
    class Slow(Run):
        def wait(self, timeout=None):
            if timeout: raise subprocess.TimeoutExpired('bambu-studio.exe', timeout)
            return 1
    monkeypatch.setattr(gn.subprocess, 'Popen', Slow)
    assert gn.run_slicer('bambu-studio.exe', 'Rack.3mf', 1, None)['error'] == 'Bambu Studio took more than 10 minutes'
    assert [p.name for p in day.iterdir()] == ['09_00_00#23784#3']


# ---------------------------------------------------------------- on the card: the Nozzles tab, its button, and what the button does

def session(tmp_path, saved, plate=2, index=4):
    """A plate Bambu Studio sliced, of the project `saved` ('' for one never saved): its G-code in the session folder,
    beside origin.txt and the project file of the plate (it is plate `index` of its project; the file's own number, plate,
    is the temporary file's count)."""
    meta = tmp_path / 'bamboo_model' / 'Thu_Nov_19' / '01_02_03#1#9' / 'Metadata'; meta.mkdir(parents=True, exist_ok=True)
    (meta.parent / 'origin.txt').write_text(saved); (meta / f'.1.{plate - 1}.gcode').write_text(gcode())
    project_3mf(meta / f'.1.{plate - 1}.3mf', index)
    return str(meta / f'.1.{plate - 1}.gcode')

def answer(monkeypatch, path):
    """The guard's answer for that plate, as a card shows it."""
    running(monkeypatch, blue_reads(500))
    res = fg.evaluate(BLUE, CFG, 'Rack'); fg.name_plate(res, path) if path else res.update(pid=1)
    return res

@pytest.fixture(scope='module')
def tk_root():
    import tkinter as tk
    try: r = tk.Tk()
    except tk.TclError: pytest.skip('no screen for Tk')
    r.withdraw(); yield r; r.destroy()

@pytest.fixture
def card(tk_root, monkeypatch):
    """A card on the Nozzles tab, with no Bambu Studio window around it."""
    import gc, guard_ui
    monkeypatch.setattr(guard_ui, 'studio_window', lambda pid=None: None); monkeypatch.setattr(guard_ui, 'theme', lambda: guard_ui.THEMES['dark'])
    c = guard_ui.Card(tk_root); c.tab = 'nozzles'
    yield c
    for w in tk_root.winfo_children(): w.destroy()
    gc.collect()   # the cards' pictures go here, on Tk's own thread: collected on another, each waits a second for a main loop that is not there

def widgets(parent):
    yield parent
    for child in parent.winfo_children(): yield from widgets(child)

def texts(card, kind):
    return [w.cget('text') for w in widgets(card.win) if w.winfo_class() == kind]

def coloured(card, text):
    return next(w.cget('fg') for w in widgets(card.win) if w.winfo_class() == 'Label' and w.cget('text') == text)

def badge(res):
    import guard_ui
    return guard_ui.badge_of(guard_ui.TABS['nozzles'], res)


@pytest.mark.windows
def test_the_tab_the_button_and_the_action_are_registered_as_an_extension_of_the_card():
    import guard_ui
    assert 'guard_nozzle' in guard_ui.EXTENSIONS
    tab = guard_ui.TABS['nozzles']
    assert (tab['label'], tab['build'], tab['badge']) == ('Nozzles', gn.build_tab, gn.badge) and tab['order'] >= 50     # after the card's own four
    assert guard_ui.BUTTONS['nozzles'] == {'label': 'Compare nozzles', 'action': 'nozzles', 'show_when': gn.can_compare, 'tab': 'nozzles'}
    assert fg.ACTIONS['nozzles'] is gn.compare_on_card

@pytest.mark.windows
def test_the_nozzles_tab_shows_the_table_drawn_like_the_check_tab(card, state, tmp_path, studio, monkeypatch):
    saved = project(tmp_path); res = answer(monkeypatch, session(tmp_path, saved))
    res['nozzles'] = gn.compare(saved, 2, studio, gn.profiles_root())
    for r, word in zip(res['nozzles']['rows'], ('OK', 'TIGHT', 'SHORT', 'OK')): r['spools'] = word
    card.show(res)
    labels = texts(card, 'Label')
    assert labels[labels.index('Nozzle'):labels.index('Nozzle') + 7] == ['Nozzle', 'Layer', 'Time', '', 'Filament', 'Change', 'Spools']
    assert ['0.4 now', '0.20 mm', '1h 0m', '100.0 g', '-', 'Enough'] == [x for x in labels[labels.index('0.4 now'):labels.index('0.4 now') + 7] if x]
    assert ['0.6', '0.30 mm', '45m', '110.0 g', '-15m (-25 %), +10.0 g (+10 %)', 'Tight'] == [x for x in labels[labels.index('0.6'):labels.index('0.6') + 7] if x]
    assert 'as saved' in labels and '0.24 mm' in labels and [d for d in drawn(card, 'pill') if d[1] in ('Enough', 'Tight', 'Not enough')] == [('pill', 'Enough', 'ok'), ('pill', 'Tight', 'warn'), ('pill', 'Not enough', 'danger'), ('pill', 'Enough', 'ok')]
    bars = [d for d in drawn(card, 'bar')]                                                          # each size's time against the longest: faster green, the current and as saved grey
    assert [b[2] for b in bars] == ['muted', 'ok', 'ok', 'muted'] and max(b[1] for b in bars) == 1.0
    assert f'Not compared: 0.2 (Bambu Studio has no profile for the {MODEL} with a 0.2 nozzle).' in labels
    assert any(x.startswith('From Rack.3mf as saved at ') for x in labels)                           # the file, and when it was saved
    assert 'Compare nozzles' in texts(card, 'Button') and badge(res) == ('3', 'muted')                # three sizes compared; again, when asked

@pytest.mark.windows
def test_the_nozzles_tab_before_while_and_after_a_comparison_that_failed(card, state, tmp_path, monkeypatch):
    saved = project(tmp_path); res = answer(monkeypatch, session(tmp_path, saved))
    card.show(res)
    assert any(x.startswith('Compare nozzles slices the saved project again') for x in texts(card, 'Label')) and 'Compare nozzles' in texts(card, 'Button')
    assert badge(res) is None
    res['nozzles'] = {'running': True}; card.show(res)
    assert any(x.startswith('Comparing the nozzle sizes') for x in texts(card, 'Label')) and 'Compare nozzles' not in texts(card, 'Button')
    assert badge(res) == ('…', 'muted')
    res['nozzles'] = {'error': 'Bambu Studio has no Bambu Lab profiles for the Creality K1: its nozzle sizes cannot be compared'}; card.show(res)
    assert coloured(card, 'Bambu Studio has no Bambu Lab profiles for the Creality K1: its nozzle sizes cannot be compared.') == card.t['danger']
    assert badge(res) == ('!', 'danger') and 'Compare nozzles' in texts(card, 'Button')               # it may be tried again
    del res['nozzles']; session(tmp_path, '')                                                          # the project was never saved
    card.show(res)
    assert any(x.startswith('The project of this plate is not saved') for x in texts(card, 'Label')) and 'Compare nozzles' not in texts(card, 'Button')
    res = answer(monkeypatch, None); card.show(res)                                                   # an answer of no plate Bambu Studio sliced (check FILE)
    assert any(x.startswith('Nozzle sizes are compared from the saved project of a plate') for x in texts(card, 'Label'))
    assert 'Compare nozzles' not in texts(card, 'Button')


def drawn(card, kind):
    """What the card's drawing helpers drew, of one kind ('pill', 'bar', 'mark'), in the order made."""
    return [w.drawn for w in widgets(card.win) if getattr(w, 'drawn', ('',))[0] == kind]


class Root:
    def clipboard_clear(self): pass
    def clipboard_append(self, text): pass
    def quit(self): pass

class Shown:
    """The card as the guard sees it, showing one answer in full: the tabs it was drawn again on."""
    def __init__(self, res): self.res, self.win, self.one_line, self.beside, self.tab, self.drawn, self.told = res, object(), False, None, 'nozzles', [], []
    def is_open(self): return self.win is not None
    def select(self, key): self.drawn.append(key)
    def tell(self, text, tone='muted'): self.told.append((text, tone))

def guard_for(res):
    guard = fg.Guard(dict(CFG), Root(), standing=False); guard.card = Shown(res); return guard


@pytest.mark.windows
def test_compare_nozzles_on_the_card_runs_in_the_background_and_shows_its_table(state, tmp_path, studio, monkeypatch):
    saved = project(tmp_path); res = answer(monkeypatch, session(tmp_path, saved, plate=2)); guard = guard_for(res)
    assert gn.can_compare(res)
    guard.act('nozzles', res, 'nozzles')
    assert res['nozzles'] == {'running': True} and guard.card.drawn == ['nozzles'] and not gn.can_compare(res)   # the "comparing" line, and no button
    guard.act('nozzles', res, 'nozzles')                                                               # pressed again while it runs: nothing more
    guard.todo.get(timeout=5)()                                                                        # what is done, on the card's thread
    assert [r['nozzle'] for r in res['nozzles']['rows']] == ['0.4', '0.6', '0.8', '0.4'] and studio.order == [('0.4', 4), ('0.6', 4), ('0.8', 4), ('saved', 4)]
    assert guard.card.drawn == ['nozzles', 'nozzles'] and gn.can_compare(res) and guard.todo.empty()
    assert 'Rack, plate 4: nozzle sizes compared: 0.4 now 1h 0m 100 g, 0.6 45m 110 g, 0.8 50m 130 g, as saved 54m 95 g' in (state / 'guard.log').read_text()

@pytest.mark.windows
def test_a_comparison_done_after_the_card_moved_on_waits_with_its_answer(state, tmp_path, studio, monkeypatch):
    saved = project(tmp_path); res = answer(monkeypatch, session(tmp_path, saved)); guard = guard_for(res)
    guard.act('nozzles', res, 'nozzles'); guard.card.res = dict(res, title='Another plate')             # a newer answer took the card meanwhile
    guard.todo.get(timeout=5)()
    assert guard.card.drawn == ['nozzles'] and len(res['nozzles']['rows']) == 4                        # not drawn over it: kept for this answer's Details

@pytest.mark.windows
def test_compare_nozzles_on_the_card_says_why_it_cannot(state, tmp_path, studio, monkeypatch):
    res = answer(monkeypatch, session(tmp_path, '')); guard = guard_for(res)                           # never saved: there is no file to slice
    guard.act('nozzles', res, 'nozzles')
    assert res['nozzles']['error'].startswith('The project of this plate is not saved') and studio.order == [] and guard.card.drawn == ['nozzles']
    saved = project(tmp_path); session(tmp_path, saved); del res['nozzles']
    studio.answers['0.6'] = None                                                                       # a slicer that breaks: the work fails
    guard.act('nozzles', res, 'nozzles'); guard.todo.get(timeout=5)()
    assert res['nozzles'] == {'error': 'the comparison failed: the log has why'} and guard.card.drawn[-1] == 'nozzles'
    monkeypatch.setattr(gn, 'make_slicer', lambda pid=None: None); del res['nozzles']
    guard.act('nozzles', res, 'nozzles'); guard.todo.get(timeout=5)()
    assert res['nozzles'] == {'error': "Bambu Studio's command-line slicer (bambu-studio.exe) was not found: is Bambu Studio installed?"}


# ---------------------------------------------------------------- the real Bambu Studio (seam B)

@pytest.mark.skipif(not gn.studio_exe(), reason="Bambu Studio's command line (bambu-studio.exe) is not installed")
def test_the_real_slicer_compares_every_size_of_a_small_project(state, tmp_path, monkeypatch, capsys):
    """A 20 mm cube made into a project by Bambu Studio itself, for the X1 Carbon with a 0.4 nozzle, with sparse infill
    at 5 % and 0.28 mm layers changed in it; then every size sliced by Bambu Studio. A Bambu Studio update that renames
    profiles, or stops taking the settings given, fails here."""
    monkeypatch.setattr(fg, 'bs_conf', lambda: {})                                                     # no printer is asked
    exe, root = gn.studio_exe(), gn.profiles_root()
    prof = gn.Profiles(root)
    cube = tmp_path / 'cube.stl'
    v = [(0, 0, 0), (20, 0, 0), (20, 20, 0), (0, 20, 0), (0, 0, 20), (20, 0, 20), (20, 20, 20), (0, 20, 20)]
    faces = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4), (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)]
    cube.write_text('solid cube\n' + ''.join('facet normal 0 0 0\nouter loop\n' + ''.join('vertex %g %g %g\n' % v[i] for i in f) + 'endloop\nendfacet\n' for f in faces) + 'endsolid cube\n')
    files = {}
    for kind, name in (('machine', 'Bambu Lab X1 Carbon 0.4 nozzle'), ('process', '0.20mm Standard @BBL X1C'), ('filament', 'Bambu PLA Basic @BBL X1C')):
        files[kind] = str(tmp_path / f'{kind}.json')
        with open(files[kind], 'w', encoding='utf-8') as f: json.dump(gn.complete(prof.resolve(kind, name)), f)
    made = str(tmp_path / 'made.3mf')
    started = time.time()
    export = subprocess.Popen([exe, '--load-settings', f"{files['machine']};{files['process']}", '--load-filaments', files['filament'], '--export-3mf', made, str(cube)],
                              cwd=tmp_path)                                                            # it writes a result.json where it runs
    assert export.wait(timeout=300) == 0
    gn.tidy(export.pid, started)
    with zipfile.ZipFile(made) as z: parts = {n: z.read(n) for n in z.namelist()}
    config = json.loads(parts['Metadata/project_settings.config'])
    config.update(sparse_infill_density='5%', layer_height='0.28', different_settings_to_system=['layer_height;sparse_infill_density', '', ''])
    parts['Metadata/project_settings.config'] = json.dumps(config).encode()
    saved = str(tmp_path / 'Cube.3mf')
    with zipfile.ZipFile(saved, 'w', zipfile.ZIP_DEFLATED) as z:
        for n, data in parts.items(): z.writestr(n, data)
    def sessions(): return {p for root in fg.temp_roots() for p in glob.glob(os.path.join(glob.escape(root), 'bamboo_model', '*', '*'))}
    before = sessions()
    assert fg.main(['compare-nozzles', saved, '--json']) == 0
    assert sessions() - before == set()                                                                # each slice's session folder taken away
    rows = {(r['nozzle'], r['as_saved']): r for r in json.loads(capsys.readouterr().out)['rows']}
    for size, layer, width in (('0.2', '0.1', '0.22'), ('0.4', '0.2', '0.42'), ('0.6', '0.3', '0.62'), ('0.8', '0.4', '0.82')):
        row = rows[size, False]
        assert row['error'] is None and row['seconds'] > 0 and row['total'] > 0, row
        assert row['gcode'] == {'nozzle_diameter': size, 'layer_height': layer, 'line_width': width, 'sparse_infill_density': '5%'}   # what the G-code says it was sliced with
    assert rows['0.2', False]['seconds'] > 1.5 * rows['0.4', False]['seconds']                           # a 0.2 nozzle prints far slower (1.98 times on 02.09.02.65)
    assert rows['0.4', True]['layer_height'] == 0.28 and rows['0.4', True]['error'] is None             # the project as it is: its own 0.28 mm layers

def test_a_comparison_under_way_ends_with_the_guard(state, tmp_path, monkeypatch):
    """Bambu Studio's slicer ran on after the guard had ended, and its folders stayed in the temp folder."""
    import sys, tempfile, threading
    monkeypatch.setattr(tempfile, 'tempdir', str(tmp_path)); monkeypatch.setattr(gn, 'STOPPING', threading.Event()); monkeypatch.setattr(gn, 'AT_WORK', {})
    real, runs = subprocess.Popen, []
    monkeypatch.setattr(gn.subprocess, 'Popen', lambda cmd, **how: (runs.append(real([sys.executable, '-c', 'import time; time.sleep(60)'])), runs[-1])[1])
    def work():
        gn.AT_WORK[threading.get_ident()] = None
        try: out.append(gn.run_slicer('studio', 'p.3mf', 1, None))
        finally: gn.AT_WORK.pop(threading.get_ident())
    out, thread = [], threading.Thread(target=work); thread.start()
    while not runs: time.sleep(0.01)
    gn.stop(); thread.join(5)
    assert runs[0].poll() is not None and out[0]['error'] and list(tmp_path.glob('bfg-*')) == []
    assert gn.run_slicer('studio', 'p.3mf', 1, None)['error'] == 'the guard has stopped' and len(runs) == 1
