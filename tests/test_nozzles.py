"""Comparing nozzle sizes (guard_nozzle): the saved project sliced again for each nozzle size, through `compare-nozzles`
with a stand-in for Bambu Studio's command line (seam A), and once with the real one when it is installed (seam B)."""
import json
import zipfile

import pytest

import filament_guard as fg
import guard_nozzle as gn
from helpers import gcode, running, blue_reads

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
    root, slicer = profiles(tmp_path), Slicer(dict(ANSWERS))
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
    root, slicer = profiles(tmp_path, filaments=('0.4', '0.6')), Slicer(dict(ANSWERS))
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
    assert fg.main(['compare-nozzles']) == 0
    assert studio.order[0] == ('0.4', 3) and 'plate 3' in capsys.readouterr().out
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
    import subprocess
    subprocess.run([exe, '--load-settings', f"{files['machine']};{files['process']}", '--load-filaments', files['filament'], '--export-3mf', made, str(cube)], timeout=300, check=True, cwd=tmp_path)   # it writes a result.json where it runs
    with zipfile.ZipFile(made) as z: parts = {n: z.read(n) for n in z.namelist()}
    config = json.loads(parts['Metadata/project_settings.config'])
    config.update(sparse_infill_density='5%', layer_height='0.28', different_settings_to_system=['layer_height;sparse_infill_density', '', ''])
    parts['Metadata/project_settings.config'] = json.dumps(config).encode()
    saved = str(tmp_path / 'Cube.3mf')
    with zipfile.ZipFile(saved, 'w', zipfile.ZIP_DEFLATED) as z:
        for n, data in parts.items(): z.writestr(n, data)
    assert fg.main(['compare-nozzles', saved, '--json']) == 0
    rows = {(r['nozzle'], r['as_saved']): r for r in json.loads(capsys.readouterr().out)['rows']}
    for size, layer, width in (('0.2', '0.1', '0.22'), ('0.4', '0.2', '0.42'), ('0.6', '0.3', '0.62'), ('0.8', '0.4', '0.82')):
        row = rows[size, False]
        assert row['error'] is None and row['seconds'] > 0 and row['total'] > 0, row
        assert row['gcode'] == {'nozzle_diameter': size, 'layer_height': layer, 'line_width': width, 'sparse_infill_density': '5%'}   # what the G-code says it was sliced with
    assert rows['0.2', False]['seconds'] > 1.5 * rows['0.4', False]['seconds']                           # a 0.2 nozzle prints far slower (1.98 times on 02.09.02.65)
    assert rows['0.4', True]['layer_height'] == 0.28 and rows['0.4', True]['error'] is None             # the project as it is: its own 0.28 mm layers
