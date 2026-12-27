"""The guard comes and goes with Bambu Studio: the listener, the guard's end, Windows' switch for its start (issue 45)."""
import os
import threading
import time

import pytest

import filament_guard as fg
import guard_ledger as gl
import guard_ui
import guard_update
from helpers import CFG, gcode, printing, running, spool

pytestmark = pytest.mark.windows

def listener(monkeypatch, state, looks, runs=lambda: False):
    """listen() on a list of what each look finds: is Bambu Studio open? After the last it is asked to stop. Returns the
    commands it started, each with the number of the look."""
    started, at = [], [0]
    monkeypatch.setattr(fg, 'sole_guard', lambda name=fg.MUTEX: 0); monkeypatch.setattr(fg, 'studio_open', lambda: looks[at[0]]); monkeypatch.setattr(fg, 'guard_runs', runs)
    monkeypatch.setattr(guard_update.Updater, 'look', lambda self, idle: None)
    monkeypatch.setattr(fg, 'spawn', lambda cmd, folder: started.append((at[0], cmd[2:])))
    def sleep(s):
        at[0] += 1
        if at[0] == len(looks): (state / 'stop').write_text('')
    monkeypatch.setattr(fg.time, 'sleep', sleep)
    assert fg.listen() == 0
    return started

def test_the_guard_is_started_each_time_bambu_studio_opens(state, monkeypatch):
    """Also when it is open already as the listener starts. The first guard says that it runs; the next ones do not."""
    assert listener(monkeypatch, state, [False, True, True, False, True]) == [(1, ['watch']), (4, ['watch', '--no-start-line'])]
    (state / 'stop').unlink(); assert listener(monkeypatch, state, [True, True]) == [(0, ['watch'])]

def test_a_guard_that_was_quit_stays_away_until_bambu_studio_is_next_opened(state, monkeypatch):
    """No guard runs at any look, as after Quit in the icon's menu: it is not started again while Bambu Studio stays open."""
    assert [at for at, _ in listener(monkeypatch, state, [True] * 6 + [False, True])] == [0, 7]

def test_the_listener_goes_on_after_an_error_and_says_it_once(state, monkeypatch):
    calls = []
    def odd(): calls.append(1); raise OSError('no windows')
    monkeypatch.setattr(guard_update.Updater, 'look', lambda self, idle: False)
    monkeypatch.setattr(fg, 'sole_guard', lambda name=fg.MUTEX: 0); monkeypatch.setattr(fg, 'studio_open', odd)
    monkeypatch.setattr(fg.time, 'sleep', lambda s: len(calls) == 3 and (state / 'stop').write_text(''))
    assert fg.listen() == 0 and len(calls) == 3 and (state / 'guard.log').read_text().count('no windows') == 1

def test_a_second_listener_leaves_at_once(state, monkeypatch):
    monkeypatch.setattr(fg, 'sole_guard', lambda name=fg.MUTEX: None)
    assert fg.listen() == 0 and not (state / 'guard.pid').exists()

def followed(monkeypatch, listens=True):
    """A guard whose clock and Bambu Studio are the test's: (guard, look(is it open, seconds later))."""
    clock = [1000.0]; monkeypatch.setattr(fg.time, 'monotonic', lambda: clock[0]); monkeypatch.setattr(fg, 'listening', lambda: listens)
    guard = fg.Guard(dict(CFG), type('Root', (), {'quit': None})(), standing=False)
    def look(is_open, later=0): clock[0] += later; guard.go_with_studio(is_open); return guard.stopping.is_set()
    return guard, look

def test_the_guard_ends_when_bambu_studio_has_closed_and_not_when_it_was_started_again_at_once(state, monkeypatch):
    guard, look = followed(monkeypatch)
    assert not look(True) and not look(False, 5) and not look(False, 8) and not look(True, 1)       # back after 9 s
    assert not look(False, 60) and not look(False, 9) and look(False, 2) and guard.closed

def test_a_guard_started_without_the_listener_stays(state, monkeypatch):
    """"watch" by hand, or a shortcut of an earlier version: nothing would start it again with Bambu Studio."""
    guard, look = followed(monkeypatch, listens=False)
    assert not look(True) and not look(False, 5) and not look(False, 500)

def test_the_guard_stays_for_the_print_it_follows_and_goes_when_it_is_over(state, monkeypatch):
    guard, look = followed(monkeypatch); busy = [True]
    guard.jobs['SERIAL'] = type('Job', (), {'at_work': lambda self: busy[0]})()
    look(True); assert not look(False, 1) and not look(False, 3600) and not look(False, 3600)
    busy[0] = False; assert look(False, 3)
    assert (state / 'guard.log').read_text().count('goes when the print it follows is over') == 1

