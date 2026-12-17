"""The insights of a check: purge, restock, swaps through the track switch, printer facts, and `check --all` (guard_insights)."""
import io
import json
import zipfile

import pytest

import filament_guard as fg
import guard_insights as gi
from helpers import BLUE, CFG, H2D_SWITCH, gcode, sliced, e, running, blue_reads, tray

NOW = 1_800_000_000.0

# Slot 1 prints, then slot 3 takes over with a purge of 0.35 g, prints 0.65 g, and the plate ends on 1.00 g of each.
BODY = ['T0', f'G1 X1 Y1 E{e(0.5)}', 'M73 L1', f'G1 X2 Y2 E{e(0.5)}', 'T2', '; FLUSH_START', f'G1 E{e(0.35)}', '; FLUSH_END', f'G1 X3 Y3 E{e(0.40)}', 'M73 L2', f'G1 X4 Y4 E{e(0.25)}']

def profile_and_plate():
    text = sliced(BODY, '1.00,1.00', layers=2); plate = fg.parse_plate(text)
    return fg.layer_profile(io.BytesIO(text.encode()), plate), plate

def test_the_purge_of_a_plate_and_the_change_that_made_it():
    profile, plate = profile_and_plate()
    p = gi.purge(profile, plate)
    assert p['grams'] == pytest.approx(0.35, abs=1e-6) and p['share'] == pytest.approx(0.175, abs=1e-6)
    assert p['by_slot'][1] == {'printed': pytest.approx(1.0, abs=1e-6), 'purged': pytest.approx(0, abs=1e-6)}
    assert p['by_slot'][3] == {'printed': pytest.approx(0.65, abs=1e-6), 'purged': pytest.approx(0.35, abs=1e-6)}
    assert [(x['from'], x['to'], round(x['grams'], 4)) for x in p['pairs']] == [(1, 3, 0.35)]
    assert gi.purge(None, plate) is None

def test_the_changes_are_kept_with_the_slice_and_found_again(state):
    profile, plate = profile_and_plate()
    fg.remember_slice('Brackets', 1, plate, profile)
    kept = gi.remembered('Brackets', plate)
    assert kept['changes'] == [[1, 3, 0, 1, pytest.approx(0.35, abs=1e-4)]] and kept['layers'][3] == pytest.approx(profile['layers'][3], abs=1e-4)
    assert gi.remembered('Other', plate) is None
    fg.remember_slice('Old', 1, plate, {k: v for k, v in profile.items() if k != 'changes'})   # a profile kept before the changes were
    assert gi.remembered('Old', plate)['changes'] is None and gi.purge(gi.remembered('Old', plate), plate)['pairs'] == []

def test_the_plates_of_a_file_are_summed():
    one, two = fg.parse_plate(gcode(weights='60.00', used='1')), fg.parse_plate(gcode(weights='40.00', used='1'))
    assert gi.sum_plates([one, two])['filaments'][0]['grams'] == 100.0

def jobs(*grams, days=1):
    return {'jobs': [{'at': NOW - days * 86400 * (n + 1), 'sliced': {'from': 1, 'printed': g - 10, 'purge': 10.0}, 'layer0': 0.0} for n, g in enumerate(grams)]}

def test_restock_says_when_a_spool_runs_out_and_when_it_cannot():
    trays = [tray('A1', 300, name='Basic'), tray('A2', 80, colour='#FFFFFF'), tray('A3', 500, colour='#000000'), tray('A4', None)]
    history = {'A1': jobs(60, 60, 60), 'A2': jobs(10, 10, 10, days=0.1), 'A3': jobs(200)}
    history['A3']['jobs'].append({'at': NOW - 40 * 86400, 'sliced': {'from': 1, 'printed': 90.0, 'purge': 0.0}})    # older than 30 days: not counted
    rows = {r['label']: r for r in gi.restock(history, trays, NOW)}
    assert 'A4' not in rows                                                               # no amount, nothing to forecast
    assert rows['A1']['per_week'] == pytest.approx(42.0) and rows['A1']['days_left'] == pytest.approx(50.0) and rows['A1']['note'] == 'about 50 days left at 42 g a week'
    assert rows['A2']['days_left'] == pytest.approx(80.0) and rows['A2']['grams'] == 80
    assert (rows['A3']['per_week'], rows['A3']['days_left']) == (None, None) and rows['A3']['note'] == 'not enough history (1 print in 30 days)'
    assert [r['label'] for r in gi.restock(history, trays, NOW)] == ['A1', 'A2', 'A3']        # the soonest empty first, unknown last
    assert gi.restock(None, trays[:1], NOW)[0]['note'] == 'not enough history (0 prints in 30 days)'

