"""Counting the print that is running before a new plate is checked (guard_ledger, filament_guard.evaluate)."""
import os
import time

import pytest

import filament_guard as fg
import guard_learn as gn
import guard_ledger as gl
from helpers import CFG, H2D_JOB, SLICE, fil, gcode, kept, running, tray, BLUE, BLUE_JOB, needing, part, printing, spool


PETG_PLATE = {'printer_model': 'Bambu Lab H2D', 'time': '', 'layers': 3,
              'filaments': [{'slot': 1, 'type': 'PETG', 'fid': '', 'colour': '#101010', 'name': 'PETG', 'grams': 100.0, 'nozzle': None}]}

PETG_JOB = {'gcode_state': 'PREPARE', 'subtask_name': 'Benchy', 'task_id': '11', 'layer_num': 0, 'total_layer_num': 3, 'mapping': [514],
            'ams': {'ams': [{'id': '2', 'tray': [{'id': '2', 'tray_type': 'PETG', 'tray_color': '101010FF', 'remain_g': -1, 'remain': -1, 'tray_weight': '0'}]}]}}

def test_the_running_print_owes_what_it_has_not_printed(state):
    plate = {'layers': 3, 'filaments': [{'slot': 1, 'grams': 6.0}, {'slot': 2, 'grams': 3.0}]}
    fg.remember_slice('Benchy', 1, plate, kept({1: [1.0, 2.0, 2.0, 1.0], 2: [0.0, 0.0, 1.0, 2.0]}))
    job, slices = dict(H2D_JOB, subtask_name='Benchy', total_layer_num=3, layer_num=2), fg.load_state()['slices']     # slot 1 prints from C3, slot 2 from B2
    assert gl.owed(job, slices) == ({'C3': 3.0, 'B2': 3.0}, True)                          # layers 2 and 3: the one it is on counts whole
    assert gl.owed(dict(job, gcode_state='PREPARE'), slices) == ({'C3': 6.0, 'B2': 3.0}, True)   # the layer shown may be the job before's
    assert gl.owed(dict(job, layer_num=0), slices) == ({'C3': 6.0, 'B2': 3.0}, True)
    assert gl.owed(dict(job, gcode_state='FINISH'), slices) == ({}, None) and gl.owed(dict(job, gcode_state='IDLE'), slices) == ({}, None)
    assert gl.owed(dict(job, subtask_name='Sent from the phone'), slices) == ({}, False)   # not sliced on this computer: never guessed
    assert gl.owed(dict(job, mapping=[9999, 257]), slices) == ({}, False)                 # a tray that cannot be named
    fg.remember_slice('Benchy', 1, plate)                                                  # sliced again, and its G-code could not be read
    assert gl.owed(job, fg.load_state()['slices']) == ({}, False)

def test_two_plates_that_fit_a_job_alike_are_told_apart_by_the_last_send(state):
    """Two plates of one project with as many layers and filaments. The plate the printer names
    ("/data/Metadata/plate_1.gcode") is the project's, and the guard's numbers are not (fg.plate_number): it does not
    tell them apart. Until a "Send print job" does, the running print is counted by the one that needs most, filament by
    filament, whatever plate the printer names; and a job that no slice fits is not guessed."""
    fg.remember_slice('Benchy', 1, {'layers': 3, 'filaments': [{'slot': 1, 'grams': 6.0}, {'slot': 2, 'grams': 3.0}]}, kept({1: [0, 2, 2, 2], 2: [0, 1, 1, 1]}))
    fg.remember_slice('Benchy', 2, {'layers': 3, 'filaments': [{'slot': 1, 'grams': 7.0}, {'slot': 2, 'grams': 3.0}]}, kept({1: [0, 1, 2, 4], 2: [0, 0, 0, 3]}))
    job, slices = dict(H2D_JOB, subtask_name='Benchy_plate A', total_layer_num=3, layer_num=3), fg.load_state()['slices']
    first, second = dict(job, gcode_file='/data/Metadata/plate_1.gcode'), dict(job, gcode_file='/data/Metadata/plate_2.gcode')
    assert gl.owed(first, slices) == gl.owed(second, slices) == gl.owed(dict(job, gcode_file=''), slices) == ({'C3': 4.0, 'B2': 3.0}, True)
    assert gl.draws(first, slices, ['B2', 'C3']) == ({'C3': 7.0, 'B2': 3.0}, set())       # and entered amounts are counted down by it
    gl.note_send([('Benchy', 1, {'layers': 3, 'filaments': [{'slot': 1, 'grams': 6.0}, {'slot': 2, 'grams': 3.0}]})])   # only the guard's plate 1 could go
    slices = fg.load_state()['slices']
    assert gl.owed(second, slices) == ({'C3': 2.0, 'B2': 1.0}, True) and gl.draws(second, slices, ['B2', 'C3']) == ({'C3': 6.0, 'B2': 3.0}, set())
    assert gl.owed(dict(job, total_layer_num=4), slices) == ({}, False)                   # no slice of that layer count: not guessed
    assert gl.job_plate({'gcode_file': 'Benchy.gcode.3mf'}) is None and gl.job_plate({}) is None

SHELF = 'Shelf_with_wall_mount_5_level'
SHELF_PLATES = {2: 801.3, 3: 358.18}           # the two slices of it in the state file on 2026-12-16, by the guard's plate numbers

def shelf_job(**more):
    """An H2D as it reported itself on 2026-12-16: a job of a five-plate project, named after the
    project's plate 1 ("Shelf and mount"), printing /data/Metadata/plate_1.gcode, 625 layers, from B2."""
    b2 = {'id': '1', 'tray_type': 'PETG', 'tray_color': '000000FF', 'tray_info_idx': 'GFG00', 'remain_g': 1000, 'tray_weight': '1000'}
    return dict({'gcode_state': 'RUNNING', 'subtask_name': SHELF + '_Shelf and mount', 'task_id': '1000000001', 'layer_num': 1,
                 'total_layer_num': 625, 'gcode_file': '/data/Metadata/plate_1.gcode', 'mapping': [257], 'ams': {'ams': [{'id': '1', 'tray': [b2]}]}}, **more)