def test_a_follower_is_at_work_while_the_printer_prints_until_the_record_is_closed(state, monkeypatch):
    """At work: printing; finished and its end reading not taken yet. Not: free, or not heard of for ten minutes."""
    watch = gl.JobWatch('SERIAL', dict(CFG, learn=True)); monkeypatch.setattr(watch, 'is_alive', lambda: True); now = time.time()
    watch.see(printing('IDLE', [spool(0, 300)])); assert not watch.at_work()
    watch.see(printing('RUNNING', [spool(0, 300)], layer=1)); assert watch.at_work() and not watch.at_work(now + gl.GAP + 60)
    watch.see(printing('FINISH', [spool(0, 290)], layer=100)); assert watch.at_work()                  # its record waits for the end reading
    watch.recorder.job = None; assert not watch.at_work()
    monkeypatch.setattr(watch, 'is_alive', lambda: False); watch.printing = time.time(); assert not watch.at_work()

def test_bambu_studio_opened_while_the_guard_was_ending_gets_a_guard(state, monkeypatch):
    """The listener saw it open while the old guard still held its mutex, and started none."""
    started = []
    monkeypatch.setattr(fg, 'sole_guard', lambda: 0); monkeypatch.setattr(guard_ui, 'make_root', lambda: None); monkeypatch.setattr(guard_ui, 'Tray', lambda guard: None)
    monkeypatch.setattr(fg.Guard, 'watch_slices', lambda guard: None); monkeypatch.setattr(fg, 'guard_runs', lambda: False); monkeypatch.setattr(fg, 'spawn', lambda cmd, folder: started.append(cmd[2:]))
    for closed, is_open, starts in ((True, True, 1), (True, False, 0), (False, True, 0)):              # the last: it was quit
        monkeypatch.setattr(fg.Guard, 'loop', lambda guard: setattr(guard, 'closed', closed)); monkeypatch.setattr(fg, 'studio_open', lambda: is_open)
        started.clear(); assert fg.watch() == 0 and len(started) == starts

def test_a_stop_asked_for_while_the_guard_starts_ends_it(state, monkeypatch):
    """The guard took the flag for one left over from long ago and removed it; the listener ended and the guard stayed."""
    monkeypatch.setattr(fg, 'sole_guard', lambda: 0); monkeypatch.setattr(guard_ui, 'make_root', lambda: pytest.fail('it started'))
    (state / 'stop').write_text(''); monkeypatch.setattr(fg, 'listening', lambda: False)                 # the listener has gone already
    assert fg.watch() == 0 and (state / 'stop').exists()
    os.utime(state / 'stop', (1000.0, 1000.0)); monkeypatch.setattr(fg, 'listening', lambda: True); assert fg.watch() == 0

def test_a_flag_left_over_from_long_ago_does_not_stop_a_guard(state, monkeypatch):
    class Reached(Exception): pass
    def root(): raise Reached
    monkeypatch.setattr(fg, 'sole_guard', lambda: 0); monkeypatch.setattr(guard_ui, 'make_root', root); monkeypatch.setattr(fg, 'listening', lambda: False)
    (state / 'stop').write_text(''); os.utime(state / 'stop', (1000.0, 1000.0)); fg.watch()
    assert not (state / 'stop').exists() and 'Reached' in (state / 'guard.log').read_text()

def test_unticked_and_ticked_again_at_once_a_listener_runs(state, tmp_path, monkeypatch):
    """The old listener was still there at the tick, so none was started; then it read that it was to end."""
    lnk, switch, started = shortcut(monkeypatch, tmp_path, ON); listens = [True]; monkeypatch.setattr(fg, 'listening', lambda: listens[0]); monkeypatch.setattr(fg.time, 'sleep', lambda s: listens.__setitem__(0, False))
    guard = fg.Guard(dict(CFG), type('Root', (), {'quit': None})(), standing=False)
    guard.toggle_autostart(); guard.toggle_autostart()
    for t in threading.enumerate():
        if t is not threading.current_thread() and t.daemon and not isinstance(t, gl.JobWatch): t.join(2)
    assert not (state / 'stop-listening').exists() and started == ['listen']

def test_a_shortcut_of_an_earlier_version_is_renewed(state, tmp_path, monkeypatch):
    """Files updated without "install": the shortcut starts the guard itself, which then stays on after Bambu Studio."""
    lnk, switch, started = shortcut(monkeypatch, tmp_path, ON); monkeypatch.setattr(fg, 'listening', lambda: False); made = []; monkeypatch.setattr(fg, 'make_shortcut', lambda: made.append(1))
    monkeypatch.setattr(fg, 'shell_link', lambda path: ('pythonw.exe', '"C:\\a b\\filament_guard.py" listen', fg.HERE)); fg.renew_shortcut(); assert made == started == []
    monkeypatch.setattr(fg, 'shell_link', lambda path: ('pythonw.exe', '"C:\\a b\\filament_guard.py" watch', fg.HERE)); fg.renew_shortcut(); assert made == [1] and started == ['listen']