def test_swaps_through_each_inlet_of_the_track_switch():
    plate = {'printer_model': 'Bambu Lab H2D', 'time': '', 'layers': 9, 'filaments': [
        {'slot': 1, 'type': 'PETG', 'fid': 'GFG00', 'colour': '#000000', 'name': '', 'grams': 5.0, 'nozzle': 'left'},
        {'slot': 3, 'type': 'PLA', 'fid': 'GFA00', 'colour': '#FFFFFF', 'name': '', 'grams': 5.0, 'nozzle': 'right'}]}
    profile = {'layers': {}, 'changes': [[1, 3, 0, 1, 0.3], [3, 1, 1, 2, 0.3], [1, 3, 0, 3, 0.3]]}
    assert gi.swaps(profile, plate, H2D_SWITCH) == {'count': 3, 'inlets': {'0': {'count': 2, 'trays': ['C2']}, '1': {'count': 1, 'trays': ['B2']}}}
    assert gi.swaps(profile, plate, {k: v for k, v in H2D_SWITCH.items() if k != 'ams'}) is None   # no spool behind a switch
    assert gi.swaps(dict(profile, changes=None), plate, H2D_SWITCH) is None and gi.swaps(None, plate, H2D_SWITCH) is None

def test_facts_of_the_printer():
    status = {'device': {'extruder': {'info': [{'id': 0}, {'id': 1}]}, 'nozzle': {'info': [{'id': 0, 'wear': 0.0}, {'id': 1, 'wear': 12.5}]}},
              'upgrade_state': {'new_version_state': 1, 'ota_new_version_number': '01.05.00.00'}}
    assert gi.facts(status) == [{'title': 'Left nozzle wear', 'detail': 'the printer reports wear 12.5', 'level': 'info'},
                                {'title': 'Firmware update waiting', 'detail': 'version 01.05.00.00 is ready to install', 'level': 'info'}]
    assert gi.facts({'upgrade_state': {'new_version_state': 2}, 'device': {}}) == [] and gi.facts({}) == []

def test_evaluate_answers_with_the_insights(state, monkeypatch):
    profile, plate = profile_and_plate(); plate = dict(plate, printer_model='Bambu Lab H2D')
    fg.remember_slice('Brackets', 1, plate, profile)
    running(monkeypatch, dict(blue_reads(1000), upgrade_state={'new_version_state': 1}))
    res = fg.evaluate(plate, CFG, 'Brackets')
    assert set(res['insights']) == {'purge', 'restock', 'facts', 'swaps'}
    assert res['insights']['purge']['pairs'][0]['to'] == 3 and res['insights']['swaps'] is None
    assert [f['title'] for f in res['insights']['facts']] == ['Firmware update waiting'] and [r['label'] for r in res['insights']['restock']] == ['C3']
    json.dumps(res['insights'])                                                           # it goes in --json

def test_a_failure_in_the_insights_never_breaks_the_check(state, monkeypatch):
    running(monkeypatch, blue_reads(1000))
    monkeypatch.setattr(gi, 'of', lambda *a, **k: 1 / 0)
    res = fg.evaluate(BLUE, CFG, 'Benchy')
    assert res['error'] is None and res['worst'] == 'OK' and 'insights' not in res
    assert 'insights: ZeroDivisionError' in (state / 'guard.log').read_text()

def exported(tmp_path, plates, name='Brackets.gcode.3mf'):
    path = tmp_path / name
    with zipfile.ZipFile(path, 'w') as z:
        for n, grams in enumerate(plates, start=1): z.writestr(f'Metadata/plate_{n}.gcode', gcode(weights=f'{grams:.2f}', used='1'))
    return str(path)

def test_check_all_checks_every_plate_together_and_only_that(state, tmp_path, monkeypatch, capsys):
    path = exported(tmp_path, [400, 400, 400]); asked = []
    running(monkeypatch, blue_reads(1000)); monkeypatch.setattr(fg, 'read_status', lambda *a, **k: asked.append(1) or blue_reads(1000))
    assert fg.main(['check', path, '--all']) == 2 and len(asked) == 1
    out = capsys.readouterr().out.splitlines()
    assert [l for l in out if not l.startswith(' ')] == ['Not enough filament for this print: Brackets.gcode.3mf all plates together'] and any('needs  1200.0 g' in l for l in out)
    assert fg.main(['check', path, '--all', '--json']) == 2
    results = json.loads(capsys.readouterr().out)
    assert [(r['title'], r['worst']) for r in results] == [('Brackets.gcode.3mf all plates together', 'SHORT')] and 'insights' in results[0]
    assert fg.main(['check', exported(tmp_path, [400]), '--all']) == 0 and 'all plates together' in capsys.readouterr().out   # one plate: itself
    assert fg.main(['check', '--all']) == 3 and '--all needs the file' in capsys.readouterr().out

def test_check_all_is_a_function_the_card_can_call(state, tmp_path, monkeypatch):
    running(monkeypatch, blue_reads(1000))
    res = fg.check_all(exported(tmp_path, [400, 400, 400]), CFG, 2)
    assert res['worst'] == 'SHORT' and res['times'] == 2 and res['rows'][0]['need'] == pytest.approx(2400.0)
    bad = fg.check_all(str(tmp_path / 'missing.gcode.3mf'), CFG)
    assert bad['error'] and 'missing.gcode.3mf' in bad['error'] and bad['rows'] == []