def shelf_plate(no, grams=None):
    return {'layers': 625, 'filaments': [{'slot': 1, 'grams': grams or SHELF_PLATES[no], 'type': 'PETG', 'colour': '#000000', 'fid': 'GFG00', 'nozzle': None}]}

def slice_shelf(no, grams=None):
    plate = shelf_plate(no, grams)
    fg.remember_slice(SHELF, no, plate, kept({1: [0.0] + [plate['filaments'][0]['grams'] / 625] * 625}))

def test_a_job_is_matched_to_its_slice_whatever_plate_the_printer_names(state):
    """2026-12-16: the H2D prints the plate of a five-plate project named after the project's plate 1, and reports
    /data/Metadata/plate_1.gcode. The guard keeps two slices of the project, which it numbered 2 and 3: those are Bambu
    Studio's numbers for its temporary files, counted over every plate it has sliced since it started, not the plate's.
    Both have 625 layers and one filament. The job matched neither: the running print was not counted, and learning
    kept nothing of it. Now it fits both. Until a "Send print job" tells them apart the running print is counted by the
    one that needs most, and which of them it is, is not guessed; the plates offered at the latest send that offered
    either decide. A job that neither fits (another layer count, two filaments) is still not counted."""
    for no in (2, 3): slice_shelf(no)
    job, slices = shelf_job(), fg.load_state()['slices']
    assert gl.owed(job, slices) == ({'B2': pytest.approx(801.3, abs=0.1)}, True) and gl.draws(job, slices, ['B2']) == ({'B2': pytest.approx(801.3, abs=0.1)}, set())
    assert gl.match_slice(job['subtask_name'], 625, slices, ['B2']) is None and gl.paired(job, slices, ['B2']) == (None, [], {'B2'})
    watch = gl.JobWatch('SERIAL', dict(CFG, learn=False)); watch.see(job); watch.see(job)       # followed: the log says why, once
    assert (state / 'guard.log').read_text().count(f'job "{job["subtask_name"]}" (plate 1, 625 layers, 1 filament) is matched to no slice: it fits these alike, '
                                                   'and no "Send print job" told them apart: PETG plate, 625 layers, 358 g; PETG plate, 625 layers, 801 g') == 1
    gl.note_send([(SHELF, 2, shelf_plate(2)), (SHELF, 3, shelf_plate(3))], now=100.0)    # both could go: still alike
    assert gl.paired(job, fg.load_state()['slices'], ['B2'])[0] is None
    gl.note_send([(SHELF, 3, shelf_plate(3))], now=200.0)                                    # sent from a Bambu Studio that had sliced plate 3 alone
    slices = fg.load_state()['slices']
    assert gl.paired(job, slices, ['B2'])[0]['plate'] == 3 and gl.owed(job, slices) == ({'B2': pytest.approx(358.18, abs=0.1)}, True)
    assert gl.draws(job, slices, ['B2']) == ({'B2': pytest.approx(358.18, abs=0.1)}, set())
    gl.note_send([(SHELF, 2, shelf_plate(2))], now=300.0)                                    # then plate 2 was sent: the last send wins
    assert gl.paired(job, fg.load_state()['slices'], ['B2'])[0]['plate'] == 2
    assert gl.owed(dict(job, total_layer_num=600), slices) == ({}, False)                       # what no slice fits is not guessed
    assert gl.owed(dict(job, mapping=[257, 256]), slices) == ({}, False)

def test_a_send_counts_for_the_slice_it_offered_also_when_remembered_after_it(state):
    """Bambu Studio slices a plate and opens "Send print job" at once; the guard remembers the slice once its check and
    its per-layer profile are done, after the dialog has opened. And a plate sliced again after it was sent is told from
    the slice that was sent by its grams."""
    gl.note_send([(SHELF, 3, shelf_plate(3))], now=100.0)
    for no in (2, 3): slice_shelf(no)
    job = shelf_job()
    assert gl.paired(job, fg.load_state()['slices'], ['B2'])[0]['plate'] == 3
    slice_shelf(3, 300.0)                                                                   # plate 3 sliced again, for the next run
    s, pairs, _ = gl.paired(job, fg.load_state()['slices'], ['B2'])
    assert s['filaments'][0]['grams'] == 358.18 and gl.owed(job, fg.load_state()['slices']) == ({'B2': pytest.approx(358.18, abs=0.1)}, True)

def test_the_running_print_is_taken_off_its_spool_first(state, monkeypatch):
    """2026-11-19: a 9-up plate needing 85.3 g of blue was printing at 0 % from C3, read at 105 g. The same plate, sliced
    again for the next run, read "enough"; after the running print C3 held about 20 g, and blue ran dry."""
    fg.remember_slice('Benchy', 1, BLUE, kept({1: [0.0] + [3.2] * 26 + [2.1]}))
    running(monkeypatch, BLUE_JOB); res = fg.evaluate(BLUE, CFG, 'Benchy'); row = res['rows'][0]
    assert row['status'] == 'SHORT' and 'C3 reads 105 g, of which the running print still needs 85 g' in row['note']
    assert row['trays'][0]['grams'] == pytest.approx(19.7) and row['trays'][0]['reads'] == 105 and res['printer']['counted'] is True
    assert 'RUNNING (Benchy, layer 1 of 27): the running print is counted' in fg.report_text(res)
    running(monkeypatch, dict(BLUE_JOB, gcode_state='FINISH')); res = fg.evaluate(BLUE, CFG, 'Benchy'); row = res['rows'][0]
    assert row['status'] == 'TIGHT' and 'reads' not in row['note'] and row['trays'][0]['grams'] == 105 and res['printer']['counted'] is None
    running(monkeypatch, dict(BLUE_JOB, subtask_name='Sent from the phone')); res = fg.evaluate(BLUE, CFG, 'Benchy')
    assert res['rows'][0]['status'] == 'TIGHT' and res['printer']['counted'] is False and 'the guard could not count that print' in fg.report_text(res)
    assert res['rows'][0]['note'].endswith('; a print the guard could not count is drawing on C3')     # a warning stays the warning it is, and says so