def test_stop_waits_for_an_update_under_way(state, monkeypatch):
    """The exchange stops and starts the listener itself: "stop" in the middle of it said "was not running", and then one ran."""
    left = [3]; monkeypatch.setattr(fg, 'held_by_one', lambda name: name == fg.UPDATING and left[0] > 0); monkeypatch.setattr(fg.time, 'sleep', lambda s: left.__setitem__(0, left[0] - 1))
    monkeypatch.setattr(fg, 'is_running', lambda: (left[0] == 0 or pytest.fail('asked too early')) and False)
    assert fg.stop() == 'not running'

def shortcut(monkeypatch, tmp_path, value):
    """This copy's Startup shortcut, with Windows' switch for it at `value`: (the shortcut, the switch, what was started)."""
    lnk, switch, started = tmp_path / 'Bambu Filament Guard.lnk', [value], []
    lnk.write_text(''); monkeypatch.setattr(fg, 'STARTUP_LNK', str(lnk)); monkeypatch.setattr(fg, 'shortcut_folder', lambda: fg.HERE)
    monkeypatch.setattr(fg, 'make_shortcut', lambda: lnk.write_text('')); monkeypatch.setattr(fg, '_STARTS', [None, False])
    def approval(new=None):
        if new is not None: switch[0] = new
        return switch[0]
    monkeypatch.setattr(fg, 'approval', approval); monkeypatch.setattr(fg, 'spawn', lambda cmd, folder: started.append(cmd[2]))
    return lnk, switch, started

OFF, ON = bytes([3] + [0] * 11), bytes([2] + [0] * 11)

def test_a_start_switched_off_in_task_manager_is_said(state, tmp_path, monkeypatch, capsys):
    """From 2026-12-23 the guard did not run: its Startup app was switched off. "status" said that it starts automatically."""
    shortcut(monkeypatch, tmp_path, OFF); monkeypatch.setattr(fg, 'is_running', lambda: False)
    assert fg.main(['status']) == 0 and 'starts automatically: no, switched off in Task Manager' in capsys.readouterr().out and fg.starts_here() is False
    assert fg.selftest(CFG)[0][0] is False                                                             # no Bambu Studio here: its other lines are not reached
    fg.approval(ON); assert fg.main(['status']) == 0 and 'starts automatically: yes' in capsys.readouterr().out and fg.starts_here() is True
    monkeypatch.setattr(fg, 'approval', lambda new=None: None); assert not fg.switched_off()              # Windows has no entry for it: on

def test_the_menus_tick_switches_the_start_on_and_off_at_once(state, tmp_path, monkeypatch):
    lnk, switch, started = shortcut(monkeypatch, tmp_path, OFF); listens = [False]; monkeypatch.setattr(fg, 'listening', lambda: listens[0])
    guard = fg.Guard(dict(CFG), type('Root', (), {'quit': None})(), standing=False)
    guard.toggle_autostart(); assert switch[0] == ON and started == ['listen'] and lnk.exists()
    listens[0] = True; guard.toggle_autostart(); assert not lnk.exists() and (state / 'stop-listening').exists()
    listens[0] = False; assert listener(monkeypatch, state, [False]) == [] and not (state / 'stop-listening').exists()

def test_plates_sliced_before_the_guard_started_are_remembered_without_a_card(state, tmp_path, monkeypatch):
    """With the time their G-code was written, for the open Bambu Studio alone."""
    meta = tmp_path / 'Metadata'; meta.mkdir(); ours, gone = meta / '.77.0.gcode', meta / '.88.0.gcode'
    for f in (ours, gone): f.write_text(gcode()); os.utime(f, (5000.0, 5000.0))
    monkeypatch.setattr(fg, 'temp_gcodes', lambda: [str(ours), str(gone)]); monkeypatch.setattr(guard_ui, 'studio_windows', lambda *a: {77: 1})
    guard = fg.Guard(dict(CFG), type('Root', (), {'quit': None})(), standing=False); guard.catch_up(fg.Watcher())
    assert [s['made'] for s in fg.load_state()['slices']] == [5000.0] and guard.todo.empty()

@pytest.mark.parametrize('how', ['paused', 'at_send'])
def test_a_send_that_is_not_checked_lets_the_sends_kept_go(state, monkeypatch, how):
    fg.update_state(lambda st: st.__setitem__('sent', [{'at': 1.0, 'plates': []}]))
    guard = fg.Guard(dict(CFG, at_send=how != 'at_send'), type('Root', (), {'quit': None})(), standing=False); guard.paused = how == 'paused'; guard.ticks = 1
    monkeypatch.setattr(guard_ui, 'send_dialogs', lambda: {5: 77}); monkeypatch.setattr(gl, 'followed', lambda cfg: [])
    guard.look_around(); assert 'sent' not in fg.load_state()

