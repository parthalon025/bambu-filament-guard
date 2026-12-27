"""Which slice a running job was printed from, whatever the order of slices, sends and what the printer reports (issue 44, and the
review before 1.5.0). A1 reads 300 g, the job is a 225 g plate, and the plate checked needs 100 g: "enough" is wrong each time."""
import time
import pytest
import filament_guard as fg
import guard_ledger as gl
import guard_ui
from helpers import CFG, kept, running, needing, printing, spool

def ONE(g, layers=100): return {'layers': layers, 'filaments': [{'slot': 1, 'grams': g}]}
def cut(plate, g, made=None, layers=100, title='Part'):
    fg.remember_slice(title, plate, ONE(g, layers), kept({1: [0.0] + [g / layers] * layers}), made=made)

class Clock:
    def __init__(self, mp): self.t = time.time(); mp.setattr(time, 'time', lambda: self.t)
    def on(self, s): self.t += s
@pytest.fixture
def clock(monkeypatch): return Clock(monkeypatch)

def check(mp, status, need=100):
    running(mp, status); r = fg.evaluate(needing(need), CFG, 'Other'); assert not r['error'], r['error']
    return r['rows'][0]['status'], r['printer']['counted']
def run(layer=10, layers=100, state='RUNNING', **k): return printing(state, [spool(0, 300)], layer=layer, layers=layers, **k)
def look(status): gl.note_job('SERIAL', dict(status))
def guard_starts(): fg.update_state(lambda st: st.__setitem__('since', time.time()))

# LAN-only printer (task_id 0), issue 44 case 1
def test_lan_only_later_send_no_clear(state, monkeypatch, clock):
    cut(1, 225.0); gl.note_send([('Part', 1, ONE(225.0))]); clock.on(30)
    assert check(monkeypatch, run(task='0')) == ('SHORT', True)
    clock.on(600); cut(2, 40.0); gl.note_send([('Part', 2, ONE(40.0))])
    assert check(monkeypatch, run(task='0')) == ('SHORT', True)

def test_lan_only_later_send_printer_seen_free_while_dialog_was_open(state, monkeypatch, clock):
    guard_starts(); look(run(state='IDLE', task='0'))
    cut(1, 225.0); clock.on(5); gl.note_send([('Part', 1, ONE(225.0))])
    for _ in range(30): clock.on(3); look(run(state='IDLE', task='0'))       # 90 s: trays picked, file uploaded
    clock.on(3); look(run(layer=0, task='0')); assert check(monkeypatch, run(task='0')) == ('SHORT', True)
    clock.on(600); cut(2, 40.0); gl.note_send([('Part', 2, ONE(40.0))])
    assert check(monkeypatch, run(task='0')) == ('SHORT', True)

# the layer count of a job becomes known after it is first seen
@pytest.mark.parametrize('early', [0, None, 57])
def test_layer_count_comes_later_send_during_prepare(state, monkeypatch, clock, early):
    guard_starts(); look(run(state='IDLE')); clock.on(70)
    cut(1, 225.0); gl.note_send([('Part', 1, ONE(225.0))]); clock.on(20)
    look(run(state='PREPARE', layer=0, layers=early))                         # the job is on the printer
    clock.on(60); cut(2, 40.0); gl.note_send([('Part', 2, ONE(40.0))]); clock.on(30)
    assert check(monkeypatch, run(layer=1)) == ('SHORT', True)

def test_control_layer_count_constant(state, monkeypatch, clock):
    guard_starts(); look(run(state='IDLE')); clock.on(70)
    cut(1, 225.0); gl.note_send([('Part', 1, ONE(225.0))]); clock.on(20)
    look(run(state='PREPARE', layer=0)); clock.on(60); cut(2, 40.0); gl.note_send([('Part', 2, ONE(40.0))]); clock.on(30)
    assert check(monkeypatch, run(layer=1)) == ('SHORT', True)

def test_layer_count_comes_later_unseen_job(state, monkeypatch, clock):
    cut(1, 40.0); clock.on(1000)                                              # known from an earlier session
    guard_starts(); look(run(state='PREPARE', layer=0, layers=0)); clock.on(60)   # sliced (225 g) and sent with no guard
    assert fg.load_state()['on']['SERIAL'].get('unseen')
    assert check(monkeypatch, run(layer=1)) == ('UNKNOWN', False)