def test_the_job_is_named_without_a_figure_the_printer_does_not_give():
    p = {'state': 'RUNNING', 'job': 'Benchy', 'layer': None, 'layers': None, 'percent': None}
    assert fg.job_text(p) == ' (Benchy)' and fg.job_text(dict(p, percent=40)) == ' (Benchy, 40 %)' and fg.job_text(dict(p, job='')) == ''
    assert fg.job_text(dict(p, layer=11, layers=27, percent=40)) == ' (Benchy, layer 11 of 27)' and fg.job_text(dict(p, state='PREPARE', layer=27)) == ' (Benchy, preparing)'

def test_an_entered_amount_is_not_reduced_twice(state, monkeypatch):
    """guard_ledger takes the whole job off an entered amount when the job starts: the running print is not taken off it again."""
    gl.enter('SERIAL', {'label': 'C3', 'type': 'PETG', 'colour': '#101010'}, 400)
    fg.remember_slice('Benchy', 1, SLICE, kept({1: [0.0] + [0.5] * 240, 2: [0.0] + [0.125] * 240}))
    watch = gl.JobWatch('SERIAL', CFG); watch.look(dict(H2D_JOB, gcode_state='IDLE', task_id='10')); watch.look(H2D_JOB)   # the ledger counts the job: 120 g
    running(monkeypatch, H2D_JOB)                                                          # slot 1 (120 g) prints from C3, slot 2 (30 g) from B2
    plate = {'printer_model': 'Bambu Lab H2D', 'time': '', 'layers': 10, 'filaments': [
        {'slot': 1, 'type': 'PETG', 'fid': '', 'colour': '#101010', 'name': 'PETG', 'grams': 100.0, 'nozzle': None},
        {'slot': 2, 'type': 'PLA', 'fid': 'GFA00', 'colour': '#C12E1F', 'name': 'PLA Basic', 'grams': 40.0, 'nozzle': None}]}
    petg, pla = fg.evaluate(plate, CFG, 'Other')['rows']
    assert petg['trays'][0]['grams'] == 280 and not petg['trays'][0]['reserved'] and 'running print' not in petg['note']
    assert pla['trays'][0]['grams'] == 51 and 'B2 reads 81 g, of which the running print still needs 30 g' in pla['note']

def test_a_job_the_ledger_has_not_yet_counted_comes_off_an_entered_amount_at_the_check(state, monkeypatch):
    """An entered 150 g spool, a 120 g job preparing (the ledger counts a job once it runs): the next 100 g plate does not fit."""
    fg.remember_slice('Benchy', 1, dict(PETG_PLATE, filaments=[dict(PETG_PLATE['filaments'][0], grams=120.0)]), kept({1: [0.0, 40.0, 40.0, 40.0]}))
    gl.enter('SERIAL', {'label': 'C3', 'type': 'PETG', 'colour': '#101010'}, 150)
    watch = gl.JobWatch('SERIAL', CFG); watch.look(dict(PETG_JOB, gcode_state='IDLE', task_id='10')); watch.look(PETG_JOB)
    running(monkeypatch, PETG_JOB); res = fg.evaluate(PETG_PLATE, CFG, 'Next plate'); row = res['rows'][0]
    assert row['status'] == 'SHORT' and row['trays'][0]['grams'] == 30 and res['printer']['counted']
    assert 'C3 holds 150 g as entered, of which the running print still needs 120 g' in row['note']
    watch.look(dict(PETG_JOB, gcode_state='RUNNING', layer_num=1)); running(monkeypatch, dict(PETG_JOB, gcode_state='RUNNING', layer_num=1))
    assert fg.evaluate(PETG_PLATE, CFG, 'Next plate')['rows'][0]['trays'][0]['grams'] == 30          # counted now by the ledger: once

def test_an_amount_entered_during_a_print_has_the_rest_of_that_print_taken_off(state, monkeypatch):
    fg.remember_slice('Benchy', 1, dict(PETG_PLATE, filaments=[dict(PETG_PLATE['filaments'][0], grams=120.0)]), kept({1: [0.0, 40.0, 40.0, 40.0]}))
    job = dict(PETG_JOB, gcode_state='RUNNING', layer_num=2)                             # layers 2 and 3 to go: 80 g
    gl.enter('SERIAL', {'label': 'C3', 'type': 'PETG', 'colour': '#101010'}, 150)        # weighed now, mid-print
    running(monkeypatch, job); row = fg.evaluate(PETG_PLATE, CFG, 'Next plate')['rows'][0]
    assert row['trays'][0]['grams'] == 70                                                 # before the ledger has looked: the check takes it off
    watch = gl.JobWatch('SERIAL', CFG); watch.look(job)
    assert fg.load_state()['spools']['SERIAL']['C3']['grams'] == 70 and 'what that print still needs of it, 80 g, taken off' in (state / 'guard.log').read_text()
    row = fg.evaluate(PETG_PLATE, CFG, 'Next plate')['rows'][0]
    assert row['trays'][0]['grams'] == 70 and 'running print' not in row['note']          # and not twice
    gl.enter('SERIAL', {'label': 'C3', 'type': 'PETG', 'colour': '#101010'}, None); gl.enter('SERIAL', {'label': 'C3', 'type': 'PETG', 'colour': '#101010'}, 150)
    phone = dict(job, subtask_name='Sent from the phone', task_id='12')                   # first entered during a print not sliced here: its rest is not known
    watch = gl.JobWatch('SERIAL', CFG); watch.look(phone)
    entry = fg.load_state()['spools']['SERIAL']['C3']; assert entry['stale'] and 'missed' not in entry      # so the amount is out of date
    running(monkeypatch, phone); res = fg.evaluate(PETG_PLATE, CFG, 'Next plate')
    assert res['printer']['counted'] is False and res['rows'][0]['status'] == 'UNKNOWN' and 'could not count that print' in fg.report_text(res)