def starting(monkeypatch, status, **cfg):
    """A guard that has just started, its look at the printer not ended yet: (guard, look, answer). answer(): the printer
    answers `status` and the look ends. Followers run without a link to the printer."""
    running(monkeypatch, status); told = threading.Event()
    monkeypatch.setattr(fg, 'read_status', lambda *a, **k: (told.wait(10), status)[1])
    monkeypatch.setattr(gl.JobWatch, 'run', lambda self: self.stopped.wait(10))
    clock = [1000.0]; monkeypatch.setattr(fg.time, 'monotonic', lambda: clock[0]); monkeypatch.setattr(fg, 'listening', lambda: True)
    guard = fg.Guard(dict(CFG, **cfg), type('Root', (), {'quit': None})(), standing=False); guard.look_at_printers()
    def look(later=0): clock[0] += later; guard.go_with_studio(False); return guard.stopping.is_set()
    def answer(): told.set(); guard.looking.join(10); assert not guard.looking.is_alive()
    return guard, look, answer

@pytest.fixture
def jobs():
    """The guards whose followers are ended after the test."""
    guards = []
    yield guards
    for guard in guards:
        for job in guard.jobs.values(): job.stopped.set(); job.join(2)

def test_a_print_that_ran_before_the_guard_started_is_followed_when_bambu_studio_closes_at_once(state, monkeypatch, jobs):
    """2026-12-27, on the H2D: nothing marked the printer as printing and no check had looked at it, so the guard ended."""
    guard, look, answer = starting(monkeypatch, printing('RUNNING', [spool(0, 300)], layer=5), learn=True); jobs.append(guard)
    assert not look() and not look(60)                                      # what the printer prints is not known yet
    answer(); assert gl.followed(guard.cfg) == ['SERIAL'] and not look(1) and guard.jobs['SERIAL'].at_work()

def test_a_follower_started_before_the_look_ended_holds_the_guard_too(state, monkeypatch, jobs):
    """One for an entered amount: it has not heard the printer yet."""
    gl.enter('SERIAL', {'label': 'A1', 'type': 'PLA', 'colour': '#101010'}, 500)
    guard, look, answer = starting(monkeypatch, printing('RUNNING', [spool(0)], layer=5), learn=False); jobs.append(guard)
    guard.follow(); assert not guard.jobs['SERIAL'].at_work()
    answer(); assert not look() and not look(60)

@pytest.mark.parametrize('status, learn', [('RUNNING', False), ('IDLE', True), ('FINISH', True)])
def test_with_nothing_to_record_the_guard_goes_once_the_look_has_ended(state, monkeypatch, jobs, status, learn):
    guard, look, answer = starting(monkeypatch, printing(status, [spool(0, 300)], layer=5), learn=learn); jobs.append(guard)
    assert not look() and not look(60)
    answer(); assert look(1) and guard.closed

def test_a_follower_that_finds_the_printer_free_takes_back_the_mark_of_the_look(state, monkeypatch):
    watch = gl.JobWatch('SERIAL', dict(CFG, learn=True))                    # made before the look marked the printer
    running(monkeypatch, printing('RUNNING', [spool(0, 300)])); gl.look_at_printers(CFG); assert fg.load_state()['printing']['SERIAL']
    watch.see(printing('IDLE', [spool(0, 300)])); assert fg.load_state()['printing']['SERIAL'] == 0

def test_the_guard_looks_at_the_printers_before_it_looks_for_bambu_studio(state, monkeypatch):
    seen = []
    monkeypatch.setattr(fg, 'sole_guard', lambda: 0); monkeypatch.setattr(guard_ui, 'make_root', lambda: None); monkeypatch.setattr(guard_ui, 'Tray', lambda guard: None)
    monkeypatch.setattr(fg.Guard, 'watch_slices', lambda guard: None); monkeypatch.setattr(gl, 'look_at_printers', lambda cfg: seen.append('asked'))
    monkeypatch.setattr(fg.Guard, 'loop', lambda guard: (guard.looking.join(5), seen.append('loop')))
    (state / 'config.json').write_text('{"auto_update": true}'); guard_update.keep(off=True)
    monkeypatch.setattr(fg, 'Guard', type('Seen', (fg.Guard,), {'__init__': lambda self, cfg, *a, **k: (seen.append(cfg['auto_update']), super(type(self), self).__init__(cfg, *a, **k))[1]}))
    assert fg.watch() == 0 and seen == [False, 'asked', 'loop']                # the tick is off: updates were turned off where config.json could not be written
