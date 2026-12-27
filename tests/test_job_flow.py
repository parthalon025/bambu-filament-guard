"""Issue 44 through the running guard's own paths: Guard.check_newest at the dialog, JobWatch.see, real temp G-code."""
import os
import pytest
import filament_guard as fg
import guard_ledger as gl
import guard_ui
from helpers import CFG, e, running, needing, printing, spool, sliced
from test_job_matching import Clock, clock, look, guard_starts    # noqa: F401 (clock is a fixture)

pytestmark = pytest.mark.windows

A1 = {'label': 'A1', 'type': 'PLA', 'colour': '#101010'}
def body(g): return [x for n in (1, 2, 3) for x in (f'M73 L{n}', f'G1 X1 E{e(g / 3)}')]
def write(path, g, t):
    text = sliced(['M83', 'T0'] + body(g), f'{g:.2f}', used='1', types='PLA', colours='#101010', ids='', fmap='1'); path.write_text(text); os.utime(path, (t, t))

@pytest.fixture
def studio(state, tmp_path, monkeypatch, clock):
    s = tmp_path / 'sess'; (s / 'Metadata').mkdir(parents=True); (s / 'origin.txt').write_text('C:/x/Part.3mf', encoding='utf-8')
    monkeypatch.setattr(fg, 'temp_gcodes', lambda: [str(p) for p in (s / 'Metadata').glob('.77.*.gcode')])
    monkeypatch.setattr(guard_ui, 'visible', lambda h: True)
    g = fg.Guard(dict(CFG), type('Root', (), {'quit': None})(), standing=False)
    monkeypatch.setattr(g, 'later', lambda work, then, otherwise=None: work())      # at once, and no card
    monkeypatch.setattr(g, 'deliver', lambda *a, **k: True)
    class S: pass
    x = S(); x.guard, x.meta, x.clock = g, s / 'Metadata', clock
    def cut(n, grams, take=True):
        p = x.meta / f'.77.{n - 1}.gcode'; write(p, grams, clock.t); clock.on(4)
        if take: g.take_slice(str(p), fg.plate_at(str(p)))
        return p
    x.cut = cut
    return x

def st(s, layer, task, n=3, a1=300, name='Part'): return printing(s, [spool(0, a1)], layer=layer, layers=n, task=task, name=name)
def other(mp, status):
    running(mp, status); r = fg.evaluate(needing(100), CFG, 'Other'); return r['rows'][0]['status'], r['printer']['counted']

@pytest.mark.parametrize('task,early', [('0', 3), ('2', 0), ('2', 3)], ids=['LAN-only', 'layers-later', 'control-cloud'])
def test_whole_flow(studio, monkeypatch, task, early):
    """Plate 1 (225 g) is sent; while it prints or is prepared, plate 2 (40 g) is sliced and the dialog opens for it alone."""
    c, w = studio.clock, gl.JobWatch('SERIAL', dict(CFG)); guard_starts(); now = [st('IDLE', 0, task, 0, name='')]
    monkeypatch.setattr(w, 'mark_followed', lambda at: None)
    def go(seconds):
        for _ in range(seconds // 3): c.on(3); w.see(now[0])
    running(monkeypatch, now[0]); go(3)
    p = studio.cut(1, 225.0); studio.guard.check_newest(77, beside=5)
    go(90)                                                                   # the trays are picked, the file is uploaded
    now[0] = st('PREPARE', 0, task, early); running(monkeypatch, now[0]); go(60)
    if early == 3: now[0] = st('RUNNING', 1, task); running(monkeypatch, now[0]); go(30)
    p.unlink()                                                               # plate 2 alone is offered (issue 44)
    studio.cut(2, 40.0); studio.guard.check_newest(77, beside=6); go(6)
    now[0] = st('RUNNING', 1, task); go(6)
    assert other(monkeypatch, now[0]) == ('SHORT', True)

def test_plate_sent_before_its_slice_is_remembered(studio, monkeypatch):
    """Sliced before at 40 g. "Slice all": the guard still checks the plates before this one when it is sent at 225 g."""
    c, w = studio.clock, gl.JobWatch('SERIAL', dict(CFG, learn=False)); guard_starts(); tr = lambda s, l, t, n=3: printing(s, [spool(0)], layer=l, layers=n, task=t)
    running(monkeypatch, tr('IDLE', 0, '1', 0)); gl.enter('SERIAL', A1, 300.0); c.on(3); w.see(tr('IDLE', 0, '1', 0))
    studio.cut(1, 40.0); c.on(300); w.see(tr("IDLE", 0, "1", 0))
    p = studio.cut(1, 225.0, take=False); studio.guard.check_newest(77, beside=5); c.on(20); w.see(tr('RUNNING', 1, '2'))
    studio.guard.take_slice(str(p), fg.plate_at(str(p))); c.on(3); w.see(tr('RUNNING', 1, '2'))
    b = fg.load_state()['spools']['SERIAL']['A1']; print(b['grams'], b.get('stale'))
    assert b.get('stale') or b['grams'] <= 75.0

@pytest.mark.parametrize('second_dialog_after', [30, 90], ids=['control-30s', '90s'])
def test_dialog_for_the_next_plate_before_the_printer_reports_the_job(studio, monkeypatch, second_dialog_after):
    """The owner's H2D reports PREPARE 115 s after Send (bambu-print-loop/REFERENCE.md). In that time the next plate is
    sliced and its dialog opened (and closed again). A cloud job, its layer count right from its first report."""
    c, w = studio.clock, gl.JobWatch('SERIAL', dict(CFG)); guard_starts(); idle = st('FINISH', 3, '1', name='Old')
    entered = lambda s: dict(s)
    def go(seconds, s):
        for _ in range(seconds // 3): c.on(3); w.see(s)
    running(monkeypatch, idle); go(6, idle)
    p = studio.cut(1, 225.0); studio.guard.check_newest(77, beside=5)
    go(second_dialog_after - 6, idle); p.unlink(); studio.cut(2, 40.0); studio.guard.check_newest(77, beside=6)
    go(115 - second_dialog_after, idle)
    job = st('PREPARE', 0, '2'); go(12, job); job = st('RUNNING', 1, '2'); go(3600, job)
    print({k: round(v - c.t) if isinstance(v, float) else v for k, v in fg.load_state()['on']['SERIAL'].items()})
    assert other(monkeypatch, job) == ('SHORT', True)