def test_profiles_are_kept_beside_the_state_file_and_go_with_their_slice(state):
    plate = dict(SLICE, layers=3)
    fg.remember_slice('Benchy', 1, plate, {'layers': {1: [0.0, 40.0, 40.0, 40.0], 2: [0.0, 10.0, 10.0, 10.0]}, 'purge': {1: [0.0, 3.5, 0.0, 0.0], 2: [0.0] * 4}})
    entry = fg.load_state()['slices'][0]
    assert set(entry) == {'title', 'plate', 'layers', 'at', 'filaments', 'profile'} and os.listdir(state / 'profiles') == [entry['profile']]
    assert fg.load_profile(entry) == {1: [0.0, 40.0, 40.0, 40.0], 2: [0.0, 10.0, 10.0, 10.0]} and fg.load_profile(entry, 'purge') == {1: [0.0, 3.5, 0.0, 0.0], 2: [0.0] * 4}
    again = dict(plate, filaments=[{'slot': 1, 'grams': 110.0}, {'slot': 2, 'grams': 30.0}])
    for _ in range(2): fg.remember_slice('Benchy', 1, again, kept({1: [0.0, 30.0, 40.0, 40.0], 2: [0.0, 10.0, 10.0, 10.0]}))   # the plate sliced again, twice alike
    slices = fg.load_state()['slices']                                                    # the earlier slice is kept: a job may be printing from it
    assert len(slices) == 2 and slices[1]['profile'] == entry['profile'] != slices[0]['profile'] and sorted(os.listdir(state / 'profiles')) == sorted(s['profile'] for s in slices)
    for n in range(30): fg.remember_slice(f'Other {n}', 1, plate)                         # thirty newer slices: these drop out
    assert os.listdir(state / 'profiles') == []

def test_a_check_marks_the_printer_looked_at_only_when_that_changes_who_is_followed(state, monkeypatch):
    running(monkeypatch, dict(BLUE_JOB, gcode_state='IDLE'))
    fg.evaluate(BLUE, dict(CFG, learn=False), 'Benchy'); assert 'looked' not in fg.load_state()          # learning off: nobody is followed for it
    fg.evaluate(BLUE, CFG, 'Benchy'); first = fg.load_state()['looked']['SERIAL']
    writes = []; save = fg.save_state; monkeypatch.setattr(fg, 'save_state', lambda st: (writes.append(1), save(st)))
    fg.evaluate(BLUE, CFG, 'Benchy')
    assert fg.load_state()['looked']['SERIAL'] == first and writes == []                                   # again within the minute: no write

def test_what_the_running_print_needs_beyond_its_tray_comes_off_the_next_spool_of_it(state, monkeypatch):
    """C3 reads 20 g and the running print still needs 85 g of it: the AMS goes on with C4, the same filament."""
    fg.remember_slice('Benchy', 1, BLUE, kept({1: [0.0] + [3.2] * 26 + [2.1]}))
    blue = lambda tid, g, colour='0A2989FF': {'id': tid, 'tray_type': 'PLA', 'tray_color': colour, 'tray_info_idx': 'GFA00', 'remain_g': g, 'tray_weight': '1000'}
    job = dict(BLUE_JOB, ams={'ams': [{'id': '2', 'tray': [blue('2', 20), blue('3', 120), blue('0', 500, 'C12E1FFF')]}]})   # C3, C4, and C1 (red)
    running(monkeypatch, job); res = fg.evaluate(BLUE, CFG, 'Benchy'); row = res['rows'][0]
    assert row['status'] == 'SHORT' and row['best'] == pytest.approx(54.7) and {t['label']: t['grams'] for t in row['trays']} == pytest.approx({'C3': 0, 'C4': 54.7})
    assert 'C3 reads 20 g; the running print still needs 85 g: 65 g more than it holds, taken off C4' in row['note']
    assert 'C4 reads 120 g, of which the running print takes 65 g once C3 runs out' in row['note'] and res['printer']['beyond'] == {}
    job = dict(BLUE_JOB, ams={'ams': [{'id': '2', 'tray': [blue('2', 20), blue('0', 500, 'C12E1FFF')]}]})   # no other blue
    running(monkeypatch, job); res = fg.evaluate(BLUE, CFG, 'Benchy')
    assert res['printer']['beyond'] == {'C3': pytest.approx(65.3)} and "it needs 65 g more of C3's filament than the loaded spools hold" in fg.report_text(res)
    assert 'C3 reads 20 g; the running print still needs 85 g: 65 g more than it holds, and no other spool of this filament is loaded' in res['rows'][0]['note']

def test_a_plate_sliced_again_while_it_prints_is_counted_by_the_slice_that_needs_most(state, monkeypatch):
    """A nine-up plate "Part" (225 g) prints at layer 10 of 100 from A1, which reads 300 g, and still needs 205 g. The
    plate is sliced again with four copies (100 g, as many layers) for the next run. The job on the printer may be
    either slice: it is counted by the one that needs most, and the four-up does not fit beside it."""
    part(225.0); job = printing('RUNNING', [spool(0, 300)], layer=10, gcode_file='/data/Metadata/plate_1.gcode')
    assert gl.owed(job, fg.load_state()['slices']) == ({'A1': pytest.approx(204.75)}, True)
    part(100.0); slices = fg.load_state()['slices']
    assert [s['filaments'][0]['grams'] for s in slices] == [100.0, 225.0] and len(os.listdir(state / 'profiles')) == 2
    assert gl.owed(job, slices) == ({'A1': pytest.approx(204.75)}, True) and gl.draws(job, slices, ['A1']) == ({'A1': 225.0}, set())
    running(monkeypatch, job); res = fg.evaluate(needing(100), CFG, 'Part'); row = res['rows'][0]
    assert row['status'] == 'SHORT' and 'A1 reads 300 g, of which the running print still needs 205 g' in row['note'] and res['printer']['counted'] is True
    part(100.0, layers=80)                                                               # sliced again at another layer height: not what the printer runs
    assert gl.owed(job, fg.load_state()['slices']) == ({'A1': pytest.approx(204.75)}, True)