def test_layer_count_comes_later_entered_amount(state, monkeypatch, clock):
    A1 = {'label': 'A1', 'type': 'PLA', 'colour': '#101010'}; st = lambda s, l, n: printing(s, [spool(0)], layer=l, layers=n)
    guard_starts(); gl.enter('SERIAL', A1, 300.0); w = gl.JobWatch('SERIAL', dict(CFG, learn=False)); clock.on(3)
    w.see(dict(st('IDLE', 0, 0), task_id='1', subtask_name='Old')); clock.on(70)
    cut(1, 225.0); gl.note_send([('Part', 1, ONE(225.0))]); clock.on(20); w.see(st('PREPARE', 0, 0))
    clock.on(60); cut(2, 40.0); gl.note_send([('Part', 2, ONE(40.0))]); clock.on(3); w.see(st('RUNNING', 1, 100))
    e = fg.load_state()['spools']['SERIAL']['A1']; print(e)
    assert e.get('stale') or e['grams'] <= 75.0

# reprint
def test_reprint_from_the_printer(state, monkeypatch, clock):
    guard_starts(); look(run(state='IDLE'))
    cut(1, 225.0); clock.on(2); gl.note_send([('Part', 1, ONE(225.0))]); clock.on(20); look(run(task='1')); clock.on(3600); look(run(state='FINISH', task='1'))
    cut(2, 40.0); clock.on(2); gl.note_send([('Part', 2, ONE(40.0))]); clock.on(20); look(run(task='2')); clock.on(3600); look(run(state='FINISH', task='2'))
    clock.on(600); look(run(state='FINISH', task='2')); clock.on(5)
    assert check(monkeypatch, run(task='3')) == ('SHORT', True)               # plate 1 again, from the printer's screen or Handy

# dialog whose plates cannot be found
def test_dialog_without_temp_gcode(state, monkeypatch, clock):
    cut(1, 225.0); cut(2, 40.0); gl.note_send([('Part', 2, ONE(40.0))])
    monkeypatch.setattr(fg, 'temp_gcodes', lambda: [])
    g = fg.Guard(dict(CFG), type('Root', (), {'quit': None})(), standing=False); g.ticks = 1
    monkeypatch.setattr(guard_ui, 'send_dialogs', lambda: {5: 77}); monkeypatch.setattr(gl, 'followed', lambda cfg: [])
    g.look_around(); st = fg.load_state(); assert 'sent' not in st and not any(s.get('sent') for s in st['slices'])
    clock.on(10); assert check(monkeypatch, run()) == ('SHORT', True)

# SLICING
def test_slicing_state_is_a_job(state, monkeypatch, clock):
    assert check(monkeypatch, run(state='SLICING', layer=0, name='From Handy')) == ('UNKNOWN', False)
def test_control_prepare_unknown_job(state, monkeypatch, clock):
    assert check(monkeypatch, run(state='PREPARE', layer=0, name='From Handy')) == ('UNKNOWN', False)

# check with no guard running
def test_check_while_no_guard_runs(state, monkeypatch, clock):
    guard_starts(); cut(1, 40.0); look(run(state='IDLE')); clock.on(600)      # then Quit in the menu
    fg.update_state(lambda st: st.__setitem__('until', time.time())); clock.on(1800)   # as the guard notes when it ends
    assert check(monkeypatch, run(layer=1)) == ('UNKNOWN', False)

def test_check_while_no_guard_runs_then_guard_starts(state, monkeypatch, clock):
    guard_starts(); cut(1, 40.0); look(run(state='IDLE')); clock.on(600); fg.update_state(lambda st: st.__setitem__('until', time.time())); clock.on(1800); check(monkeypatch, run(layer=1))
    clock.on(5); guard_starts(); running(monkeypatch, run()); gl.look_at_printers(CFG)
    assert check(monkeypatch, run()) == ('UNKNOWN', False)

# the send offers a plate that is not yet (or never) among the slices kept
def test_send_offers_unremembered_slice(state, monkeypatch, clock):
    guard_starts(); look(run(state='IDLE')); cut(1, 40.0); clock.on(3600); look(run(state='IDLE'))
    clock.on(5); gl.note_send([('Part', 1, dict(ONE(225.0), made=time.time()))]); clock.on(20)
    assert check(monkeypatch, run(layer=1))[0] != 'OK'

# a second send before the job shows
def test_two_sends_with_free_look_between(state, monkeypatch, clock):
    guard_starts(); look(run(state='IDLE')); cut(1, 225.0); cut(2, 40.0); clock.on(3)
    gl.note_send([('Part', 1, ONE(225.0))])
    for _ in range(25): clock.on(3); look(run(state='IDLE'))
    gl.note_send([('Part', 2, ONE(40.0))]); clock.on(3)
    assert check(monkeypatch, run(layer=0)) == ('SHORT', True)

# stale layer count while preparing
def test_prepare_with_the_layer_count_of_the_job_before(state, monkeypatch, clock):
    guard_starts(); look(run(state='IDLE')); cut(2, 40.0, layers=50); cut(1, 225.0); clock.on(5)
    gl.note_send([('Part', 1, ONE(225.0))]); clock.on(5)
    assert check(monkeypatch, run(state='PREPARE', layer=50, layers=50))[0] != 'OK'