def test_an_entered_amount_is_counted_down_by_the_slice_that_needs_most(state):
    """The nine-up is sent; while the printer prepares it, the plate is sliced again with four copies. The entered
    500 g are counted down by the 225 g the job may take, not by the 100 g of the newer slice."""
    part(225.0); spools = [spool(2)]
    gl.enter('SERIAL', {'label': 'A3', 'type': 'PLA', 'colour': '#101010'}, 500)
    watch = gl.JobWatch('SERIAL', CFG); watch.look(printing('IDLE', spools, task='1')); watch.look(printing('PREPARE', spools, mapping=(2,)))
    part(100.0); watch.look(printing('RUNNING', spools, mapping=(2,), layer=1))
    assert fg.load_state()['spools']['SERIAL']['A3']['grams'] == 275

def test_three_slices_of_a_plate_are_kept_and_none_that_the_job_on_the_printer_may_be(state, monkeypatch):
    """Sliced again, a plate keeps its last three slices that differ, each with its profile; an unchanged re-slice
    takes the place of its like. While the printer has a job on it that a slice fits, that slice is not let go: not
    for a fourth slice of its plate, and not for thirty newer slices of other plates. Once the printer is seen without
    the job, it goes like any other."""
    grams = lambda title='Part': [s['filaments'][0]['grams'] for s in fg.load_state()['slices'] if s['title'] == title]
    for g in (225.0, 100.0, 100.0, 125.0, 150.0): part(g)
    assert grams() == [150.0, 125.0, 100.0] and len(os.listdir(state / 'profiles')) == 3
    job = printing('RUNNING', [spool(0, 300)], layer=10, gcode_file='/data/Metadata/plate_1.gcode')
    running(monkeypatch, job); fg.evaluate(needing(100), CFG, 'Part'); on = fg.load_state()['on']['SERIAL']; assert (on['name'], on['layers']) == ('Part', 100)
    part(175.0); part(200.0); assert grams() == [200.0, 175.0, 150.0, 125.0, 100.0]      # any of them may be on the printer
    for n in range(30): part(10.0, title=f'Other {n}')
    slices = fg.load_state()['slices']
    assert len(slices) == 35 and grams() == [200.0, 175.0, 150.0, 125.0, 100.0] and gl.owed(job, slices) == ({'A1': pytest.approx(182.0)}, True)
    running(monkeypatch, dict(job, gcode_state='FINISH')); fg.evaluate(needing(100), CFG, 'Part'); assert 'SERIAL' not in fg.load_state()['on']
    part(10.0, title='One more'); assert grams() == [] and len(fg.load_state()['slices']) == 30 and len(os.listdir(state / 'profiles')) == 30

def test_the_follower_notes_the_job_on_the_printer_too(state):
    """A printer that is followed has its job noted at every look, also when no check reaches it."""
    part(225.0); gl.enter('SERIAL', {'label': 'A3', 'type': 'PLA', 'colour': '#101010'}, 500)
    watch = gl.JobWatch('SERIAL', dict(CFG, learn=False)); watch.see(printing('RUNNING', [spool(2)], mapping=(2,), layer=1))
    on = fg.load_state()['on']; assert list(on) == ['SERIAL'] and (on['SERIAL']['name'], on['SERIAL']['layers']) == ('Part', 100)
    watch.see(printing('FINISH', [spool(2)], mapping=(2,), layer=100)); assert fg.load_state()['on'] == {}

def test_a_job_is_matched_to_the_project_it_is_named_after(state):
    """"Bracket_v2" (300 g) is sliced and sent; then the project "Bracket" (40 g, as many layers, plate 1) is sliced. The
    job's name also starts with "Bracket_", as a plate of that project would be named, but it is the name of a project
    that was sliced: the job is counted by that one, and an entered 500 g go down by 300 g, not by 40 g. When no slice
    of the project a job is named after fits it, it is not counted by another project's."""
    part(300.0, title='Bracket_v2'); part(40.0, title='Bracket'); slices = fg.load_state()['slices']
    assert gl.match_slice('Bracket_v2', 100, slices)['title'] == 'Bracket_v2' and gl.match_slice('Bracket_v2_lid', 100, slices)['title'] == 'Bracket_v2'
    assert gl.match_slice('Bracket_plate A', 100, slices)['title'] == 'Bracket' and gl.match_slice('Bracket', 100, slices)['title'] == 'Bracket'
    job = printing('RUNNING', [spool(0, 400), spool(2)], name='Bracket_v2', mapping=(0,), layer=1, gcode_file='/data/Metadata/plate_1.gcode')
    assert gl.owed(job, slices) == ({'A1': 300.0}, True)
    gl.enter('SERIAL', {'label': 'A3', 'type': 'PLA', 'colour': '#101010'}, 500)
    watch = gl.JobWatch('SERIAL', CFG); watch.look(dict(job, gcode_state='IDLE', task_id='1')); watch.look(dict(job, mapping=[2]))
    assert fg.load_state()['spools']['SERIAL']['A3']['grams'] == 200
    part(40.0, title='Bracket', layers=50)                                               # "Bracket" at 50 layers: it fits a job of 50 layers, "Bracket_v2" does not
    assert gl.match_slice('Bracket_v2', 50, fg.load_state()['slices']) is None and gl.owed(dict(job, total_layer_num=50), fg.load_state()['slices']) == ({}, False)

def test_a_print_the_guard_cannot_count_leaves_no_row_enough_that_rests_on_its_trays(state, monkeypatch):
    """A 450 g job sent from elsewhere runs from A1, which reads 500 g; A2 holds red, which the job does not use. A
    plate that needs 300 g of A1's filament and 50 g of red: after the job A1 holds about 50 g, and nobody can tell
    the guard so. The red is enough; the other cannot be confirmed, and headline, 'worst' and exit code say that. A
    row that warns already keeps its warning, with the reason added. Without a tray mapping the job may draw on any
    spool."""
    job = printing('RUNNING', [spool(0, 500, fid='GFA00'), spool(1, 400, colour='C12E1F', fid='GFA00')], name='Sent from the phone', layer=10)
    both = lambda grams: dict(needing(grams), filaments=needing(grams)['filaments'] + [dict(needing(50, colour='#C12E1F')['filaments'][0], slot=2)])
    running(monkeypatch, job); res = fg.evaluate(both(300), CFG, 'Next'); black, red = res['rows']
    assert black['status'] == 'UNKNOWN' and black['note'] == 'a print the guard could not count is drawing on A1' and (red['status'], red['note']) == ('OK', '')
    assert res['worst'] == 'UNKNOWN' and res['printer']['counted'] is False and fg.exit_code(res) == 1
    assert fg.headline(res) == 'Enough filament could not be confirmed' and 'the guard could not count that print' in fg.report_text(res)
    black, red = fg.evaluate(both(600), CFG, 'Next')['rows']
    assert black['status'] == 'SHORT' and black['note'] == 'short by 100 g; a print the guard could not count is drawing on A1' and red['status'] == 'OK'
    running(monkeypatch, dict(job, mapping=None))
    assert [(r['status'], r['note']) for r in fg.evaluate(both(300), CFG, 'Next')['rows']] == [
        ('UNKNOWN', 'a print the guard could not count is drawing on A1'), ('UNKNOWN', 'a print the guard could not count is drawing on A2')]
    running(monkeypatch, dict(job, gcode_state='FINISH')); res = fg.evaluate(both(300), CFG, 'Next')
    assert res['worst'] == 'OK' and res['printer']['counted'] is None                    # over: the amounts are the spools' own again

BLACK = dict(type='PLA', colour='#101010', fid='GFA00', nozzle=None)                      # what a slice says of its filament

def test_what_the_running_print_owes_a_tray_that_is_gone_is_taken_off_the_spools_of_its_filament(state, monkeypatch):
    """A job mapped to A1 still needs 300 g. A1 has run out and its spool is taken out: the status lists the tray
    without a material. The AMS goes on from A2, the same filament, which reads 400 g: the 300 g come off A2, as they
    do while the empty spool is still in A1, and a 300 g plate does not fit. Named by the slice's filament, the print
    is counted; when no loaded spool is that filament, or the slice does not say what it is, it is not counted, and
    no spool is good for "enough"."""
    part(300.0, **BLACK); a2, red = spool(1, 400, fid='GFA00'), spool(2, 500, colour='C12E1F', fid='GFA00')
    def check(spools, grams=300, colour='#101010'):
        running(monkeypatch, printing('RUNNING', spools, layer=1)); res = fg.evaluate(needing(grams, colour=colour), CFG, 'Next'); row = res['rows'][0]
        return row['status'], {t['label']: t['grams'] for t in row['trays']}, res['printer']['counted'], row['note']
    assert check([spool(0, 0, fid='GFA00'), a2])[:3] == ('SHORT', {'A2': 100, 'A1': 0}, True)     # the empty spool still in its tray
    status, amounts, counted, note = check([{'id': '0'}, a2])                                      # taken out
    assert (status, amounts, counted) == ('SHORT', {'A2': 100}, True) and 'A2 reads 400 g, of which the running print takes 300 g once A1 runs out' in note
    running(monkeypatch, printing('RUNNING', [{'id': '0'}, spool(1, 100, fid='GFA00')], layer=1)); res = fg.evaluate(needing(50), CFG, 'Next')
    assert res['printer']['beyond'] == {'A1': 200} and "it needs 200 g more of A1's filament than the loaded spools hold" in fg.report_text(res)
    grey = check([{'id': '0'}, spool(1, 400, colour='202020', fid='GFA00')], 100, '#202020')      # no loaded spool is the job's filament: which one it goes on from cannot be told
    assert grey == ('UNKNOWN', {'A2': 400}, False, 'a print the guard could not count is drawing on A2')
    fg.update_state(lambda st: st.pop('slices')); fg.update_state(lambda st: st.pop('on')); part(300.0)   # a slice kept by an earlier guard: it does not say what the filament is
    status, amounts, counted, note = check([{'id': '0'}, a2, red])
    assert (status, amounts, counted, note) == ('UNKNOWN', {'A2': 400}, False, 'a print the guard could not count is drawing on A2')

def test_what_the_running_print_needs_beyond_its_tray_comes_off_its_backup_group_in_the_printers_order(state, monkeypatch):
    """A job on A1 still needs 300 g, and A1 reads 100 g. A2, A3 and A4 hold the same black PLA; the printer pairs A1
    with A3 and A4 (filam_bak), not with A2, the fullest (on the H2D a group is one nozzle's). The 200 g come off A3,
    then A4, in the order the printer lists them. Where it does not report its groups, off the fullest, as before. With
    auto refill off, off none: the print stops when A1 runs out, and the card says why."""
    part(300.0, **BLACK); spools = [spool(0, 100, fid='GFA00'), spool(1, 600, fid='GFA00'), spool(2, 150, fid='GFA00'), spool(3, 400, fid='GFA00')]
    group = dict(home_flag=1 << 10, filam_bak=[1 << 0 | 1 << 2 | 1 << 3])
    def check(**refill):
        running(monkeypatch, printing('RUNNING', spools, layer=1, **refill)); res = fg.evaluate(needing(500), CFG, 'Next')
        return res, {t['label']: t['grams'] for t in res['spools']}, res['rows'][0]['note']
    res, amounts, note = check(**group)
    assert (res['printer']['refill'], res['printer']['groups'], res['printer']['beyond']) == (True, [['A1', 'A3', 'A4']], {})
    assert amounts == {'A1': 0, 'A2': 600, 'A3': 0, 'A4': 350} and res['plan'] == [{'slot': 1, 'tray': 'A2'}]
    assert 'A1 reads 100 g; the running print still needs 300 g: 200 g more than it holds, taken off A3 (150 g) and A4 (50 g)' in note
    assert check()[1] == {'A1': 0, 'A2': 400, 'A3': 150, 'A4': 400}                                 # no groups reported: the guess
    res, amounts, note = check(**dict(group, home_flag=0))
    assert amounts == {'A1': 0, 'A2': 600, 'A3': 150, 'A4': 400} and res['printer']['beyond'] == {'A1': 200}
    assert 'it needs 200 g more than A1 holds, and AMS auto refill is off' in fg.report_text(res)
    assert 'A1 reads 100 g; the running print still needs 300 g: 200 g more than it holds, and AMS auto refill is off' in note
    res, amounts, note = check(home_flag=1 << 10, filam_bak=[1 << 1 | 1 << 2])                      # the printer pairs A1 with none
    assert amounts == {'A1': 0, 'A2': 600, 'A3': 150, 'A4': 400} and res['printer']['beyond'] == {'A1': 200}
    assert 'it needs 200 g more than A1 and the spools the AMS goes on with from it hold' in fg.report_text(res)
    assert 'A1 reads 100 g; the running print still needs 300 g: 200 g more than it holds, and the printer pairs no other spool with it' in note

def test_what_the_running_print_owes_a_tray_of_unknown_amount_is_taken_off_the_spools_of_its_filament(state, monkeypatch):
    """The job's tray, A1, has no tag and no entered amount; the print still needs 300 g of it. How much of that A1
    holds cannot be told: all of it is taken off A2, the same filament, which the AMS goes on with. The card does not
    say that the running print needs more than is loaded: nobody knows that."""
    part(300.0, **BLACK); spools = [spool(0, fid='GFA00'), spool(1, 400, fid='GFA00')]
    running(monkeypatch, printing('RUNNING', spools, layer=1)); res = fg.evaluate(needing(200), CFG, 'Next'); row = res['rows'][0]
    assert row['status'] == 'SHORT' and {t['label']: t['grams'] for t in row['trays']} == {'A2': 100, 'A1': None} and res['printer']['counted'] is True
    assert 'A2 reads 400 g, of which the running print takes 300 g once A1 runs out' in row['note'] and 'A1 holds an unknown amount more' in row['note']
    running(monkeypatch, printing('RUNNING', [spool(0, fid='GFA00')], layer=1)); res = fg.evaluate(needing(200), CFG, 'Next')
    assert res['printer']['beyond'] == {} and res['rows'][0]['status'] == 'UNKNOWN'

def test_a_slice_is_remembered_with_what_it_says_of_its_filaments(state):
    plate = fg.parse_plate(gcode())
    fg.remember_slice('Benchy', 1, plate)
    assert fg.load_state()['slices'][0]['filaments'] == [{'slot': 1, 'grams': 9.99, 'type': 'PLA', 'colour': '#0A2989', 'fid': 'GFA00', 'nozzle': None},
                                                         {'slot': 3, 'grams': 10.87, 'type': 'PLA', 'colour': '#C12E1F', 'fid': 'GFA00', 'nozzle': None}]

def test_a_job_counted_on_a_tray_that_is_gone_makes_the_entered_spools_of_its_filament_out_of_date(state):
    """The guard starts while a job mapped to A1 runs on, A1 empty and taken out: the print has gone on from another
    spool, and how much of it cannot be told. The amount entered for A2, the same filament, is out of date when the
    job is counted; A3, another material, keeps its amount. When the slice does not say what the filament is, every
    amount is out of date."""
    spools = [{'id': '0'}, spool(1, fid='GFA00'), spool(2, typ='PETG')]; book = lambda: fg.load_state()['spools']['SERIAL']
    def counted():
        gl.enter('SERIAL', {'label': 'A2', 'type': 'PLA', 'colour': '#101010'}, 1000); gl.enter('SERIAL', {'label': 'A3', 'type': 'PETG', 'colour': '#101010'}, 400)
        watch = gl.JobWatch('SERIAL', CFG); watch.look(printing('IDLE', spools, task='1')); watch.look(printing('RUNNING', spools, task=str(time.time()), layer=40))
        return {label: bool(entry.get('stale')) for label, entry in book().items()}
    part(300.0, **BLACK); assert counted() == {'A2': True, 'A3': False} and book()['A3']['grams'] == 400
    assert "out of date: A2, which the print may go on from: A1's amount is not known" in (state / 'guard.log').read_text()
    part(300.0); assert counted() == {'A2': True, 'A3': True}

def test_the_running_print_is_taken_off_a_reading_by_what_the_reading_falls(state):
    """In ten prints C3's reading has fallen 1.10 g for every gram sliced; the guard counts by 1.094, drawn to the
    printer's. C3 reads 700 g and the print running still needs 500 g sliced: its reading will fall by 547 g, not by
    500 g. A plate of 150.7 g, whose own need is counted by that rate, does not fit the 153 g left; taken off in sliced
    grams it read "enough" on 200 g. An amount entered by hand loses the sliced grams as before, and so does a reading
    with learning off."""
    record = lambda at: {'at': at, 'job': f'J{at:g}', 'sound': True, 'whole': True, 'before': 402.0, 'start': 400.0, 'end': 402.0 - (1.10 * 99 + 2.0), 'layer0': 1.0,
                         'sliced': {'from': 1, 'to': None, 'printed': 99.0, 'purge': 0.0}, 'spool': {}, 'fed': None, 'score': {'n': 100.0, 'fell': 1.10 * 99 + 2.0, 'learned': 100.0, 'applied': 100.0}}
    trays = [tray('C3', 700.0, weight=1000.0), dict(tray('A1', 700.0, colour='#101010'), entered=1.0)]; owed = {'C3': 500.0, 'A1': 500.0}
    learned = gn.corrections('S', trays, {'S': {'C3': {'jobs': [record(float(i)) for i in range(10)]}}}, CFG); rho = learned['C3']['rho']
    assert rho == pytest.approx(1.094, abs=0.0005) and 'A1' not in learned
    c3, a1 = fg.credit([dict(t) for t in trays], owed, learned, 'J')
    assert c3['grams'] == pytest.approx(700 - 500 * rho) and c3['owes'] == c3['reserved'] == pytest.approx(500 * rho) and c3['reads'] == 700 and a1['grams'] == 200
    row = fg.assess(fil(150.7), [c3], CFG)
    assert row['status'] == 'SHORT' and row['best'] == pytest.approx(152.96, abs=0.01) and 'C3 reads 700 g, of which the running print still needs 547 g' in row['note']
    assert [t['grams'] for t in fg.credit([dict(t) for t in trays], owed, None, 'J')] == [200, 200]

# ---- issue 44: a slice made, or sent, after a job started is not what it prints

def ONE(grams): return {'layers': 100, 'filaments': [{'slot': 1, 'grams': grams}]}

def cut(plate, grams, made=None):
    """Plate `plate` of the project "Part", sliced to need `grams` in 100 layers."""
    fg.remember_slice('Part', plate, ONE(grams), kept({1: [0.0] + [grams / 100] * 100}), made=made)

def beside_the_print(monkeypatch, **job):
    """A 100 g plate checked while "Part" prints at layer 10 of 100 from A1, which reads 300 g: (its result, was the print counted?)."""
    running(monkeypatch, printing('RUNNING', [spool(0, 300)], layer=10, **job)); res = fg.evaluate(needing(100), CFG, 'Other')
    return res['rows'][0]['status'], res['printer']['counted']

def test_a_send_after_the_print_started_does_not_change_how_it_is_counted(state, monkeypatch):
    """225 g of plate 1 print. Plate 2 of the project (40 g, as many layers) is sliced and "Send print job" opens for it
    alone: the running print was counted by plate 2, 36 g instead of 205 g, and a 100 g plate was "enough"."""
    cut(1, 225.0); gl.note_send([('Part', 1, ONE(225.0))])
    assert beside_the_print(monkeypatch) == ('SHORT', True)
    cut(2, 40.0); gl.note_send([('Part', 2, ONE(40.0))])
    assert beside_the_print(monkeypatch) == ('SHORT', True)

def test_two_sends_that_may_each_have_started_the_print_count_the_one_that_needs_most(state, monkeypatch):
    """Both plates were sent before the guard first looked at the printer: which of them prints cannot be told."""
    cut(1, 225.0); gl.note_send([('Part', 1, ONE(225.0))], now=1000.0); cut(2, 40.0); gl.note_send([('Part', 2, ONE(40.0))], now=2000.0)
    assert beside_the_print(monkeypatch) == ('SHORT', True)

def test_the_send_after_the_printer_was_last_free_is_the_one_that_started_the_print(state, monkeypatch):
    cut(1, 40.0); gl.note_send([('Part', 1, ONE(40.0))], now=1000.0)
    running(monkeypatch, printing('FINISH', [spool(0, 300)])); fg.evaluate(needing(100), CFG, 'Other')       # the printer is free
    cut(2, 225.0); gl.note_send([('Part', 2, ONE(225.0))])
    assert beside_the_print(monkeypatch) == ('SHORT', True)
    assert gl.match_slice('Part', 100, fg.load_state()['slices'], ['A1'], fg.load_state()['on']['SERIAL'])['plate'] == 2     # and learning knows which

def test_a_print_that_ran_before_the_guard_watched_is_not_counted_by_a_later_slice(state, monkeypatch):
    """The 225 g slice was made and sent with no guard running. The guard starts, and the plate is sliced again at 40 g:
    the running print was counted by that slice, and a 100 g plate was "enough"."""
    fg.update_state(lambda st: st.__setitem__('since', time.time()))                            # what the guard notes as it starts
    running(monkeypatch, printing('RUNNING', [spool(0, 300)], layer=5)); gl.look_at_printers(CFG)
    cut(1, 40.0)
    assert beside_the_print(monkeypatch) == ('UNKNOWN', False)
    assert 'before the guard watched' in gl.unmatched(dict(printing('RUNNING', [spool(0, 300)], layer=5), **{gl.NOTED: fg.load_state()['on']['SERIAL']}), fg.load_state()['slices'])

def test_a_print_the_guard_saw_start_is_still_counted_after_the_guard_is_started_again(state, monkeypatch):
    fg.update_state(lambda st: st.__setitem__('since', time.time() - 100))
    running(monkeypatch, printing('IDLE', [spool(0, 300)])); gl.look_at_printers(CFG)
    cut(1, 225.0); assert beside_the_print(monkeypatch) == ('SHORT', True)
    fg.update_state(lambda st: st.__setitem__('since', time.time() + 1)); cut(1, 40.0, made=time.time() + 5)
    assert beside_the_print(monkeypatch) == ('SHORT', True)

def test_a_printer_that_names_every_job_alike_rules_out_no_slice(state, monkeypatch):
    """In LAN-only mode every job has the key 0: a job seen before may have been followed by another of the same name."""
    cut(1, 40.0); assert beside_the_print(monkeypatch, task='0') == ('OK', True)
    cut(1, 225.0); assert beside_the_print(monkeypatch, task='0') == ('SHORT', True)

def test_a_send_that_was_not_kept_lets_the_earlier_ones_go(state, monkeypatch):
    """With checks paused the dialog opens for plate 1 and nothing of it is kept: the earlier send of plate 2 no longer says what prints."""
    cut(1, 225.0); cut(2, 40.0); gl.note_send([('Part', 2, ONE(40.0))]); gl.sends_unknown()
    assert beside_the_print(monkeypatch) == ('SHORT', True)

def test_a_slice_made_again_unchanged_keeps_the_time_it_was_first_made(state):
    cut(1, 225.0, made=1000.0); cut(1, 225.0, made=5000.0)
    assert [s['made'] for s in fg.load_state()['slices']] == [1000.0]

@pytest.mark.parametrize('ams', ([], 'x', {'ams': [{'id': None, 'tray': None}]}, {'ams': [{'id': 'x', 'tray': [{}]}]}, {'ams': [{'id': '0', 'tray': [{'id': None, 'tray_type': 'PLA'}]}]}))
def test_a_report_whose_trays_cannot_be_read_does_not_cost_the_note_of_its_job(state, ams):
    status = {'gcode_state': 'RUNNING', 'subtask_name': 'Part', 'task_id': '5', 'ams': ams}; gl.note_job('SERIAL', status); assert fg.load_state()['on']['SERIAL']['name'] == 'Part' and status[gl.NOTED]['held']
