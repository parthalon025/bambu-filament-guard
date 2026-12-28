"""A spool's own tag before the user (guard_tagcard): the card's Tag tab, its buttons and what they do, and the `tag` command. The
reader and the tag on it are stand-ins (fake_reader.py); the card is a real one, and a machine without a screen skips it."""
import json
import pathlib
import time

import pytest

import filament_guard as fg
import guard_ledger as gl
import guard_tag as ot
import guard_tagcard as tc
from fake_reader import Ntag, plug
from helpers import CFG, kept, needing, part, printing, running, spool as loaded
from test_guard_reader import flipper

UID = '04A7B862C21B90'

NAMES = gl.GONE

def page(*path):
    """A page of the documentation."""
    return pathlib.Path(__file__).parent.parent.joinpath(*path).read_text(encoding='utf-8')
def says(tag): return ot.decode_tag(tag.area())
def book(serial='SERIAL'): return fg.load_state().get('spools', {}).get(serial, {})

def on_tag(tag, grams=742.5, at='2026-12-16T19:00:00Z', colour='101010', **guard):
    """Puts a spool on a tag, as a vendor or a phone would have."""
    data = ot.build_tag({'material': 'PLA', 'weight': 1000, 'color_1': colour, 'manufacturer': 'Polar Filament'}, ot.GuardRecord(remaining_g=grams, remaining_at=at, **guard), require=False)
    tag.memory[16:16 + len(data)] = data
    return tag

@pytest.fixture
def h2d(monkeypatch):
    """The printer: A1 holds black PLA it cannot measure, A2 white PLA it reads at 655 g, A3 black PETG it cannot measure."""
    status = printing('IDLE', [loaded(0), loaded(1, 655, colour='FFFFFF'), loaded(2, typ='PETG')])
    running(monkeypatch, status); return status

def print_part(status, watch, task):
    watch.see(dict(status, gcode_state='IDLE')); watch.see(dict(status, gcode_state='RUNNING', task_id=task)); watch.see(dict(status, gcode_state='FINISH', task_id=task))


NO_LEARNING = dict(CFG, learn=False)

def held(label='A1', typ='PLA'): return {'label': label, 'type': typ, 'colour': '#101010'}
def follow(h2d, serial='SERIAL'):
    """(the follower of a printer, a look at it in this state)."""
    watch = gl.JobWatch(serial, NO_LEARNING); return watch, lambda state, task='2', **more: watch.see(dict(h2d, gcode_state=state, task_id=task, **more))
def verdict(grams): return fg.evaluate(needing(grams), NO_LEARNING, 'Plate')['rows'][0]['status']
def used(): return [p['g'] for p in gl.tag_note(UID).get('used', [])]
def tray_out(h2d):
    """The status with no spool in A1."""
    return {'ams': {'ams': [{'id': '0', 'tray': [{'id': '0', 'state': 0}, *h2d['ams']['ams'][0]['tray'][1:]]}]}}
def taken_out(h2d, see, state='FINISH', task='2', **more):
    for _ in range(3): see(state, task, **tray_out(h2d), **more)
    assert 'A1' not in book()
def a_minute_ago(serial='SERIAL'):
    """The running job was first seen, and its slice made, a minute earlier than it was, and each kept print two: a tag's date has whole seconds."""
    def change(st):
        for k in ('at', 'held'): st['on'][serial][k] -= 60
        for s in st['slices']: s['at'] -= 300
        for p in [p for m in st.get('tags', {}).get(UID, {}).get('known', {}).values() for p in m.get('used', [])]: p['at'] -= 120
    fg.update_state(change)
def erase(tag): tag.memory[16:20] = bytes.fromhex('0300FE00')       # as a phone app does: the message's length is 0, what was behind it stays

def during_the_wait(reader, tag, then):
    """Lays the tag on the reader only after then() has happened while the guard waits for it."""
    look, done = reader.SCardGetStatusChangeW, []
    def wait(*args):
        if reader.waits == 1 and not done: done.append(1); then()
        return look(*args)
    reader.tag, reader.waits, reader.arrives, reader.SCardGetStatusChangeW = None, 0, (2, tag), wait


# ---------------------------------------------------------------- the command

def tag(capsys, *args):
    code = fg.main(['tag', *args]); out = capsys.readouterr(); return code, out.out.strip()

def test_tag_read_says_what_is_on_it_and_writes_nothing(monkeypatch, capsys):
    t = on_tag(Ntag(), dry_cycles=2, dried_on='2026-12-10', cost=24.99, currency='USD'); plug(monkeypatch, t)
    code, out = tag(capsys, 'read')
    assert code == 0 and f'NTAG215, number {UID}' in out and 'PLA, Polar Filament' in out and 'The tag says 742 g were left on 16 Dec' in out
    assert 'Dried 2 times, last on 2026-12-10 · 24.99 USD' in out and t.written() == []
    code, out = tag(capsys, 'read', '--json'); held = json.loads(out)
    assert code == 0 and (held['number'], held['type'], held['state'], held['left_g'], held['prints_since']) == (UID, 'NTAG215', 'spool', 742.5, [])

def test_the_command_says_why_not_and_exits_with_3(monkeypatch, capsys, tmp_path):
    assert tag(capsys, 'read') == (3, 'no tag reader is connected')
    assert json.loads(tag(capsys, 'read', '--json')[1]) == {'error': 'no tag reader is connected'}
    reader = plug(monkeypatch); assert tag(capsys, 'read', '--wait', '0') == (3, 'no tag was laid on the reader within 0 seconds')
    waits = reader.waits
    for args in (['write'], ['write', '--prints', '--dried'], ['write', '--grams', '-4'], ['write', '--grams', 'nan'], ['file', 'x.bin', '--prints'], ['file', 'x.bin', '--save', 'y.bin']):
        assert tag(capsys, *args)[0] == 3, args
    assert reader.waits == waits                                                       # a command line that asks for nothing asks no reader either
    assert tag(capsys, 'file', str(tmp_path / 'none.bin'))[0] == 3
    for args in (['tag'], ['tag', 'read', '--bogus']):
        with pytest.raises(SystemExit) as e: fg.main(args)
        assert e.value.code == 3

def test_a_tag_goes_from_weighed_to_printed_from_and_back(state, h2d, monkeypatch, capsys):
    """A weighed amount written to a new tag, a print counted, the tag read again, the print written: at no step does a
    figure come back that the spool no longer holds."""
    t = Ntag(); plug(monkeypatch, t); part(85.3)
    gl.enter('SERIAL', {'label': 'A1', 'type': 'PLA', 'colour': '#101010'}, 742.5)
    code, out = tag(capsys, 'write', '--from', 'A1'); assert code == 0 and 'written to the tag and read back' in out, out
    assert (says(t).guard.remaining_g, says(t).guard.claimed_g, says(t).fields['material'], says(t).fields['color_1']) == (742.5, 742.5, 'PLA', '101010FF')
    assert book()['A1']['tag'] == UID and says(t).guard.prints is None
    print_part(h2d, gl.JobWatch('SERIAL', CFG), '2'); assert book()['A1']['grams'] == pytest.approx(657.2)
    before = t.area(); code, out = tag(capsys, 'read', '--into', 'a1')
    assert code == 0 and '1 print since took 85 g: 657 g are left. It is not on the tag yet.' in out and book()['A1']['grams'] == pytest.approx(657.2)
    assert t.area() == before and len(gl.tag_note(UID)['used']) == 1                    # read, and still nothing written of it
    code, out = tag(capsys, 'write', '--prints'); assert code == 0, out
    assert (says(t).guard.remaining_g, says(t).guard.delivered_g, says(t).guard.prints) == (657.2, 85.3, 1) and gl.tag_note(UID) == {}
    assert tag(capsys, 'write', '--prints') == (3, 'no print was counted for this spool since its tag was written')
    assert tag(capsys, 'read', '--into', 'A1')[0] == 0 and book()['A1']['grams'] == 657.2

def test_a_print_counted_while_the_tag_is_written_stays_to_be_written(state, h2d, monkeypatch, capsys):
    t = on_tag(Ntag()); reader = plug(monkeypatch, t); part(50.0); tag(capsys, 'read', '--into', 'A1')
    watch = gl.JobWatch('SERIAL', CFG); print_part(h2d, watch, '2'); raw, late = t.raw, []
    def taken(command):
        if command[0] == 0xA2 and not late: late.append(1); print_part(h2d, watch, '3')
        return raw(command)
    t.raw = taken; assert tag(capsys, 'write', '--prints')[0] == 0 and late
    assert says(t).guard.remaining_g == 692.5 and [p['g'] for p in gl.tag_note(UID)['used']] == [50.0]

def test_a_drying_and_a_weighed_amount_go_on_the_tag(state, h2d, monkeypatch, capsys):
    t = on_tag(Ntag(), dry_cycles=1, dried_on='2026-12-10'); plug(monkeypatch, t)
    assert tag(capsys, 'write', '--dried', '2026-12-24')[0] == 0 and (says(t).guard.dry_cycles, says(t).guard.dried_on, says(t).guard.remaining_at) == (2, '2026-12-24', '2026-12-16T19:00:00Z')
    assert tag(capsys, 'write', '--dried', 'soon') == (3, "'soon' is no day: write it like 2026-12-24")
    assert tag(capsys, 'write', '--grams', '700')[0] == 0 and says(t).guard.remaining_g == 700 and says(t).guard.remaining_at != '2026-12-16T19:00:00Z'
    code, out = tag(capsys, 'write', '--from', 'A3', '--grams', '500')
    assert code == 3 and 'the tag is PLA, the tray holds PETG' in out and says(t).fields['material'] == 'PLA'    # another spool's tag is not taken over

def test_the_printers_own_reading_is_not_replaced_by_a_tag(state, h2d, monkeypatch, capsys):
    t = on_tag(Ntag()); plug(monkeypatch, t)
    code, out = tag(capsys, 'read', '--into', 'A2'); assert code == 3 and 'the printer measures A2 itself' in out and not book()
    assert tag(capsys, 'write', '--from', 'A2')[0] == 0 and says(t).guard.remaining_g == 655

def test_a_write_cut_short_is_recognised_said_and_finished(state, h2d, monkeypatch, capsys):
    t = on_tag(Ntag()); reader = plug(monkeypatch, t); part(85.3); tag(capsys, 'read', '--into', 'A1'); print_part(h2d, gl.JobWatch('SERIAL', CFG), '2')
    reads = len(reader.apdus); reader.takes = 2 * reads + 2                              # gone two pages into the write
    code, out = tag(capsys, 'write', '--prints'); assert code == 3 and 'cut short after' in out, out
    reader.tag = t; code, out = tag(capsys, 'read')
    assert code == 0 and 'A write to this tag was cut short' in out and 'left' not in out                   # no amount is made of it
    assert tag(capsys, 'read', '--into', 'A1')[0] == 3 and tag(capsys, 'write', '--from', 'A1')[0] == 3 and len(gl.tag_note(UID)['used']) == 1
    assert tag(capsys, 'write', '--again')[0] == 0 and says(t).guard.remaining_g == 657.2 and gl.tag_note(UID) == {}
    assert tag(capsys, 'write', '--again') == (3, 'no write to this tag was cut short')

def test_a_new_tags_write_that_was_cut_short_and_finished_ties_the_tray_to_it(state, h2d, monkeypatch, capsys):
    """Tied only by a write that went through at once, the tray's next print was not kept, and the tag read again gave it back."""
    t = Ntag(); reader = plug(monkeypatch, t); part(300.0); gl.enter('SERIAL', held(), 742.5)
    reads = len(tc.guard_reader.read(0).memory) and len(reader.apdus); reader.takes = 2 * reads + 10
    assert tag(capsys, 'write', '--from', 'A1')[0] == 3
    reader.tag = t; assert tag(capsys, 'write', '--again')[0] == 0 and book()['A1']['tag'] == UID
    print_part(h2d, gl.JobWatch('SERIAL', NO_LEARNING), '2'); assert used() == [300.0]
    assert tag(capsys, 'read', '--into', 'A1')[0] == 0 and book()['A1']['grams'] == 442.5 and verdict(600) == 'SHORT'

def test_a_print_counted_between_a_cut_write_and_its_finish_is_kept(state, h2d, monkeypatch, capsys):
    t = Ntag(); reader = plug(monkeypatch, t); part(300.0); gl.enter('SERIAL', held(), 742.5)
    tc.guard_reader.read(0); reader.takes = 2 * len(reader.apdus) + 10; assert tag(capsys, 'write', '--from', 'A1')[0] == 3
    print_part(h2d, gl.JobWatch('SERIAL', NO_LEARNING), '2')
    reader.tag = t; assert tag(capsys, 'write', '--again')[0] == 0 and says(t).guard.remaining_g == 742.5 and used() == [300.0]

@pytest.mark.parametrize('new', (True, False))
def test_a_print_counted_while_the_write_waits_for_its_tag_is_in_the_amount(state, h2d, monkeypatch, capsys, new):
    t = Ntag() if new else on_tag(Ntag()); reader = plug(monkeypatch, t); part(300.0)
    if new: gl.enter('SERIAL', held(), 742.5)
    else: tag(capsys, 'read', '--into', 'A1')
    _, see = follow(h2d); see('IDLE', '1'); during_the_wait(reader, t, lambda: see('RUNNING', layer_num=1))
    assert tag(capsys, 'write', '--from', 'A1')[0] == 0
    assert says(t).guard.remaining_g == 442.5 and used() == [] and book()['A1']['tag'] == UID
    see('RUNNING', layer_num=50); see('FINISH'); assert tag(capsys, 'read', '--into', 'A1')[0] == 0 and book()['A1']['grams'] == 442.5

def test_a_tag_read_in_late_in_a_print_is_checked_without_the_whole_print(state, h2d, monkeypatch, capsys):
    """No guard follows the printer: the check itself has to know that the tag is from before the print."""
    plug(monkeypatch, on_tag(Ntag())); part(300.0); h2d.update(gcode_state='RUNNING', layer_num=90)
    assert tag(capsys, 'read', '--into', 'A1')[0] == 0; row = fg.evaluate(needing(600.0), NO_LEARNING, 'Plate')['rows'][0]
    assert row['status'] == 'SHORT' and 'A1 holds 742 g as read from its tag, of which the running print takes 300 g' in row['note']
    see = follow(h2d)[1]; see('RUNNING', layer_num=90); assert book()['A1']['grams'] == 442.5 and verdict(600) == 'SHORT'

def test_on_a_lan_only_printer_a_second_print_of_the_same_name_comes_off_too(state, h2d, monkeypatch, capsys):
    t = on_tag(Ntag()); plug(monkeypatch, t); part(300.0); tag(capsys, 'read', '--into', 'A1'); gl.enter('SERIAL', held('A3', 'PETG'), 500.0)
    see = follow(h2d)[1]; see('IDLE', '0'); see('RUNNING', '0', layer_num=1); see('FINISH', '0')
    out = {'ams': {'ams': [{'id': '0', 'tray': [{'id': '0', 'state': 0}, *h2d['ams']['ams'][0]['tray'][1:]]}]}}
    for _ in range(3): see('FINISH', '0', **out)
    assert 'A1' not in book(); see('IDLE', '0'); see('RUNNING', '0', layer_num=1); h2d.update(gcode_state='RUNNING', task_id='0', layer_num=1)
    assert tag(capsys, 'read', '--into', 'A1')[0] == 0; see('RUNNING', '0', layer_num=2)
    assert book()['A1']['grams'] == pytest.approx(142.5, abs=3.1) and verdict(400) == 'SHORT'     # 742.5 less twice 300, but for the one layer it had printed
    assert tag(capsys, 'read', '--into', 'A1')[0] == 0; see('RUNNING', '0', layer_num=3)
    assert book()['A1']['grams'] == pytest.approx(142.5, abs=3.1)                              # and that run is known as counted

def test_a_print_of_the_same_name_on_another_lan_only_printer_is_another_print(state, h2d):
    contents = says(on_tag(Ntag())); part(300.0)
    ot.enter_reading('ONE', held(), contents, uid=UID); one = follow(h2d, 'ONE')[1]
    one('IDLE', '0'); one('RUNNING', '0', layer_num=1); one('FINISH', '0')
    gl.enter('TWO', held('A3', 'PETG'), 500.0); two = follow(h2d, 'TWO')[1]; two('IDLE', '0'); two('RUNNING', '0', layer_num=1)
    assert ot.enter_reading('TWO', held(), contents, uid=UID) == 442.5
    two('RUNNING', '0', layer_num=2); assert book('TWO')['A1']['grams'] == pytest.approx(142.5, abs=3.1)

def test_an_erased_tag_given_to_another_spool_forgets_the_old_one(state, h2d, monkeypatch, capsys):
    t = on_tag(Ntag()); plug(monkeypatch, t); part(300.0); tag(capsys, 'read', '--into', 'A1'); see = follow(h2d)[1]
    see('IDLE', '1'); see('RUNNING'); see('FINISH'); assert used() == [300.0]
    erase(t); gl.enter('SERIAL', held('A3', 'PETG'), 900.0); assert tag(capsys, 'write', '--from', 'A3')[0] == 0
    assert gl.tag_note(UID) == {} and 'tag' not in book()['A1'] and book()['A3']['tag'] == UID
    see('RUNNING', '3'); see('FINISH', '3')                                                 # A1 prints on: none of the tag's spool
    assert used() == [] and tag(capsys, 'write', '--prints')[0] == 3 and says(t).guard.remaining_g == 900

def test_an_erased_tag_is_free_for_a_weighed_spool_while_the_old_one_prints(state, h2d, monkeypatch, capsys):
    t = on_tag(Ntag()); plug(monkeypatch, t); part(300.0); tag(capsys, 'read', '--into', 'A1'); see = follow(h2d)[1]; see('IDLE', '1'); see('RUNNING', layer_num=1)
    erase(t); h2d.update(gcode_state='RUNNING', layer_num=1); assert tag(capsys, 'write', '--from', 'A3', '--grams', '900')[0] == 0 and says(t).guard.remaining_g == 900

def test_the_same_job_started_anew_comes_off_a_tag_read_in_during_it(state, h2d, monkeypatch, capsys):
    """Its number is that of the run before, whose print is kept for the tag."""
    plug(monkeypatch, on_tag(Ntag())); part(300.0); tag(capsys, 'read', '--into', 'A1'); gl.enter('SERIAL', held('A3', 'PETG'), 500.0); see = follow(h2d)[1]
    see('IDLE', '1'); see('RUNNING', layer_num=1); see('FINISH'); gl.enter('SERIAL', held(), None); see('IDLE'); see('RUNNING', layer_num=1)
    assert tag(capsys, 'read', '--into', 'A1')[0] == 0; see('RUNNING', layer_num=2); assert book()['A1']['grams'] == pytest.approx(142.5, abs=3.1)

def test_a_tag_is_not_written_from_a_tray_whose_spool_was_changed_during_the_wait(state, h2d, monkeypatch, capsys):
    t = Ntag(); reader = plug(monkeypatch, t); gl.enter('SERIAL', held(), 742.5); during_the_wait(reader, t, lambda: gl.enter('SERIAL', held(typ='PETG'), 300.0))
    code, out = tag(capsys, 'write', '--from', 'A1'); assert code == 3 and 'A1 holds another spool now' in out and t.written() == []

def test_a_finish_the_tag_refused_can_be_tried_again(state, h2d, monkeypatch, capsys):
    t = Ntag(); reader = plug(monkeypatch, t); gl.enter('SERIAL', held(), 742.5); tc.guard_reader.read(0); reader.takes = 2 * len(reader.apdus) + 10
    assert tag(capsys, 'write', '--from', 'A1')[0] == 3; reader.tag = t; t.nak = set(range(4, 130))
    code, out = tag(capsys, 'write', '--again'); assert code == 3 and 'Nothing was written' in out
    t.nak = set(); assert tag(capsys, 'write', '--again')[0] == 0 and says(t).guard.remaining_g == 742.5

def test_a_write_that_never_reached_the_tag_does_not_hold_it_once_it_is_erased(state, h2d, monkeypatch, capsys):
    t = on_tag(Ntag()); reader = plug(monkeypatch, t); tc.guard_reader.read(0); reader.takes = 2 * len(reader.apdus)      # gone ahead of the first page
    code, out = tag(capsys, 'write', '--dried'); assert code == 3 and 'cut short after 0' in out and t.written() == []
    reader.tag = t; assert 'The tag says 742 g' in tag(capsys, 'read')[1]; erase(t)
    gl.enter('SERIAL', held('A3', 'PETG'), 900.0); assert tag(capsys, 'write', '--from', 'A3')[0] == 0 and says(t).guard.remaining_g == 900

def test_a_refused_write_leaves_the_trays_the_tags_they_had(state, h2d, monkeypatch, capsys):
    t = Ntag(); plug(monkeypatch, t); gl.enter('SERIAL', held(), 742.5); gl.enter('SERIAL', held('A3', 'PETG'), 500.0, source='tag', tag='04AA')
    t.nak = {5}; assert tag(capsys, 'write', '--from', 'A3')[0] == 3 and book()['A3']['tag'] == '04AA'
    assert tag(capsys, 'write', '--from', 'A1')[0] == 3 and 'tag' not in book()['A1']

def test_a_tag_written_during_a_print_and_read_back_has_that_print_off_once(state, h2d, monkeypatch, capsys):
    t = on_tag(Ntag()); plug(monkeypatch, t); part(300.0); tag(capsys, 'read', '--into', 'A1'); see = follow(h2d)[1]
    see('IDLE', '1'); see('RUNNING', layer_num=1); h2d.update(gcode_state='RUNNING', layer_num=1)
    for way in (['--prints'], ['--from', 'A1'], ['--dried']):
        assert tag(capsys, 'write', *way)[0] == 0 and tag(capsys, 'read', '--into', 'A1')[0] == 0; see('RUNNING', layer_num=2)
        assert (book()['A1']['grams'], used(), says(t).guard.remaining_g, says(t).guard.prints) == (442.5, [], 442.5, 1), way
    see('FINISH'); see('RUNNING', '3', layer_num=1); assert used() == [300.0]                 # the next print is another

def test_a_new_tag_written_during_a_print_and_read_back_has_that_print_off_once(state, h2d, monkeypatch, capsys):
    t = Ntag(); plug(monkeypatch, t); part(300.0); gl.enter('SERIAL', held(), 742.5); see = follow(h2d)[1]; see('IDLE', '1'); see('RUNNING', layer_num=1); h2d.update(gcode_state='RUNNING', layer_num=1)
    assert tag(capsys, 'write', '--from', 'A1')[0] == 0 and tag(capsys, 'read', '--into', 'A1')[0] == 0; see('RUNNING', layer_num=2)
    assert (book()['A1']['grams'], used()) == (442.5, [])

def test_an_amount_typed_for_a_tags_spool_during_its_print_does_not_keep_the_print_twice(state, h2d, monkeypatch, capsys):
    plug(monkeypatch, on_tag(Ntag())); part(300.0); tag(capsys, 'read', '--into', 'A1'); see = follow(h2d)[1]; see('IDLE', '1'); see('RUNNING', layer_num=1)
    gl.enter('SERIAL', held(), 740.0); see('RUNNING', layer_num=2); assert used() == [300.0]

def test_a_measured_trays_amount_is_what_the_running_print_will_leave(state, h2d, monkeypatch, capsys):
    t = Ntag(); plug(monkeypatch, t); part(300.0); h2d.update(gcode_state='RUNNING', layer_num=1, mapping=[1])
    assert tag(capsys, 'write', '--from', 'A2')[0] == 0 and says(t).guard.remaining_g == 355
    h2d.update(subtask_name='Not sliced here'); code, out = tag(capsys, 'write', '--from', 'A2')
    assert code == 3 and 'a print the guard cannot count is drawing on A2' in out and says(t).guard.remaining_g == 355

def test_a_measured_trays_reading_is_taken_with_the_tag_on_the_reader(state, h2d, monkeypatch, capsys):
    t = Ntag(); reader = plug(monkeypatch, t); part(300.0)
    during_the_wait(reader, t, lambda: h2d.update(gcode_state='RUNNING', layer_num=1, mapping=[1]))
    assert tag(capsys, 'write', '--from', 'A2')[0] == 0 and says(t).guard.remaining_g == 355

def test_a_weighed_amount_is_not_written_while_the_spool_prints(state, h2d, monkeypatch, capsys):
    t = on_tag(Ntag()); plug(monkeypatch, t); part(300.0); tag(capsys, 'read', '--into', 'A1'); see = follow(h2d)[1]; see('IDLE', '1'); see('RUNNING', layer_num=1)
    code, out = tag(capsys, 'write', '--grams', '700'); assert code == 3 and 'weigh it and write the amount when that print is over' in out
    h2d.update(gcode_state='RUNNING', layer_num=1); code, out = tag(capsys, 'write', '--from', 'A1', '--grams', '700')
    assert code == 3 and 'a print is drawing on A1' in out and says(t).guard.remaining_g == 742.5
    h2d.update(gcode_state='FINISH'); see('FINISH'); assert tag(capsys, 'write', '--grams', '430')[0] == 0 and says(t).guard.remaining_g == 430 and used() == []

def test_a_print_not_heard_of_for_ten_minutes_does_not_hold_a_weighed_amount(state, h2d, monkeypatch, capsys):
    """The guard was closed during a print: its end was never seen, and the tag must not be refused for good."""
    t = on_tag(Ntag()); plug(monkeypatch, t); part(300.0); tag(capsys, 'read', '--into', 'A1'); see = follow(h2d)[1]; see('IDLE', '1'); see('RUNNING', layer_num=1)
    fg.update_state(lambda st: st['on']['SERIAL'].update(seen=time.time() - gl.GAP - 60)); assert tag(capsys, 'write', '--grams', '430')[0] == 0 and says(t).guard.remaining_g == 430

def test_another_message_is_written_over_only_when_asked(state, h2d, monkeypatch, capsys):
    t = Ntag(); plug(monkeypatch, t); link = ot.wrap_tlv(ot.build_ndef_message([ot.NdefRecord(1, b'U', b'\x04example.org/door')])); t.memory[16:16 + len(link)] = link
    code, out = tag(capsys, 'write', '--from', 'A2'); assert code == 3 and '--replace' in out and t.written() == []
    assert tag(capsys, 'write', '--from', 'A2', '--replace')[0] == 0 and says(t).guard.remaining_g == 655
    assert tag(capsys, 'write', '--dried', '--replace') == (3, '--replace goes with --from TRAY')

def test_a_newer_guards_record_keeps_its_version_and_the_fields_this_one_cannot_use(state, h2d, monkeypatch, capsys):
    t = Ntag(); plug(monkeypatch, t); part(300.0)
    data = ot.build_tag({'material': 'PLA'}, {'v': 2, 'rg': 500, 'np': {'n': 3}, 'zz': 1}, require=False); t.memory[16:16 + len(data)] = data
    record = lambda: json.loads(next(r.payload for r in says(t).records if r.mime == ot.GUARD_MIME))
    assert tag(capsys, 'write', '--dried', '2026-12-20')[0] == 0 and record() == {'v': 2, 'rg': 500, 'np': {'n': 3}, 'zz': 1, 'dc': 1, 'dd': '2026-12-20'}
    tag(capsys, 'read', '--into', 'A1'); print_part(h2d, gl.JobWatch('SERIAL', NO_LEARNING), '2')
    assert tag(capsys, 'write', '--prints')[0] == 0 and (record()['np'], record()['rg'], record()['v']) == (1, 200.0, 2)    # what a write sets is set

def test_a_write_the_tag_refused_at_its_first_page_leaves_it_as_it_was(state, h2d, monkeypatch, capsys):
    t = Ntag(); plug(monkeypatch, t); t.nak = {5}
    code, out = tag(capsys, 'write', '--from', 'A2'); assert code == 3 and out == 'the tag did not take page 5. Nothing was written'
    assert 'There is nothing on this tag yet' in tag(capsys, 'read')[1]                   # and not that a write to it was cut short

def test_a_write_that_arrived_though_the_guard_never_heard_is_not_taken_off_twice(state, h2d, monkeypatch, capsys):
    t = on_tag(Ntag()); reader = plug(monkeypatch, t); part(85.3); tag(capsys, 'read', '--into', 'A1'); print_part(h2d, gl.JobWatch('SERIAL', CFG), '2')
    scan = tc.look(tc.guard_reader.read(0))
    monkeypatch.setattr(gl, 'arrived', lambda *a: (_ for _ in ()).throw(fg.StateBusy('held')))    # the tag is written, the state file is not
    with pytest.raises(fg.StateBusy): tc.put(scan, tc.with_prints, 0)
    monkeypatch.undo(); monkeypatch.setattr(fg, 'STATE_DIR', str(state)); plug(monkeypatch, t)
    assert len(gl.tag_note(UID)['used']) == 1 and tc.left_of(tc.look(tc.guard_reader.read(0))) == 657.2 and gl.tag_note(UID) == {}

def test_a_newer_guards_and_a_newer_standards_tags_are_not_spoilt(state, h2d, monkeypatch, capsys):
    t = Ntag(); plug(monkeypatch, t)
    fields = {'material': 'PLA', 'tag_version': 2.004}
    data = ot.build_tag(fields, ot.GuardRecord(remaining_g=5), require=False); t.memory[16:16 + len(data)] = data
    code, out = tag(capsys, 'read'); assert code == 0 and 'newer major version' in out
    assert tag(capsys, 'write', '--from', 'A2')[0] == 3 and t.written() == []

@pytest.mark.parametrize('written', ((), ('--prints',)))
def test_prints_written_during_a_later_print_do_not_make_the_amount_newer_than_that_print(state, h2d, monkeypatch, capsys, written):
    """Dated as of the write, the tag passed for one weighed during the later print, and only the rest of that came off: "enough"."""
    t = on_tag(Ntag()); plug(monkeypatch, t); part(300.0); part(85.0, 'Small'); tag(capsys, 'read', '--into', 'A1'); gl.enter('SERIAL', held('A3', 'PETG'), 5.0); see = follow(h2d)[1]
    see('IDLE', '1'); see('RUNNING', '7', layer_num=1, subtask_name='Small'); see('FINISH', '7', subtask_name='Small'); taken_out(h2d, see, 'IDLE', '7')
    see('RUNNING', '8', layer_num=1); h2d.update(gcode_state='RUNNING', task_id='8', layer_num=90); see('RUNNING', '8', layer_num=90)
    a_minute_ago(); before = time.time()
    if written: assert tag(capsys, 'write', *written)[0] == 0 and says(t).guard.remaining_g == 657.5 and ot.when(says(t).guard.remaining_at) < before - 100
    assert tag(capsys, 'read', '--into', 'A1')[0] == 0 and verdict(500) == 'SHORT'
    see('RUNNING', '8', layer_num=90); assert book()['A1']['grams'] == 357.5 and verdict(500) == 'SHORT'

def test_an_amount_written_before_the_running_print_is_off_it_is_not_dated_as_of_the_write(state, h2d, monkeypatch, capsys):
    t = on_tag(Ntag()); plug(monkeypatch, t); part(300.0); h2d.update(gcode_state='RUNNING', layer_num=90)
    assert tag(capsys, 'read', '--into', 'A1')[0] == 0; a_minute_ago()
    assert tag(capsys, 'write', '--from', 'A1')[0] == 0 and (says(t).guard.remaining_g, says(t).guard.remaining_at) == (742.5, '2026-12-16T19:00:00Z')
    assert tag(capsys, 'read', '--into', 'A1')[0] == 0; follow(h2d)[1]('RUNNING', layer_num=90); assert book()['A1']['grams'] == 442.5 and used() == [300.0]

def test_a_job_started_again_comes_off_a_tag_that_was_the_printers_only_amount(state, h2d, monkeypatch, capsys):
    """With no other entry, what was counted before is dropped as the tag is read in: that the job was seen over was dropped unasked."""
    plug(monkeypatch, on_tag(Ntag())); part(100.0); tag(capsys, 'read', '--into', 'A1'); see = follow(h2d)[1]; see('IDLE', '1'); see('RUNNING', layer_num=1); see('FINISH')
    for left in (542.5, 442.5):                                                            # started again, and once more: each is a run of its own
        taken_out(h2d, see); see('IDLE'); see('RUNNING', layer_num=1); h2d.update(gcode_state='RUNNING', layer_num=50)
        assert tag(capsys, 'read', '--into', 'A1')[0] == 0; see('RUNNING', layer_num=51); see('FINISH'); assert book()['A1']['grams'] == left
    assert used() == [100.0] * 3 and verdict(500) == 'SHORT'

@pytest.mark.parametrize('task, begun', (('2', True), ('2', False), ('0', True)))
def test_a_job_started_again_while_no_amount_was_entered_comes_off_the_tag(state, h2d, monkeypatch, capsys, task, begun):
    """Its spool was taken out while it ran, and nobody asked whether that run ended."""
    plug(monkeypatch, on_tag(Ntag())); part(100.0); tag(capsys, 'read', '--into', 'A1'); see = follow(h2d)[1]; see('IDLE', '1'); see('RUNNING', task, layer_num=1)
    taken_out(h2d, see, 'PAUSE', task, layer_num=50); see('FINISH', task); see('IDLE', task)
    if begun: see('RUNNING', task, layer_num=1); h2d.update(gcode_state='RUNNING', task_id=task, layer_num=1)
    assert tag(capsys, 'read', '--into', 'A1')[0] == 0; see('RUNNING', task, layer_num=1); assert book()['A1']['grams'] == pytest.approx(542.5, abs=1.1)

def test_a_job_started_again_that_no_guard_has_looked_at_is_checked_as_not_off_the_tag(state, h2d, monkeypatch, capsys):
    plug(monkeypatch, on_tag(Ntag())); part(300.0); tag(capsys, 'read', '--into', 'A1'); gl.enter('SERIAL', held('A3', 'PETG'), 500.0); see = follow(h2d)[1]; see('IDLE', '1'); see('RUNNING', layer_num=1); see('FINISH')
    h2d.update(gcode_state='RUNNING', layer_num=90); assert tag(capsys, 'read', '--into', 'A1')[0] == 0 and verdict(400) == 'SHORT'      # 142.5 g will be left

def test_a_job_started_again_right_after_the_tag_was_read_in_comes_off_it(state, h2d, monkeypatch, capsys):
    plug(monkeypatch, on_tag(Ntag())); part(100.0); tag(capsys, 'read', '--into', 'A1'); see = follow(h2d)[1]; see('IDLE', '1'); see('RUNNING', layer_num=1); taken_out(h2d, see)
    h2d.update(gcode_state='FINISH'); assert tag(capsys, 'read', '--into', 'A1')[0] == 0; see('RUNNING', layer_num=1); assert book()['A1']['grams'] == 542.5     # the first look since

def test_a_tag_written_from_a_tray_the_printer_measures_is_no_other_trays_until_it_is_read_into_one(state, h2d, monkeypatch, capsys):
    plug(monkeypatch, on_tag(Ntag())); part(100.0); tag(capsys, 'read', '--into', 'A1'); assert tag(capsys, 'write', '--from', 'A2')[0] == 0 and 'tag' not in book()['A1']
    see = follow(h2d)[1]; see('IDLE', '1'); see('RUNNING', layer_num=1); see('FINISH'); assert used() == []
    assert tag(capsys, 'read', '--into', 'A1')[0] == 0 and book()['A1']['grams'] == 655; see('RUNNING', '3', layer_num=1); assert used() == [100.0]

def test_a_tag_taken_out_and_read_in_again_during_one_print_has_it_off_once(state, h2d, monkeypatch, capsys):
    plug(monkeypatch, on_tag(Ntag())); part(300.0); tag(capsys, 'read', '--into', 'A1'); see = follow(h2d)[1]; see('IDLE', '1'); see('RUNNING', layer_num=1)
    for _ in range(2):
        taken_out(h2d, see, 'PAUSE', layer_num=50); h2d.update(gcode_state='PAUSE', layer_num=50); assert tag(capsys, 'read', '--into', 'A1')[0] == 0
        see('RUNNING', layer_num=51); assert book()['A1']['grams'] == 442.5 and used() == [300.0]
    gl.enter('SERIAL', held(), 590.0); see('RUNNING', layer_num=51); assert book()['A1']['grams'] == pytest.approx(440) and used() == [300.0]     # nor is it kept twice for an amount typed since

@pytest.mark.parametrize('had', (None, 900.0))
def test_a_weighed_amount_written_from_a_tray_is_entered_there_and_counted_down(state, h2d, monkeypatch, capsys, had):
    """With the tag alone written, nothing followed the printer, and the tag gave the next print's grams back."""
    t = Ntag(); plug(monkeypatch, t); part(300.0)
    if had: gl.enter('SERIAL', held(), had)
    code, out = tag(capsys, 'write', '--from', 'A1', '--grams', '742'); assert code == 0 and 'A1 holds 742 g, as weighed' in out, out
    assert (book()['A1']['grams'], book()['A1']['tag'], gl.followed(NO_LEARNING)) == (742, UID, ['SERIAL']) and 'source' not in book()['A1']
    see = follow(h2d)[1]; see('IDLE', '1'); see('RUNNING', layer_num=1); see('FINISH'); assert used() == [300.0]
    assert tag(capsys, 'read', '--into', 'A1')[0] == 0 and book()['A1']['grams'] == 442 and verdict(600) == 'SHORT'

@pytest.mark.parametrize('had', (None, 900.0))
def test_a_weighed_amount_the_tag_refused_is_not_kept_for_the_tray(state, h2d, monkeypatch, capsys, had):
    t = Ntag(); plug(monkeypatch, t); t.nak = {5}
    if had: gl.enter('SERIAL', held(), had)
    assert tag(capsys, 'write', '--from', 'A1', '--grams', '742')[0] == 3 and {l: (e['grams'], e.get('tag')) for l, e in book().items()} == ({'A1': (had, None)} if had else {}) and not gl.tag_note(UID)

def test_a_weighed_amount_a_print_came_off_during_the_refused_write_stays(state, h2d, monkeypatch, capsys):
    """The entry of before has that print still in it."""
    t = Ntag(); plug(monkeypatch, t); part(300.0); gl.enter('SERIAL', held(), 900.0); see = follow(h2d)[1]; see('IDLE', '1'); raw, late = t.raw, []
    def refuses(command):
        if command[0] != 0xA2: return raw(command)
        if not late: late.append(1); see('RUNNING', layer_num=1)
    t.raw = refuses; assert tag(capsys, 'write', '--from', 'A1', '--grams', '742')[0] == 3 and late and book()['A1']['grams'] == 442

def test_the_printers_own_reading_is_not_replaced_by_a_weighed_amount(state, h2d, monkeypatch, capsys):
    t = Ntag(); plug(monkeypatch, t); code, out = tag(capsys, 'write', '--from', 'A2', '--grams', '600')
    assert code == 0 and says(t).guard.remaining_g == 600 and not book() and 'as weighed' not in out

def test_an_amount_typed_during_a_print_and_written_before_it_is_off_keeps_the_rest_of_the_print_for_the_tag(state, h2d, monkeypatch, capsys):
    t = on_tag(Ntag()); plug(monkeypatch, t); part(300.0); tag(capsys, 'read', '--into', 'A1'); see = follow(h2d)[1]; see('IDLE', '1'); see('RUNNING', layer_num=10)
    h2d.update(gcode_state='RUNNING', layer_num=10); a_minute_ago(); gl.enter('SERIAL', held(), 700.0); assert tag(capsys, 'write', '--from', 'A1')[0] == 0 and says(t).guard.remaining_g == 700
    see('RUNNING', layer_num=10); assert book()['A1']['grams'] == pytest.approx(427) and used() == [273.0]
    assert tag(capsys, 'read', '--into', 'A1')[0] == 0; see('RUNNING', layer_num=11); assert book()['A1']['grams'] == 427 and verdict(600) == 'SHORT'

def test_a_write_from_another_tray_that_never_reached_the_tag_leaves_it_to_the_tray_it_was(state, h2d, monkeypatch, capsys):
    h2d['ams']['ams'][0]['tray'].append(loaded(3)); t = on_tag(Ntag()); reader = plug(monkeypatch, t); part(300.0); tag(capsys, 'read', '--into', 'A1'); gl.enter('SERIAL', held('A4'), 900.0)
    n = len(reader.apdus); tc.guard_reader.read(0); reader.takes = 2 * (len(reader.apdus) - n)       # gone ahead of the first page
    code, out = tag(capsys, 'write', '--from', 'A4'); assert code == 3 and 'cut short after 0' in out
    reader.tag = t; assert tag(capsys, 'read')[0] == 0; see = follow(h2d)[1]; see('IDLE', '1'); see('RUNNING', layer_num=1); see('FINISH'); assert used() == [300.0]
    assert tag(capsys, 'read', '--into', 'A1')[0] == 0 and book()['A1']['grams'] == 442.5 and verdict(1000) != 'OK' and 'tag' not in book()['A4']

def test_a_missed_print_puts_the_tag_in_doubt_with_the_amount(state, h2d, monkeypatch, capsys):
    """The computer slept through a print. The tray's amount was out of date, and the tag gave the old one back as "enough"."""
    t = on_tag(Ntag()); reader = plug(monkeypatch, t); part(300.0); tag(capsys, 'read', '--into', 'A1'); watch, see = follow(h2d); see('IDLE', '1')
    tc.guard_reader.read(0); n = len(reader.apdus); tc.guard_reader.read(0); reader.takes = 2 * (len(reader.apdus) - n) + 4; assert 'cut short' in tag(capsys, 'write', '--dried')[1]; reader.tag = t
    watch.followed = time.time() - 3600; see('FINISH', layer_num=100); assert book()['A1']['stale'] and verdict(600) == 'UNKNOWN'
    assert tag(capsys, 'write', '--again')[0] == 0; code, out = tag(capsys, 'read', '--into', 'A1')       # the write under way knew nothing of that print either
    assert code == 3 and 'how much less is not known (the printer was not followed for 60 minutes and has printed since)' in out and book()['A1']['stale']
    assert tag(capsys, 'write', '--from', 'A1', '--grams', '442')[0] == 0 and gl.tag_note(UID) == {} and tag(capsys, 'read', '--into', 'A1')[0] == 0 and verdict(600) == 'SHORT'

def test_a_tag_read_in_long_before_a_guard_followed_the_printer_is_in_doubt_with_the_amount(state, h2d, monkeypatch, capsys):
    plug(monkeypatch, on_tag(Ntag())); tag(capsys, 'read', '--into', 'A1'); fg.update_state(lambda st: st['spools']['SERIAL']['A1'].update(at=time.time() - 3600))
    follow(h2d)[1]('IDLE', '5'); assert book()['A1']['stale'] and tag(capsys, 'read', '--into', 'A1')[0] == 3 and 'may have printed since' in gl.tag_note(UID)['doubt']

def while_followed(h2d, watch, looks):
    """The looks a guard has at the printer, which ends its follower when nothing is to be followed any more (JobWatch.run)."""
    for state, more in looks:
        if watch.wanted(): watch.see(dict(h2d, gcode_state=state, **more))

def test_on_a_lan_only_printer_a_tag_read_in_late_in_a_second_run_has_all_of_that_run_off(state, h2d, monkeypatch, capsys):
    """Such a printer does not say when a job started: only the rest of the run came off, and the check said "enough"."""
    plug(monkeypatch, on_tag(Ntag())); part(300.0); tag(capsys, 'read', '--into', 'A1'); see = follow(h2d)[1]
    see('IDLE', '0'); see('RUNNING', '0', layer_num=1); see('FINISH', '0', layer_num=100); taken_out(h2d, see, 'IDLE', '0')
    see('IDLE', '0'); see('RUNNING', '0', layer_num=1); see('RUNNING', '0', layer_num=90); h2d.update(gcode_state='RUNNING', task_id='0', layer_num=90)
    assert tag(capsys, 'read', '--into', 'A1')[0] == 0 and verdict(300) == 'SHORT'
    see = follow(h2d)[1]; see('RUNNING', '0', layer_num=90); assert book()['A1']['grams'] == 142.5 and used() == [300.0, 300.0]
    see('FINISH', '0', layer_num=100); h2d.update(gcode_state='FINISH'); assert tag(capsys, 'read', '--into', 'A1')[0] == 0 and book()['A1']['grams'] == 142.5 and verdict(300) == 'SHORT'

def test_on_a_lan_only_printer_a_run_known_to_be_the_one_off_the_tag_comes_off_once(state, h2d, monkeypatch, capsys):
    plug(monkeypatch, on_tag(Ntag())); part(300.0); tag(capsys, 'read', '--into', 'A1'); see = follow(h2d)[1]; see('IDLE', '0'); see('RUNNING', '0', layer_num=1)
    taken_out(h2d, see, 'PAUSE', '0', layer_num=50); h2d.update(gcode_state='PAUSE', task_id='0', layer_num=50); assert tag(capsys, 'read', '--into', 'A1')[0] == 0
    see('RUNNING', '0', layer_num=51); assert book()['A1']['grams'] == 442.5 and used() == [300.0]

@pytest.mark.parametrize('task', ('2', '0'))
@pytest.mark.parametrize('how', ('lifted', 'removed'))
def test_with_learning_off_a_print_off_a_tag_is_followed_to_its_end_without_an_entry(state, h2d, monkeypatch, capsys, how, task):
    """Its last entry gone, nobody followed the printer: the end of the run was not seen, and the next one under its number passed for it."""
    plug(monkeypatch, on_tag(Ntag())); part(300.0); tag(capsys, 'read', '--into', 'A1'); watch = follow(h2d)[0]; job = dict(task_id=task)
    while_followed(h2d, watch, [('IDLE', {}), ('RUNNING', dict(job, layer_num=1)), ('RUNNING', dict(job, layer_num=40))])
    if how == 'removed': gl.enter('SERIAL', held(), None)
    else: while_followed(h2d, watch, [('PAUSE', dict(job, layer_num=50, **tray_out(h2d)))] * 3)
    assert not book() and gl.followed(NO_LEARNING) == ['SERIAL']
    while_followed(h2d, watch, [('RUNNING', dict(job, layer_num=60)), ('FINISH', dict(job, layer_num=100))]); assert gl.followed(NO_LEARNING) == []       # its end is what it was followed for
    h2d.update(gcode_state='RUNNING', layer_num=90, **job); assert tag(capsys, 'read', '--into', 'A1')[0] == 0 and verdict(400) == 'SHORT'
    while_followed(h2d, follow(h2d)[0], [('RUNNING', dict(job, layer_num=91)), ('FINISH', dict(job, layer_num=100))]); assert book()['A1']['grams'] == 142.5 and used() == [300.0, 300.0]

def test_a_printer_is_not_followed_for_ever_for_a_print_off_a_tag(state, h2d, monkeypatch, capsys):
    plug(monkeypatch, on_tag(Ntag())); part(300.0); tag(capsys, 'read', '--into', 'A1'); see = follow(h2d)[1]; see('IDLE', '1'); see('RUNNING', layer_num=1); gl.enter('SERIAL', held(), None)
    assert gl.followed(NO_LEARNING) == ['SERIAL']; fg.update_state(lambda st: st['printing'].update(SERIAL=time.time() - gl.PRINTING - 60)); assert gl.followed(NO_LEARNING) == []

def test_a_print_no_tag_has_off_it_is_not_followed_without_learning(state, h2d):
    part(300.0); gl.enter('SERIAL', held(), 742.5); see = follow(h2d)[1]; see('IDLE', '1'); see('RUNNING', layer_num=1); gl.enter('SERIAL', held(), None); assert gl.followed(NO_LEARNING) == []

@pytest.mark.parametrize('entered', (False, True))
def test_a_job_not_heard_of_for_ten_minutes_may_have_been_started_again_and_comes_off_a_tag_read_in(state, h2d, monkeypatch, capsys, entered):
    """No guard ran meanwhile, or the computer slept. The run on the printer is taken for another one than the one that is off the tag."""
    plug(monkeypatch, on_tag(Ntag())); part(300.0); tag(capsys, 'read', '--into', 'A1'); watch, see = follow(h2d); see('IDLE', '1'); see('RUNNING', layer_num=1)
    if entered: gl.enter('SERIAL', held('A3', 'PETG'), 500.0); see('RUNNING', layer_num=2)
    taken_out(h2d, see, 'PAUSE', layer_num=50); fg.update_state(lambda st: st['on']['SERIAL'].update(seen=time.time() - gl.GAP - 60)); watch.followed = time.time() - gl.GAP - 60
    h2d.update(gcode_state='RUNNING', layer_num=90)
    if entered: see('RUNNING', layer_num=90); assert not book()['A3'].get('stale')
    for _ in range(2):
        assert tag(capsys, 'read', '--into', 'A1')[0] == 0 and verdict(400) == 'SHORT'; see('RUNNING', layer_num=91)
        assert book()['A1']['grams'] == 142.5 and used() == [300.0, 300.0]                   # and once it was taken off, it is known

def test_a_tag_read_in_on_a_card_from_long_ago_does_not_go_by_what_the_printer_did_then(state, h2d, monkeypatch, capsys):
    """The card enters the amount without asking the printer first."""
    t = on_tag(Ntag()); plug(monkeypatch, t); part(300.0); tag(capsys, 'read', '--into', 'A1'); see = follow(h2d)[1]; see('IDLE', '1'); see('RUNNING', layer_num=1); taken_out(h2d, see, 'PAUSE', layer_num=50)
    fg.update_state(lambda st: st['on']['SERIAL'].update(seen=time.time() - gl.GAP - 60)); ot.enter_reading('SERIAL', held(), says(t), uid=UID); assert 'job' not in book()['A1']
    h2d.update(gcode_state='RUNNING', layer_num=90); assert verdict(400) == 'SHORT'

def test_a_job_prepared_again_is_another_run_also_when_the_end_of_the_one_before_was_not_seen(state, h2d, monkeypatch, capsys):
    plug(monkeypatch, on_tag(Ntag())); part(300.0); tag(capsys, 'read', '--into', 'A1'); see = follow(h2d)[1]; see('IDLE', '1'); see('RUNNING', layer_num=99); taken_out(h2d, see, 'PAUSE', layer_num=99)
    see('PREPARE'); see('RUNNING', layer_num=1); h2d.update(gcode_state='RUNNING', layer_num=1); assert tag(capsys, 'read', '--into', 'A1')[0] == 0
    see('RUNNING', layer_num=1); assert book()['A1']['grams'] == 142.5

def test_an_amount_typed_over_a_tags_before_the_first_look_keeps_the_whole_print_for_the_tag(state, h2d, monkeypatch, capsys):
    """What is left of the print comes off what was typed, but the tag's amount is from before all of it."""
    plug(monkeypatch, on_tag(Ntag())); part(300.0); h2d.update(gcode_state='RUNNING', layer_num=90); tag(capsys, 'read', '--into', 'A1'); see = follow(h2d)[1]
    gl.enter('SERIAL', held(), 472.5); see('RUNNING', layer_num=90); assert book()['A1']['grams'] == pytest.approx(439.5) and used() == [300.0]
    see('FINISH', layer_num=100); h2d.update(gcode_state='FINISH'); assert tag(capsys, 'read', '--into', 'A1')[0] == 0; see('FINISH', layer_num=100); assert book()['A1']['grams'] == 442.5 and verdict(600) == 'SHORT'

@pytest.mark.parametrize('typed', (False, True))
@pytest.mark.parametrize('then', (('FINISH', '2'), ('IDLE', '2'), ('RUNNING', '3')))
def test_a_print_over_before_the_first_look_leaves_the_tag_and_the_amount_unknown(state, h2d, monkeypatch, capsys, then, typed):
    """Read in at the last layer, the tag's amount stood with the whole print in it: a job that is over is not taken off."""
    plug(monkeypatch, on_tag(Ntag())); part(300.0); h2d.update(gcode_state='RUNNING', layer_num=99); tag(capsys, 'read', '--into', 'A1')
    if typed: gl.enter('SERIAL', held(), 445.5)
    see = follow(h2d)[1]; see(*then, layer_num=100); h2d.update(gcode_state='FINISH', layer_num=100); assert (verdict(440), verdict(600)) == ('UNKNOWN', 'SHORT' if typed else 'UNKNOWN') and 'was over before the guard looked' in book()['A1']['why']
    code, out = tag(capsys, 'read', '--into', 'A1'); assert code == 3 and 'how much less is not known' in out

def test_a_check_does_not_take_a_run_started_again_for_the_one_the_tag_was_read_in_during(state, h2d, monkeypatch, capsys):
    """No guard follows the printer. The first run is over, and is off neither the amount nor the tag."""
    plug(monkeypatch, on_tag(Ntag())); part(300.0); h2d.update(gcode_state='RUNNING', layer_num=90); tag(capsys, 'read', '--into', 'A1')
    gl.note_job('SERIAL', dict(h2d, gcode_state='FINISH')); h2d.update(layer_num=5); assert verdict(400) == 'UNKNOWN' and gl.tag_note(UID)['doubt']

def test_another_job_than_the_one_long_ago_puts_the_tag_in_doubt_with_the_amount(state, h2d, monkeypatch, capsys):
    t = on_tag(Ntag()); plug(monkeypatch, t); part(300.0); h2d.update(gcode_state='RUNNING', layer_num=90); gl.note_job('SERIAL', dict(h2d))
    fg.update_state(lambda st: st['on']['SERIAL'].update(seen=time.time() - gl.GAP - 60)); ot.enter_reading('SERIAL', held(), says(t), uid=UID); h2d.update(task_id='3', layer_num=5)
    assert (verdict(400), verdict(900)) == ('UNKNOWN', 'SHORT') and gl.tag_note(UID)['doubt'] == book()['A1']['why']

def test_a_tag_read_in_while_the_printer_prepares_a_job_that_is_then_cancelled_keeps_its_amount(state, h2d, monkeypatch, capsys):
    plug(monkeypatch, on_tag(Ntag())); part(300.0); h2d.update(gcode_state='PREPARE'); tag(capsys, 'read', '--into', 'A1'); see = follow(h2d)[1]
    see('PREPARE'); see('IDLE'); assert book()['A1']['grams'] == 742.5 and not book()['A1'].get('stale')

def test_a_tag_of_the_spool_a_print_has_gone_on_to_is_never_called_enough(state, h2d, monkeypatch, capsys):
    """A1 ran out and its tray is empty: how much of the print came off the spool it went on to is not known."""
    h2d['ams']['ams'][0]['tray'].append(loaded(3)); plug(monkeypatch, on_tag(Ntag())); part(300.0, type='PLA', colour='#101010'); h2d.update(gcode_state='RUNNING', layer_num=90, **tray_out(h2d))
    assert tag(capsys, 'read', '--into', 'A4')[0] == 0 and verdict(600) == 'UNKNOWN'
    see = follow(h2d)[1]; see('RUNNING', layer_num=90); assert verdict(600) == 'UNKNOWN' and tag(capsys, 'read', '--into', 'A4')[0] == 3

def test_a_tag_that_does_not_say_when_its_amount_was_so_is_not_given_the_date_of_a_running_print(state, h2d, monkeypatch, capsys):
    t = on_tag(Ntag(), at=None); plug(monkeypatch, t); part(300.0); h2d.update(gcode_state='RUNNING', layer_num=90); assert tag(capsys, 'read', '--into', 'A1')[0] == 0; a_minute_ago()
    assert tag(capsys, 'write', '--from', 'A1')[0] == 0 and (says(t).guard.remaining_g, says(t).guard.remaining_at) == (742.5, None)
    assert tag(capsys, 'read', '--into', 'A1')[0] == 0 and verdict(600) == 'SHORT'; follow(h2d)[1]('RUNNING', layer_num=90); assert book()['A1']['grams'] == 442.5

@pytest.mark.parametrize('doubt', (False, True))
def test_a_print_counted_as_the_tag_is_read_in_is_off_the_amount_or_said(state, h2d, monkeypatch, capsys, doubt):
    """What is not on the tag yet was asked for a step ahead of the entry: a print counted in between passed for one that was off it."""
    plug(monkeypatch, on_tag(Ntag(), 500.0)); part(300.0); tag(capsys, 'read', '--into', 'A1'); see = follow(h2d)[1]; see('IDLE'); real = gl.enter
    def late(*args, **how): see('RUNNING', layer_num=1, **({'subtask_name': 'Not sliced here'} if doubt else {})); return real(*args, **how)
    monkeypatch.setattr(gl, 'enter', late); code, out = tag(capsys, 'read', '--into', 'A1'); monkeypatch.setattr(gl, 'enter', real)
    if doubt: assert code == 3 and 'how much less is not known' in out and book()['A1']['stale']; return
    assert code == 0 and 'A1 holds 200 g' in out; see('RUNNING', layer_num=50); see('FINISH'); assert book()['A1']['grams'] == 200 and used() == [300.0]

def same_filament_twice(h2d, monkeypatch, capsys):
    """A1 with a tag that says 60 g and A2, which the printer reads at 500 g, hold the same black PLA. The print needs 300 g of A1, so 240 g come from A2."""
    h2d['ams']['ams'][0]['tray'][1] = loaded(1, 500); t = on_tag(Ntag(), 60.0); plug(monkeypatch, t); part(300.0, type='PLA', colour='#101010'); tag(capsys, 'read', '--into', 'A1'); watch, see = follow(h2d)
    see('IDLE'); see('RUNNING'); h2d.update(gcode_state='RUNNING', task_id='2'); assert verdict(400) == 'SHORT' and book()['A1']['over'] == 240; return t, see

@pytest.mark.parametrize('way', ('again', 'lifted', 'written', 'written and lifted'))
def test_what_the_print_takes_of_another_spool_is_still_counted_after_the_tag_was_read_in_again(state, h2d, monkeypatch, capsys, way):
    """The entry was replaced by one that said nothing of it, and the next plate had "enough" on the spool the print goes on to."""
    t, see = same_filament_twice(h2d, monkeypatch, capsys)
    if 'written' in way: assert tag(capsys, 'write', '--from', 'A1')[0] == 0 and says(t).guard.remaining_g == 0
    if 'lifted' in way: taken_out(h2d, see, 'PAUSE')
    for _ in range(2):
        assert tag(capsys, 'read', '--into', 'A1')[0] == 0 and (book()['A1']['grams'], book()['A1']['over'], verdict(400)) == (0, 240, 'SHORT'); see('RUNNING', layer_num=1); assert verdict(400) == 'SHORT'
    see('FINISH', layer_num=100); h2d.update(gcode_state='FINISH'); h2d['ams']['ams'][0]['tray'][1] = loaded(1, 260); assert verdict(240) != 'SHORT'     # and no longer than the print

def test_what_the_print_takes_of_another_spool_is_still_counted_when_the_tag_is_read_into_another_tray(state, h2d, monkeypatch, capsys):
    t, see = same_filament_twice(h2d, monkeypatch, capsys); taken_out(h2d, see, 'PAUSE'); h2d['ams']['ams'][0]['tray'] = [{'id': '0', 'state': 0}, *h2d['ams']['ams'][0]['tray'][1:], loaded(3)]
    assert tag(capsys, 'read', '--into', 'A4')[0] == 0 and book()['A4']['grams'] == 0 and verdict(400) == 'SHORT'; see('RUNNING', layer_num=1); assert verdict(400) == 'SHORT'

def two_parts(a1, a2):
    """The slice of a job that needs this much of A1 and of A2, both black PLA."""
    fils = [{'slot': n, 'grams': g, 'type': 'PLA', 'colour': '#101010'} for n, g in ((1, a1), (2, a2))]
    fg.remember_slice('Part', 1, {'layers': 100, 'filaments': fils}, kept({f['slot']: [0.0] + [f['grams'] / 100] * 100 for f in fils}))

def test_what_the_spool_gave_for_another_tray_is_kept_for_its_tag_when_an_amount_was_typed_over_it(state, h2d, monkeypatch, capsys):
    """A1 needs 100 g, and gives the 40 g that A2, read at 5 g with 45 g to come, does not hold: the tag's 500 g end at 360 g."""
    h2d['ams']['ams'][0]['tray'][1] = loaded(1, 5); plug(monkeypatch, on_tag(Ntag(), 500.0)); two_parts(100.0, 90.0); h2d.update(gcode_state='RUNNING', layer_num=50, mapping=[0, 1])
    tag(capsys, 'read', '--into', 'A1'); gl.enter('SERIAL', held(), 450.0); see = follow(h2d)[1]; see('RUNNING', layer_num=50); given = book()['A1']['gave']['A2']
    assert given == pytest.approx(40, abs=1) and used() == [pytest.approx(100 + given)]
    assert tag(capsys, 'read', '--into', 'A1')[0] == 0 and book()['A1']['grams'] == pytest.approx(400 - given) and verdict(400) == 'SHORT'

def a4(h2d, a1, **job):
    """A1 as given, A4 with the tagged spool, both black PLA, and a job on A1 at layer 90."""
    trays = h2d['ams']['ams'][0]['tray']; h2d['ams']['ams'][0]['tray'] = [a1, *trays[1:3], loaded(3)]; h2d.update(gcode_state='RUNNING', layer_num=90, **job)

@pytest.mark.parametrize('how', ('at 0 g', 'swapped', 'entered'))
def test_a_tag_read_in_after_the_print_has_gone_on_to_its_spool_is_in_doubt(state, h2d, monkeypatch, capsys, how):
    """What the print drew there before the tag was read is on no list: the spool passed for full, and the next plate had "enough"."""
    plug(monkeypatch, on_tag(Ntag())); part(300.0, type='PLA', colour='#101010'); a1 = loaded(0, 300) if how != 'entered' else loaded(0); see = follow(h2d)[1]; a4(h2d, a1)
    if how == 'entered': gl.enter('SERIAL', held(), 60.0); see('IDLE', '1')                        # 240 g beyond it, of which 30 g are left at layer 90
    see('RUNNING', layer_num=1); gl.note_job('SERIAL', dict(h2d, layer_num=1))
    a4(h2d, {'at 0 g': loaded(0, 0), 'swapped': loaded(0, 900, typ='PETG'), 'entered': loaded(0)}[how])
    assert tag(capsys, 'read', '--into', 'A4')[0] == 0; assert verdict(400) == ('UNKNOWN' if how == 'swapped' else 'SHORT')        # A1, known to be empty, is no "unknown"
    see = follow(h2d)[1]; see('RUNNING', layer_num=90); assert 'may have gone on to A4 before its tag was read' in book()['A4']['why'] and verdict(400) in ('UNKNOWN', 'SHORT') and tag(capsys, 'read', '--into', 'A4')[0] == 3

@pytest.mark.parametrize('why', ('it still feeds', 'refill off', 'another filament', 'prepared', 'over'))
def test_a_tag_read_in_beside_a_print_that_cannot_have_gone_on_to_its_spool_keeps_its_amount(state, h2d, monkeypatch, capsys, why):
    plug(monkeypatch, on_tag(Ntag())); part(300.0, type='PETG' if why == 'another filament' else 'PLA', colour='#101010'); a4(h2d, loaded(0, 200)); gl.note_job('SERIAL', dict(h2d, layer_num=1))
    a4(h2d, loaded(0, 170 if why == 'it still feeds' else 0, typ='PETG' if why == 'another filament' else 'PLA'))
    h2d.update({'refill off': {'home_flag': 0}, 'prepared': {'gcode_state': 'PREPARE'}, 'over': {'gcode_state': 'FINISH'}}.get(why, {}))
    assert tag(capsys, 'read', '--into', 'A4')[0] == 0; see = follow(h2d)[1]; see(h2d['gcode_state'], layer_num=90); assert not book()['A4'].get('stale') and verdict(100) != 'UNKNOWN'

A1_NOW = {'gone': {'id': '0', 'state': 0}, 'swapped': loaded(0, 900, typ='PETG'), 'swapped for one without a reading': loaded(0, typ='PETG'), 'at 0 g': loaded(0, 0)}

@pytest.mark.parametrize('how', A1_NOW)
def test_an_amount_in_doubt_is_still_the_most_its_spool_holds(state, h2d, monkeypatch, capsys, how):
    """Dropped with the doubt, 500 g for a plate of 900 g read "unknown": no warning, and an exit code that passes."""
    plug(monkeypatch, on_tag(Ntag(), 500.0)); part(300.0, type='PLA', colour='#101010'); a4(h2d, loaded(0, 300)); gl.note_job('SERIAL', dict(h2d, layer_num=1)); a4(h2d, A1_NOW[how])
    assert tag(capsys, 'read', '--into', 'A4')[0] == 0; see = follow(h2d)[1]
    for look in range(2):
        res = fg.evaluate(needing(900.0), NO_LEARNING, 'Plate'); row = res['rows'][0]; assert (res['worst'], 'A4 holds at most 500 g' in row['note']) == ('SHORT', True), row
        if how != 'at 0 g': assert 'short by at least 400 g' in row['note'] and fg.has_text(row) == 'at most 500 g' and verdict(400) == 'UNKNOWN'
        see('RUNNING', layer_num=90)

def test_a_print_that_cannot_be_counted_leaves_the_tags_amount_as_the_most_there_is_and_a_gap_does_not(state, h2d, monkeypatch, capsys):
    plug(monkeypatch, on_tag(Ntag(), 500.0)); tag(capsys, 'read', '--into', 'A1'); watch, see = follow(h2d); see('IDLE', '1'); see('RUNNING', subtask_name='Not sliced here'); see('FINISH', subtask_name='Not sliced here')
    assert (verdict(400), verdict(600)) == ('UNKNOWN', 'SHORT')
    watch.followed = time.time() - 8 * 3600; see('FINISH', '7'); assert verdict(600) == 'UNKNOWN'                      # another spool may be in the tray by now

def test_an_amount_without_a_tag_that_is_out_of_date_is_no_limit(state, h2d):
    gl.enter('SERIAL', held(), 500.0); see = follow(h2d)[1]; see('IDLE', '1'); see('RUNNING', subtask_name='Not sliced here'); assert verdict(600) == 'UNKNOWN' and 'most' not in book()['A1']

def test_spools_in_doubt_are_short_together_only_as_far_as_the_ams_goes_on_between_them():
    doubtful = lambda label, most: {'label': label, 'type': 'PLA', 'fid': '', 'colour': '#101010', 'name': '', 'grams': None, 'weight': None, 'nozzle': None, 'stale': 1.0, 'why': 'x', 'most': most}
    fil = {'slot': 1, 'type': 'PLA', 'fid': '', 'colour': '#101010', 'name': 'PLA', 'grams': 700.0, 'nozzle': None}
    said = lambda *spools, **refill: (lambda r: (r['status'], r['note']))(fg.assess(fil, list(spools), NO_LEARNING, refill=refill or None)); a, b = doubtful('A1', 400.0), doubtful('A2', 400.0)
    assert said(a, b)[0] == 'UNKNOWN' and said(a, b, on=True, groups=[['A1', 'A2']])[0] == 'UNKNOWN' and said(a, doubtful('A2', 200.0))[0] == 'SHORT'
    for refill in ({'on': False, 'groups': None}, {'on': True, 'groups': []}): status, note = said(a, b, **refill); assert status == 'SHORT' and 'short by at least 300 g' in note and 'does not go on between them' in note
    assert said(a, {k: v for k, v in b.items() if k != 'most'}, on=False, groups=None)[0] == 'UNKNOWN'                # of one spool nothing is known

def test_whether_a_print_has_gone_on_goes_by_all_it_needs_beyond_its_spool(state, h2d, monkeypatch, capsys):
    """A2 had room for the 240 g, and was counted for them; the AMS may have gone on to A4 all the same."""
    plug(monkeypatch, on_tag(Ntag(), 500.0)); part(300.0, type='PLA', colour='#101010'); h2d['ams']['ams'][0]['tray'] = [loaded(0), loaded(1), loaded(3)]
    gl.enter('SERIAL', held('A1'), 60.0); gl.enter('SERIAL', held('A2'), 300.0); see = follow(h2d)[1]; see('IDLE', '1'); see('RUNNING', layer_num=0); assert 'over' not in book()['A1'] and book()['A2']['grams'] == 60
    h2d.update(gcode_state='RUNNING', layer_num=90); assert tag(capsys, 'read', '--into', 'A4')[0] == 0
    for look in range(2): row = fg.evaluate(needing(400.0), NO_LEARNING, 'Plate')['rows'][0]; assert row['status'] == 'SHORT' and 'A4 holds at most 500 g more' in row['note'], row; see('RUNNING', layer_num=90)
    assert book()['A4']['stale']

def test_all_a_print_needs_beyond_a_tagged_spool_is_kept_with_its_tag(state, h2d, monkeypatch, capsys):
    plug(monkeypatch, on_tag(Ntag(), 60.0)); part(300.0, type='PLA', colour='#101010'); h2d['ams']['ams'][0]['tray'][1] = loaded(1); tag(capsys, 'read', '--into', 'A1'); gl.enter('SERIAL', held('A2'), 300.0)
    see = follow(h2d)[1]; see('IDLE', '1'); see('RUNNING', layer_num=1); taken_out(h2d, see, 'PAUSE', layer_num=2); h2d.update(gcode_state='PAUSE', layer_num=2)
    assert tag(capsys, 'read', '--into', 'A1')[0] == 0 and book()['A1']['excess'] == 240 and 'over' not in book()['A1']

def test_what_a_print_was_only_guessed_to_take_does_not_lower_the_most_a_spool_holds(state, h2d, monkeypatch, capsys):
    """240 g beyond A1 were taken off A2, and then A3, of unknown amount, made A2 doubtful: the 240 g may have come from elsewhere."""
    plug(monkeypatch, on_tag(Ntag(), 500.0)); h2d['ams']['ams'][0]['tray'] = [loaded(0), loaded(1), loaded(2)]; two_parts(300.0, 50.0); tag(capsys, 'read', '--into', 'A2'); gl.enter('SERIAL', held('A1'), 60.0)
    see = follow(h2d)[1]; see('IDLE', '1'); see('RUNNING', layer_num=1, mapping=[0, 2]); assert book()['A2']['stale'] and (book()['A2']['grams'], book()['A2']['most']) == (260, 500)

@pytest.mark.parametrize('way', ('again', 'lifted', 'written', 'written and lifted'))
def test_what_another_entered_spool_gave_for_a_tags_is_taken_off_it_when_it_is_entered_again(state, h2d, monkeypatch, capsys, way):
    """240 g of the 300 g that A1 was to give come off A2, entered at 400 g. With A1's tag read in again nobody knew of them, and A2 entered again kept them (issue 51)."""
    plug(monkeypatch, on_tag(Ntag(), 60.0)); part(300.0, type='PLA', colour='#101010'); h2d['ams']['ams'][0]['tray'][1] = loaded(1); tag(capsys, 'read', '--into', 'A1'); gl.enter('SERIAL', held('A2'), 400.0)
    see = follow(h2d)[1]; see('IDLE', '1'); see('RUNNING', layer_num=0); h2d.update(gcode_state='RUNNING', layer_num=0); assert book()['A2']['grams'] == 160 and book()['A1']['lent'] == {'A2': 240}
    if 'written' in way: assert tag(capsys, 'write', '--from', 'A1')[0] == 0
    if 'lifted' in way: taken_out(h2d, see, 'PAUSE', layer_num=0)
    assert tag(capsys, 'read', '--into', 'A1')[0] == 0; gl.enter('SERIAL', held('A2'), 400.0); assert verdict(300) == 'SHORT'; see('RUNNING', layer_num=0); assert book()['A2']['grams'] == 160 and verdict(300) == 'SHORT'

@pytest.mark.parametrize('when', ('during', 'after'))
@pytest.mark.parametrize('a1, own', ((60.0, 10.0), (60.0, None), (None, 10.0)))
def test_a_print_that_may_go_on_to_a_tagged_spool_out_of_date_puts_its_tag_in_doubt(state, h2d, monkeypatch, capsys, a1, own, when):
    """A2's tag says 500 g, weighed, and its tray's amount is out of date. A print needs 300 g of A1, which holds 60 g or an unknown amount, and
    draws 10 g on A2 itself, or nothing: with the 10 g alone kept for the tag, it gave 490 g where 250 g were left."""
    h2d['ams']['ams'][0]['tray'] = [loaded(0), loaded(1)]; plug(monkeypatch, on_tag(Ntag(), 600.0)); tag(capsys, 'read', '--into', 'A2'); see = follow(h2d)[1]; see('IDLE', '1')
    for s in ('RUNNING', 'FINISH', 'IDLE'): see(s, '5', subtask_name='Not sliced here', mapping=[1])
    assert tag(capsys, 'write', '--grams', '500')[0] == 0 and gl.tag_note(UID) == {} and book()['A2']['stale']
    if a1: gl.enter('SERIAL', held('A1'), a1)
    two_parts(300.0, own) if own else part(300.0, type='PLA', colour='#101010'); job = dict(mapping=[0, 1] if own else [0]); see('IDLE', '6'); see('RUNNING', '7', layer_num=0, **job); see('RUNNING', '7', layer_num=5, **job)
    if when == 'after': see('FINISH', '7', layer_num=100, **job); see('IDLE', '7', **job)
    else: h2d.update(gcode_state='RUNNING', task_id='7', layer_num=5, **job)
    code, out = tag(capsys, 'read', '--into', 'A2'); assert code == 3 and 'how much less is not known' in out and verdict(400) not in ('OK', 'TIGHT')

def test_a_print_whose_own_spool_holds_it_leaves_the_tag_of_one_out_of_date_as_it_is(state, h2d, monkeypatch, capsys):
    h2d['ams']['ams'][0]['tray'] = [loaded(0), loaded(1)]; plug(monkeypatch, on_tag(Ntag(), 500.0)); tag(capsys, 'read', '--into', 'A2'); gl.enter('SERIAL', held('A1'), 400.0); part(300.0, type='PLA', colour='#101010')
    fg.update_state(lambda st: gl.lapse(st['spools']['SERIAL']['A2'], 'x')); see = follow(h2d)[1]; see('IDLE', '1'); see('RUNNING', layer_num=1); see('FINISH', layer_num=100); assert tag(capsys, 'read', '--into', 'A2')[0] == 0 and book()['A2']['grams'] == 500

def test_an_excess_nobody_kept_is_not_taken_for_none(state, h2d, monkeypatch, capsys):
    t, see = same_filament_twice(h2d, monkeypatch, capsys); taken_out(h2d, see, 'PAUSE')
    fg.update_state(lambda st: [p.pop('over') for m in st['tags'][UID]['known'].values() for p in m.get('used', [])]); assert tag(capsys, 'read', '--into', 'A1')[0] == 0 and verdict(400) == 'SHORT'

def test_the_excess_is_the_one_of_the_entry_the_tag_replaces(state, h2d, monkeypatch, capsys):
    """5 g were typed for the spool during the print: what it needs beyond them is more than was kept with the tag."""
    plug(monkeypatch, on_tag(Ntag())); part(300.0); tag(capsys, 'read', '--into', 'A1'); see = follow(h2d)[1]; see('IDLE'); see('RUNNING', layer_num=1); assert 'over' not in book()['A1']
    h2d.update(gcode_state='RUNNING', layer_num=1); gl.enter('SERIAL', held(), 5.0); see('RUNNING', layer_num=1); assert book()['A1']['over'] == pytest.approx(295)
    assert tag(capsys, 'read', '--into', 'A1')[0] == 0 and book()['A1']['over'] == pytest.approx(295)

def test_a_spool_the_print_goes_on_to_does_not_give_twice_after_its_tag_was_read_in_again(state, h2d, monkeypatch, capsys):
    """The print needs 300 g of A2, read at 100 g: 200 g come from the tagged spool in A1, once."""
    h2d['ams']['ams'][0]['tray'][1] = loaded(1, 100); plug(monkeypatch, on_tag(Ntag())); part(300.0); tag(capsys, 'read', '--into', 'A1'); see = follow(h2d)[1]; h2d.update(mapping=[1])
    see('IDLE'); see('RUNNING'); h2d.update(gcode_state='RUNNING', task_id='2'); assert (book()['A1']['grams'], book()['A1']['gave'], verdict(470)) == (542.5, {'A2': 200}, 'OK')
    assert tag(capsys, 'read', '--into', 'A1')[0] == 0 and (book()['A1']['grams'], book()['A1']['gave'], verdict(470)) == (542.5, {'A2': 200}, 'OK')

@pytest.mark.parametrize('way', (['--dried'], ['--prints']))
def test_a_first_page_whose_answer_was_lost_is_a_write_to_finish_and_costs_the_tag_nothing(state, h2d, monkeypatch, capsys, way):
    """Taken for a refusal, what was being written was dropped, and the tag, emptied by that page, had lost its history."""
    t = on_tag(Ntag(), 500.0, cost=24.99, prints=4, delivered_g=300.0); plug(monkeypatch, t); part(50.0); tag(capsys, 'read', '--into', 'A1'); print_part(h2d, gl.JobWatch('SERIAL', CFG), '2'); raw, lost = t.raw, []
    def unheard(command):
        out = raw(command)
        if command[0] == 0xA2 and not lost: lost.append(1); return None
        return out
    t.raw = unheard; code, out = tag(capsys, 'write', *way); assert code == 3 and 'cut short after 0' in out and 'whether the tag took the first is not known' in out
    assert 'Nothing was written' not in out and gl.tag_note(UID)['pending'] and 'cut short' in tag(capsys, 'read')[1]
    assert tag(capsys, 'write', '--again')[0] == 0 and (says(t).guard.cost, says(t).guard.dry_cycles, says(t).guard.remaining_g) == ((24.99, 1, 500) if way == ['--dried'] else (24.99, None, 450))

def test_a_write_that_never_reached_the_tag_can_still_be_made(state, h2d, monkeypatch, capsys):
    t = on_tag(Ntag(), dry_cycles=1); reader = plug(monkeypatch, t); part(300.0); tag(capsys, 'read', '--into', 'A1'); n = len(reader.apdus); tc.guard_reader.read(0); reader.takes = 2 * (len(reader.apdus) - n)
    assert 'cut short after 0' in tag(capsys, 'write', '--dried')[1]; reader.tag = t
    for _ in range(2): code, out = tag(capsys, 'read'); assert code == 0 and 'nothing was written, and it is as it was' in out and 'The tag says 742 g' in out
    print_part(h2d, gl.JobWatch('SERIAL', NO_LEARNING), '2')
    assert tag(capsys, 'write', '--again')[0] == 0 and says(t).guard.dry_cycles == 2 and used() == [300.0] and 'pending' not in gl.tag_note(UID)
    assert tag(capsys, 'read', '--into', 'A1')[0] == 0 and book()['A1']['grams'] == 442.5 and tag(capsys, 'write', '--again')[0] == 3

def test_a_write_made_again_and_cut_short_in_the_middle_is_still_kept(state, h2d, monkeypatch, capsys):
    t = on_tag(Ntag(), dry_cycles=1); reader = plug(monkeypatch, t); tc.guard_reader.read(0); n = len(reader.apdus); reader.takes = 2 * n; tag(capsys, 'write', '--dried'); reader.tag = t; tag(capsys, 'read')
    reader.takes = 2 * n + 4; assert 'cut short after' in tag(capsys, 'write', '--again')[1]; reader.tag = t
    assert 'cut short' in tag(capsys, 'read')[1] and tag(capsys, 'write', '--again')[0] == 0 and says(t).guard.dry_cycles == 2

@pytest.mark.parametrize('first', ('the write', 'the copy'))
def test_a_write_that_never_reached_the_tag_is_not_made_from_a_later_amount(state, h2d, monkeypatch, capsys, tmp_path, first):
    """Made from the copy with the weighed amount, today's drying wrote the 700 g of before back over it."""
    t = on_tag(Ntag(), 700.0); reader = plug(monkeypatch, t); old, new, out = (tmp_path / f'{n}.bin' for n in ('old', 'new', 'out')); old.write_bytes(bytes(t.memory)); tc.guard_reader.read(0); n = len(reader.apdus)
    def dried(): reader.takes = 2 * n; assert 'cut short after 0' in tag(capsys, 'write', '--dried')[1]; reader.tag = t; assert 'did not reach the tag' in tag(capsys, 'read')[1]
    def weighed(): assert tag(capsys, 'file', str(old), '--grams', '300', '--save', str(new))[0] == 0
    for step in (dried, weighed) if first == 'the write' else (weighed, dried): step()
    assert 'did not reach the tag' not in tag(capsys, 'file', str(new))[1] and tag(capsys, 'file', str(new), '--again', '--save', str(out)) == (3, 'no write to this tag was cut short') and not out.exists()
    t.memory[:] = new.read_bytes(); erase(t) if first == 'the write' else None                            # the phone's write of the copy cut short: the tag is empty
    assert tag(capsys, 'write', '--again')[0] == 3

def test_a_cut_write_is_not_finished_over_a_copy_that_was_saved_since(state, h2d, monkeypatch, capsys, tmp_path):
    """The phone's write of the copy was cut short too: finishing the drying of before gave the tag its 700 g again."""
    t = on_tag(Ntag(), 700.0); reader = plug(monkeypatch, t); old = tmp_path / 'old.bin'; old.write_bytes(bytes(t.memory)); tc.guard_reader.read(0); reader.takes = 2 * len(reader.apdus)
    assert tag(capsys, 'write', '--dried')[0] == 3 and tag(capsys, 'file', str(old), '--grams', '300', '--save', str(tmp_path / 'new.bin'))[0] == 0; reader.tag = t; erase(t)
    assert tag(capsys, 'write', '--again')[0] == 3 and t.written() == []

def test_a_weighed_amount_stays_entered_when_the_write_was_cut_short(state, h2d, monkeypatch, capsys):
    """Only a refusal takes it back, and docs/spool-tags.md says so where it says what a cut write leaves."""
    assert 'stays entered for that tray when the write is cut short' in page('docs', 'spool-tags.md').split('## When a write is cut short')[1].split('\n## ')[0]
    t = on_tag(Ntag()); reader = plug(monkeypatch, t); gl.enter('SERIAL', held(), 300.0); tc.guard_reader.read(0); reader.takes = 2 * len(reader.apdus); before = t.area()
    assert 'cut short after 0' in tag(capsys, 'write', '--from', 'A1', '--grams', '650')[1] and t.area() == before and book()['A1']['grams'] == 650

def test_the_names_of_old_messages_are_not_kept_without_end_and_a_copy_older_than_they_are_is_refused(state, h2d, monkeypatch, capsys, tmp_path):
    t = on_tag(Ntag()); plug(monkeypatch, t); part(300.0); tag(capsys, 'read', '--into', 'A1'); see = follow(h2d)[1]; see('IDLE', '1'); old, new = tmp_path / 'old.bin', tmp_path / 'new.bin'; old.write_bytes(bytes(t.memory))
    assert tag(capsys, 'file', str(old), '--dried', '--save', str(new))[0] == 0; see('RUNNING', layer_num=1); see('FINISH'); monkeypatch.setattr(gl, 'GONE', 5)
    for day in range(1, 20): assert tag(capsys, 'write', '--dried', f'2027-01-{day:02}')[0] == 0
    assert (gl.KNOWN, NAMES) == (10, 50) and 'fifty messages before those' in page('SECURITY.md') and 'fifty before those' in page('docs', 'spool-tags.md')
    kept = fg.load_state()['tags'][UID]; assert len(kept['gone']) == 5 and len(kept['known']) <= gl.KNOWN + 4
    assert tag(capsys, 'read', '--into', 'A1')[0] == 0 and book()['A1']['grams'] == 442.5                    # the one on it is known
    t.memory[:] = new.read_bytes(); code, out = tag(capsys, 'read', '--into', 'A1'); assert code == 3 and 'may be a copy from before the last 10 changes' in out


# ---------------------------------------------------------------- the phone way

@pytest.mark.parametrize('form', ('.bin', '.nfc'))
def test_a_phones_file_is_read_and_changed_into_a_new_one(state, h2d, monkeypatch, capsys, tmp_path, form):
    """The phone's file comes in, a print is counted, a changed copy goes out; the print counts as on the tag only once the
    tag is read with it."""
    t = on_tag(Ntag()); old, new = str(tmp_path / f'spool{form}'), str(tmp_path / f'new{form}'); part(85.3)
    save = lambda path: open(path, 'wb').write(bytes(t.memory) if form == '.bin' else flipper(t)); save(old)
    assert tag(capsys, 'file', old, '--into', 'A1')[0] == 0 and book()['A1']['grams'] == 742.5
    print_part(h2d, gl.JobWatch('SERIAL', CFG), '2')
    code, out = tag(capsys, 'file', old, '--prints', '--save', new); assert code == 0 and 'write it to the tag with the phone' in out, out
    assert tag(capsys, 'file', old, '--prints', '--save', new)[0] == 3                    # no file is written over
    assert len(gl.tag_note(UID)['used']) == 1 and tag(capsys, 'file', old, '--into', 'A1')[0] == 0 and book()['A1']['grams'] == pytest.approx(657.2)
    written = tc.of_path(new); t.memory[:len(written.dump.memory)] = written.dump.memory     # the phone writes it
    save(old); assert tag(capsys, 'file', old, '--into', 'A1')[0] == 0
    assert gl.tag_note(UID) == {} and book()['A1']['grams'] == 657.2 and says(t).guard.prints == 1

def test_whichever_saved_copy_the_phone_writes_no_print_comes_off_twice_or_is_lost(state, h2d, monkeypatch, capsys, tmp_path):
    t = on_tag(Ntag()); plug(monkeypatch, t); part(85.3); tag(capsys, 'read', '--into', 'A1'); watch = gl.JobWatch('SERIAL', CFG); print_part(h2d, watch, '2')
    old, prints, dried = (str(tmp_path / f'{n}.bin') for n in ('old', 'prints', 'dried')); open(old, 'wb').write(bytes(t.memory))
    assert tag(capsys, 'file', old, '--prints', '--save', prints)[0] == 0 and tag(capsys, 'file', old, '--dried', '--save', dried)[0] == 0
    def reads(path): t.memory[:] = open(path, 'rb').read(); return json.loads(tag(capsys, 'read', '--json')[1])['left_g']
    assert [reads(p) for p in (prints, dried, prints, old)] == [657.2] * 4                    # the copy with the print in it, the one without, and the first as it was
    print_part(h2d, watch, '3'); assert [reads(p) for p in (prints, dried, old)] == [571.9] * 3

@pytest.mark.parametrize('phone', (False, True))
def test_a_copy_saved_from_another_tray_moves_the_tag_only_once_it_is_on_it(state, h2d, monkeypatch, capsys, tmp_path, phone):
    h2d['ams']['ams'][0]['tray'].append(loaded(3)); t = on_tag(Ntag()); plug(monkeypatch, t); part(300.0); tag(capsys, 'read', '--into', 'A1'); gl.enter('SERIAL', held('A4'), 900.0)
    old, new = tmp_path / 'old.bin', tmp_path / 'new.bin'; old.write_bytes(bytes(t.memory)); assert tag(capsys, 'file', str(old), '--from', 'A4', '--save', str(new))[0] == 0
    see = follow(h2d)[1]; see('IDLE', '1'); see('RUNNING', layer_num=1); see('FINISH'); see('RUNNING', '3', layer_num=1, mapping=[3]); see('FINISH', '3'); see('IDLE', '3')    # one print of each tray
    if phone: t.memory[:] = new.read_bytes()
    tray, left = ('A4', 600) if phone else ('A1', 442.5)
    assert json.loads(tag(capsys, 'read', '--json')[1])['left_g'] == left and [l for l, e in book().items() if e.get('tag')] == [tray]
    t.memory[:] = old.read_bytes(); assert tag(capsys, 'read', '--into', 'A1')[0] == 0 and book()['A1']['grams'] == 442.5 and book()['A4']['grams'] == 600     # and the first as it was

def test_a_tray_typed_over_keeps_its_prints_for_the_copy_saved_from_it(state, h2d, monkeypatch, capsys, tmp_path):
    t = Ntag(); plug(monkeypatch, t); part(300.0); gl.enter('SERIAL', held(), 900.0); (tmp_path / 'a.bin').write_bytes(bytes(t.memory)); new = tmp_path / 'b.bin'
    assert tag(capsys, 'file', str(tmp_path / 'a.bin'), '--from', 'A1', '--save', str(new))[0] == 0; gl.enter('SERIAL', held(), 880.0)
    see = follow(h2d)[1]; see('IDLE', '1'); see('RUNNING', layer_num=1); see('FINISH'); t.memory[:] = new.read_bytes()
    assert json.loads(tag(capsys, 'read', '--json')[1])['left_g'] == 600 and book()['A1']['tag'] == UID

def test_a_weighed_amount_saved_for_the_phone_is_entered_for_its_tray(state, h2d, monkeypatch, capsys, tmp_path):
    t = Ntag(); plug(monkeypatch, t); part(300.0); (tmp_path / 'a.bin').write_bytes(bytes(t.memory)); new = tmp_path / 'b.bin'
    assert tag(capsys, 'file', str(tmp_path / 'a.bin'), '--from', 'A1', '--grams', '742', '--save', str(new))[0] == 0 and book()['A1']['grams'] == 742
    see = follow(h2d)[1]; see('IDLE', '1'); see('RUNNING', layer_num=1); see('FINISH'); t.memory[:] = new.read_bytes()
    assert tag(capsys, 'read', '--into', 'A1')[0] == 0 and book()['A1']['grams'] == 442

def test_a_copy_from_before_many_changes_is_not_read_with_another_ones_prints(state, h2d, monkeypatch, capsys, tmp_path):
    """Of the last ten messages the prints are told apart. An older copy went by the list of the one last seen, which had the print on it."""
    t = on_tag(Ntag()); plug(monkeypatch, t); part(300.0); tag(capsys, 'read', '--into', 'A1'); see = follow(h2d)[1]; see('IDLE', '1')
    old, new = tmp_path / 'old.bin', tmp_path / 'new.bin'; old.write_bytes(bytes(t.memory)); assert tag(capsys, 'file', str(old), '--dried', '--save', str(new))[0] == 0
    see('RUNNING', layer_num=1); see('FINISH'); assert tag(capsys, 'write', '--prints')[0] == 0
    for day in range(1, 12): assert tag(capsys, 'write', '--dried', f'2027-01-{day:02}')[0] == 0
    assert gl.tag_note(UID) == {}; t.memory[:] = new.read_bytes(); code, out = tag(capsys, 'read', '--into', 'A1')
    assert code == 3 and 'a copy from before the last 10 changes' in out and book()['A1']['grams'] == 442.5
    assert tag(capsys, 'write', '--dried')[0] == 0 and tag(capsys, 'read', '--into', 'A1')[0] == 3            # a change to it settles nothing
    assert tag(capsys, 'write', '--from', 'A1')[0] == 0 and tag(capsys, 'read', '--into', 'A1')[0] == 0 and book()['A1']['grams'] == 442.5

def test_a_print_that_cannot_be_counted_after_the_copy_was_saved_is_still_said(state, h2d, monkeypatch, capsys, tmp_path):
    t = on_tag(Ntag()); plug(monkeypatch, t); tag(capsys, 'read', '--into', 'A1'); see = follow(h2d)[1]; old, new = str(tmp_path / 'old.bin'), str(tmp_path / 'new.bin')
    open(old, 'wb').write(bytes(t.memory)); assert tag(capsys, 'file', old, '--from', 'A1', '--save', new)[0] == 0
    see('IDLE', '1'); see('RUNNING', subtask_name='Not sliced here'); t.memory[:] = open(new, 'rb').read()
    code, out = tag(capsys, 'read', '--into', 'A1'); assert code == 3 and 'how much less is not known' in out

def test_a_copy_that_was_never_written_does_not_hold_an_erased_tag(state, h2d, monkeypatch, capsys, tmp_path):
    t = on_tag(Ntag()); plug(monkeypatch, t); old = tmp_path / 'old.bin'; old.write_bytes(bytes(t.memory))
    assert tag(capsys, 'file', str(old), '--dried', '--save', str(tmp_path / 'new.bin'))[0] == 0 and gl.tag_note(UID)['saved']
    erase(t); assert tag(capsys, 'write', '--again')[0] == 3 and t.written() == []              # nothing was cut short: there is nothing to finish
    gl.enter('SERIAL', held('A3', 'PETG'), 900.0); assert tag(capsys, 'write', '--from', 'A3')[0] == 0
    assert says(t).guard.remaining_g == 900 and gl.tag_note(UID) == {}

def test_a_saved_copy_is_not_entered_with_the_same_command(state, h2d, monkeypatch, capsys, tmp_path):
    """It entered the figure of the tag as it was, not the one just given."""
    old, new = tmp_path / 'old.bin', tmp_path / 'new.bin'; old.write_bytes(bytes(on_tag(Ntag()).memory))
    code, out = tag(capsys, 'file', str(old), '--from', 'A1', '--grams', '500', '--save', str(new), '--into', 'A1')
    assert code == 3 and '--into with --save' in out and not new.exists() and not book()

def test_a_blank_tag_with_a_file_still_to_be_written_is_blank_not_cut_short(state, h2d, monkeypatch, capsys, tmp_path):
    t = Ntag(); (tmp_path / 'a.bin').write_bytes(bytes(t.memory)); plug(monkeypatch, t)
    assert tag(capsys, 'file', str(tmp_path / 'a.bin'), '--from', 'A2', '--save', str(tmp_path / 'b.bin'))[0] == 0
    assert 'There is nothing on this tag yet' in tag(capsys, 'read')[1]


# ---------------------------------------------------------------- the card

windows = pytest.mark.windows

@pytest.fixture(scope='module')
def tk_root():
    import gc, tkinter as tk
    try: r = tk.Tk()
    except tk.TclError: pytest.skip('no screen for Tk')
    r.withdraw(); yield r
    gc.collect(); r.destroy()                               # the cards' pictures go here, on Tk's own thread: collected later on another, each waits a second for a loop that has ended

@pytest.fixture
def guard(tk_root, h2d, monkeypatch):
    """A guard with a real card, whose work off the Tk thread is done at once."""
    import guard_ui
    monkeypatch.setattr(guard_ui, 'studio_window', lambda pid=None: None); monkeypatch.setattr(guard_ui, 'theme', lambda: guard_ui.THEMES['dark'])
    monkeypatch.setattr(guard_ui.Card, '_native', lambda self, w, fade=True: None)
    g = fg.Guard(dict(CFG, learn=False), tk_root, standing=False)
    g.later = lambda work, then, otherwise=None: then(work())
    yield g
    for w in tk_root.winfo_children(): w.destroy()

def widgets(parent):
    yield parent
    for child in parent.winfo_children(): yield from widgets(child)

def texts(guard, kind='Label'): return [w.cget('text') for w in widgets(guard.card.win) if w.winfo_class() == kind]

def press(guard, text): next(w for w in widgets(guard.card.win) if w.winfo_class() == 'Button' and w.cget('text') == text).invoke()

def opened(guard, need=100.0):
    """The card of a plate that needs this much black PLA, on its Tag tab."""
    guard.card.tab = 'tag'; guard.deliver(fg.evaluate(needing(need), guard.cfg, 'Part'), full=True)
    return guard.card.res

def mark(res):
    import guard_ui
    return guard_ui.badge_of(guard_ui.TABS['tag'], res)

OWN = {'Read tag', 'Open tag file…', 'Write prints to tag', 'Finish the write', 'Note a drying', 'Correct…'}

@windows
def test_the_tab_is_an_extension_and_is_quiet_without_a_reader_and_a_tag(guard):
    import guard_ui
    assert 'guard_tagcard' in guard_ui.EXTENSIONS and guard_ui.TABS['tag']['build'] is tc.build_tab and fg.ACTIONS['tag_read'] is tc.read
    res = opened(guard)
    assert mark(res) is None and OWN & set(texts(guard, 'Button')) == {'Open tag file…'}
    assert [x for x in texts(guard) if 'reader' in x] == ['No tag reader is connected, and no tag was read. Open tag file… reads the copy of a tag that a phone app saved.']

@windows
def test_a_tag_is_read_into_a_tray_and_the_card_says_where_the_amount_is_from(guard, monkeypatch):
    t = on_tag(Ntag(), cost=20.0, currency='USD', claimed_g=400.0); plug(monkeypatch, t); opened(guard)
    press(guard, 'Read tag'); labels = texts(guard)
    assert 'PLA, Polar Filament' in labels and any(x.startswith('The tag says 742 g were left on 16 Dec') for x in labels)
    assert labels[labels.index('Tray'):][:4] == ['Tray', 'The guard counts', 'The tag says', 'This plate needs'] and {'?', '742 g', '100 g'} <= set(labels)
    assert any('This plate takes 2.00 USD of the spool' in x for x in labels) and not any('A3' in x for x in labels)    # PETG: not this tag's
    press(guard, 'Read into A1')
    assert book()['A1']['grams'] == 742.5 and any(x.startswith("Read from the spool's tag") for x in texts(guard)) and t.written() == []
    guard.card.select('check')
    assert any("the amounts are the ones read from the spools' tags" in x for x in texts(guard)) and not any('entered by hand' in x for x in texts(guard))

@windows
def test_an_amount_read_in_during_a_print_says_that_the_print_is_not_off_it_yet(guard, h2d, monkeypatch):
    plug(monkeypatch, on_tag(Ntag())); part(85.3); h2d.update(gcode_state='RUNNING', task_id='2', layer_num=1); opened(guard)
    press(guard, 'Read tag'); press(guard, 'Read into A1'); late = lambda: any('The running print is not taken off this yet' in x for x in texts(guard))
    assert late(); gl.JobWatch('SERIAL', CFG).see(h2d); opened(guard); assert not late() and book()['A1']['grams'] == pytest.approx(657.2, abs=1)

@windows
def test_the_prints_since_are_offered_and_written_only_when_pressed(guard, h2d, monkeypatch):
    t = on_tag(Ntag()); plug(monkeypatch, t); part(85.3); opened(guard); press(guard, 'Read tag'); press(guard, 'Read into A1')
    assert 'Write prints to tag' not in texts(guard, 'Button')
    print_part(h2d, gl.JobWatch('SERIAL', CFG), '2'); res = opened(guard)
    assert mark(res) == ('1', 'warn') and any('1 print since took 85 g: 657 g are left' in x for x in texts(guard)) and t.written() == []
    press(guard, 'Write prints to tag')
    assert says(t).guard.remaining_g == 657.2 and mark(res) is None and 'Write prints to tag' not in texts(guard, 'Button')
    assert 'The prints since: written to the tag and read back.' in texts(guard)

@windows
def test_a_tray_the_printer_measures_shows_how_far_the_tag_is_from_it(guard, monkeypatch):
    t = on_tag(Ntag(), colour='FFFFFF'); plug(monkeypatch, t); res = opened(guard); press(guard, 'Read tag')
    assert "The guard counts the printer's own reading: 88 g less than the tag says." in texts(guard)
    assert 'Read into A2' not in texts(guard, 'Button') and "Write A2's amount" in texts(guard, 'Button')
    assert mark(res) == ('!', 'warn') and not any("A1's" in x or 'A1' in x for x in texts(guard, 'Button') if x.startswith(('Read into', 'Write')))    # black, and the tag is white

@windows
def test_a_blank_tag_becomes_a_trays_and_a_cut_write_is_finished_from_the_card(guard, monkeypatch):
    t = Ntag(); reader = plug(monkeypatch, t); res = opened(guard); press(guard, 'Read tag')
    assert 'There is nothing on this tag yet.' in texts(guard) and "Write A2's amount" in texts(guard, 'Button') and "Write A1's amount" not in texts(guard, 'Button')
    n = len(reader.apdus); reader.takes = 2 * n + 10; press(guard, "Write A2's amount")          # it is read when it is laid on, and once more ahead of the write
    assert any(x.startswith('The write was cut short after ') for x in texts(guard)) and any(x.startswith('A write to this tag was cut short') for x in texts(guard))
    assert mark(res) == ('!', 'danger') and "Write A2's amount" not in texts(guard, 'Button')
    reader.tag = t; press(guard, 'Finish the write')
    assert says(t).guard.remaining_g == 655 and mark(res) is None

@windows
def test_a_figure_is_corrected_in_a_window_and_the_rest_stays(guard, monkeypatch):
    t = on_tag(Ntag(), dry_cycles=1, dried_on='2026-12-10'); plug(monkeypatch, t); opened(guard); press(guard, 'Read tag')
    press(guard, 'Note a drying'); assert says(t).guard.dry_cycles == 2
    press(guard, 'Correct…'); window = guard.card.asking
    entries = [w for w in widgets(window) if w.winfo_class() == 'Entry']
    assert [e.get() for e in entries] == ['742.5', '1000', '', '', '', '', '2', says(t).guard.dried_on]
    def fill(i, text): entries[i].delete(0, 'end'); entries[i].insert(0, text)
    save = next(w for w in widgets(window) if w.winfo_class() == 'Button')
    fill(4, 'last week'); save.invoke(); assert window.winfo_exists() and 'Bought on: a day, like 2026-12-24.' in [w.cget('text') for w in widgets(window) if w.winfo_class() == 'Label']
    fill(4, '2026-11-02'); fill(2, '19,90'); fill(3, 'eur'); fill(1, '750'); save.invoke()
    got = says(t); assert not window.winfo_exists() and (got.guard.purchased_on, got.guard.cost, got.guard.currency, got.fields['weight']) == ('2026-11-02', 19.9, 'EUR', 750)
    assert (got.guard.remaining_g, got.guard.remaining_at, got.guard.dry_cycles) == (742.5, '2026-12-16T19:00:00Z', 2)

@windows
def test_the_file_way_on_the_card(guard, monkeypatch, tmp_path):
    t = on_tag(Ntag()); old, new = tmp_path / 'spool.bin', tmp_path / 'new.bin'; old.write_bytes(bytes(t.memory)); res = opened(guard)
    monkeypatch.setattr(tc, 'ask_open', lambda guard: str(old)); monkeypatch.setattr(tc, 'ask_save', lambda guard, path: '')
    press(guard, 'Open tag file…'); assert any(x.endswith(', from spool.bin') for x in texts(guard))
    press(guard, 'Note a drying'); assert not new.exists() and not gl.tag_note(UID)                    # the dialog was closed: nothing is saved
    monkeypatch.setattr(tc, 'ask_save', lambda guard, path: str(new)); press(guard, 'Note a drying')
    assert tc.of_path(str(new)).contents.guard.dry_cycles == 1 and any(x.startswith('A changed copy was saved') for x in texts(guard)) and old.read_bytes() == bytes(t.memory)

@windows
def test_what_a_strangers_tag_says_is_shown_on_one_line_and_cut(guard, monkeypatch):
    t = Ntag('NTAG216'); data = ot.build_tag({'material': 'PLA', 'color_name': 'a\nb\x07c', 'manufacturer': 'x' * 16}, ot.GuardRecord(remaining_g=1), require=False)
    t.memory[16:16 + len(data)] = data; plug(monkeypatch, t); opened(guard); press(guard, 'Read tag')
    assert 'PLA a b c, xxxxxxxxxxxxxxxx' in texts(guard)

@windows
def test_a_write_cut_short_and_finished_on_the_card_ties_the_tray(guard, h2d, monkeypatch):
    t = Ntag(); reader = plug(monkeypatch, t); part(300.0); gl.enter('SERIAL', held(), 742.5); opened(guard); press(guard, 'Read tag')
    reader.takes = len(reader.apdus) + 10; press(guard, "Write A1's amount"); reader.tag = t; press(guard, 'Finish the write')
    print_part(h2d, gl.JobWatch('SERIAL', NO_LEARNING), '2'); opened(guard); press(guard, 'Read tag'); press(guard, 'Read into A1')
    assert book()['A1']['grams'] == 442.5 and verdict(600) == 'SHORT'

@windows
def test_a_print_counted_behind_the_open_correction_window_is_not_written_over(guard, h2d, monkeypatch):
    t = on_tag(Ntag()); plug(monkeypatch, t); part(300.0); opened(guard); press(guard, 'Read tag'); press(guard, 'Read into A1'); watch = gl.JobWatch('SERIAL', NO_LEARNING)
    def corrected(i, text, task):
        press(guard, 'Correct…'); window = guard.card.asking; entry = [w for w in widgets(window) if w.winfo_class() == 'Entry'][i]
        print_part(h2d, watch, task); entry.delete(0, 'end'); entry.insert(0, text); next(w for w in widgets(window) if w.winfo_class() == 'Button').invoke()
    corrected(2, '19,90', '2'); assert (says(t).guard.cost, says(t).guard.remaining_g, says(t).guard.remaining_at, used()) == (19.9, 742.5, '2026-12-16T19:00:00Z', [300.0])
    press(guard, 'Read into A1'); assert book()['A1']['grams'] == 442.5
    corrected(0, '430', '3'); assert (says(t).guard.remaining_g, says(t).guard.prints, used()) == (430, 1, [300.0])       # of the two prints, the one the figure shown had off it is in what was typed

@windows
def test_an_amount_typed_in_the_window_settles_no_doubt_that_came_after_it_opened_and_none_during_a_print(guard, h2d, monkeypatch):
    t = on_tag(Ntag()); plug(monkeypatch, t); part(300.0); opened(guard); press(guard, 'Read tag'); press(guard, 'Read into A1'); see = follow(h2d)[1]; see('IDLE', '1')
    def type_in(grams, meanwhile=lambda: None):
        press(guard, 'Correct…'); window = guard.card.asking; entry = next(w for w in widgets(window) if w.winfo_class() == 'Entry'); meanwhile()
        entry.delete(0, 'end'); entry.insert(0, grams); next(w for w in widgets(window) if w.winfo_class() == 'Button').invoke()
        return [w.cget('text') for w in widgets(window) if w.winfo_class() == 'Label'] if window.winfo_exists() else []
    def uncounted(): see('RUNNING', subtask_name='Not sliced here'); see('FINISH', subtask_name='Not sliced here')
    type_in('700', uncounted); assert says(t).guard.remaining_g == 700 and gl.tag_note(UID)['doubt']
    type_in('600'); assert says(t).guard.remaining_g == 600 and gl.tag_note(UID) == {}
    press(guard, 'Read into A1'); see('RUNNING', '3', layer_num=1)
    assert any('weigh it and write the amount when that print is over' in x for x in type_in('500')) and says(t).guard.remaining_g == 600

@windows
def test_a_tag_the_card_read_before_a_command_wrote_it_gives_no_print_back(guard, h2d, monkeypatch, capsys):
    plug(monkeypatch, on_tag(Ntag())); part(300.0); opened(guard); press(guard, 'Read tag'); press(guard, 'Read into A1'); print_part(h2d, gl.JobWatch('SERIAL', NO_LEARNING), '2')
    assert tag(capsys, 'write', '--prints')[0] == 0; press(guard, 'Read into A1'); assert book()['A1']['grams'] == 442.5

@windows
def test_a_tag_read_in_late_in_a_print_never_says_enough(guard, h2d, monkeypatch):
    plug(monkeypatch, on_tag(Ntag())); part(300.0); gl.enter('SERIAL', held('A3', 'PETG'), 5.0); see = follow(h2d)[1]; see('IDLE', '1')
    h2d.update(gcode_state='RUNNING', layer_num=90); see('RUNNING', layer_num=1); see('RUNNING', layer_num=90)
    opened(guard, 600.0); press(guard, 'Read tag'); press(guard, 'Read into A1')
    assert guard.card.res['worst'] == 'SHORT'; see('RUNNING', layer_num=90); assert book()['A1']['grams'] == 442.5 and verdict(600) == 'SHORT'

@windows
def test_the_card_asks_a_measured_tray_anew_when_it_writes_its_amount(guard, h2d, monkeypatch):
    """The card may be an hour old: the reading on it is from before the print that runs now."""
    t = Ntag(); plug(monkeypatch, t); part(300.0); opened(guard); press(guard, 'Read tag')
    h2d.update(gcode_state='RUNNING', layer_num=1, mapping=[1]); press(guard, "Write A2's amount")
    assert says(t).guard.remaining_g == 355 and "A2's 355 g: written to the tag and read back." in texts(guard)

@windows
def test_an_erased_tag_with_a_saved_copy_is_not_offered_to_be_finished(guard, monkeypatch, tmp_path):
    t = on_tag(Ntag()); plug(monkeypatch, t); old = tmp_path / 'old.bin'; old.write_bytes(bytes(t.memory)); opened(guard)
    monkeypatch.setattr(tc, 'ask_open', lambda guard: str(old)); monkeypatch.setattr(tc, 'ask_save', lambda guard, path: str(tmp_path / 'new.bin'))
    press(guard, 'Open tag file…'); press(guard, 'Note a drying'); erase(t); press(guard, 'Read tag')
    assert 'Finish the write' not in texts(guard, 'Button') and "Write A2's amount" in texts(guard, 'Button')

@windows
def test_after_a_missed_print_the_card_does_not_offer_the_tags_amount(guard, h2d, monkeypatch):
    plug(monkeypatch, on_tag(Ntag())); part(300.0); opened(guard, 600.0); press(guard, 'Read tag'); press(guard, 'Read into A1'); watch, see = follow(h2d); see('IDLE', '1')
    watch.followed = time.time() - 8 * 3600; h2d.update(gcode_state='FINISH', layer_num=100); see('FINISH', layer_num=100); res = opened(guard, 600.0)
    assert res['worst'] == 'UNKNOWN' and 'Read into A1' not in texts(guard, 'Button') and mark(res) == ('!', 'danger') and any('how much less is not known' in x for x in texts(guard))

def meters(guard, monkeypatch):
    """The tones of the meters drawn from now on."""
    import guard_ui
    tones, real = [], guard_ui.Card.meter
    monkeypatch.setattr(guard_ui.Card, 'meter', lambda self, parent, have, need, reserve=None, tone='ok', **grid: (tones.append(tone), real(self, parent, have, need, reserve, tone, **grid))[1]); return tones

@windows
def test_the_meter_has_the_colour_of_what_the_guard_counts_not_of_what_the_tag_says(guard, h2d, monkeypatch):
    plug(monkeypatch, on_tag(Ntag())); part(300.0); tones = meters(guard, monkeypatch); h2d.update(gcode_state='RUNNING', layer_num=1)
    opened(guard, 600.0); press(guard, 'Read tag'); assert set(tones) == {'muted'}; tones.clear()                     # not read in, and the spool prints
    press(guard, 'Read into A1'); assert tones[-1] == 'danger'; see = follow(h2d)[1]; see('RUNNING', layer_num=1); tones.clear(); opened(guard, 600.0); assert set(tones) == {'danger'}
    see('FINISH'); h2d.update(gcode_state='FINISH'); tones.clear(); opened(guard, 300.0); assert set(tones) == {'ok'}   # 442 g: enough, and counted
    see('RUNNING', '9', subtask_name='Not sliced here'); see('FINISH', '9', subtask_name='Not sliced here'); tones.clear(); opened(guard, 300.0); assert set(tones) == {'muted'}      # in doubt

@windows
def test_the_meter_of_a_tray_the_printer_measures_goes_by_its_reading(guard, h2d, monkeypatch):
    plug(monkeypatch, on_tag(Ntag(), 900.0, colour='FFFFFF')); guard.card.tab = 'tag'; guard.deliver(fg.evaluate(needing(800.0, colour='#FFFFFF'), guard.cfg, 'Part'), full=True)
    tones = meters(guard, monkeypatch); press(guard, 'Read tag'); assert set(tones) == {'danger'}

@windows
def test_finish_the_write_says_when_nothing_was_written_and_makes_it_at_the_next_press(guard, monkeypatch):
    """It said that the tag was whole, and let go of the write."""
    t = on_tag(Ntag(), dry_cycles=1); reader = plug(monkeypatch, t); res = opened(guard); press(guard, 'Read tag'); reader.takes = len(reader.apdus)
    press(guard, 'Note a drying'); assert any(x.startswith('The write was cut short after 0') for x in texts(guard)); reader.tag = t; press(guard, 'Finish the write')
    assert any(x.startswith('Nothing was written: the tag is as it was') for x in texts(guard)) and says(t).guard.dry_cycles == 1 and 'Finish the write' in texts(guard, 'Button') and mark(res) == ('!', 'warn')
    press(guard, 'Finish the write'); assert says(t).guard.dry_cycles == 2 and 'Finish the write' not in texts(guard, 'Button') and mark(res) is None

@windows
def test_finish_the_write_says_when_the_tag_holds_something_else_by_now(guard, monkeypatch):
    t = on_tag(Ntag(), dry_cycles=1); reader = plug(monkeypatch, t); opened(guard); press(guard, 'Read tag'); reader.takes = len(reader.apdus); press(guard, 'Note a drying')
    on_tag(t, 100.0); reader.tag = t; press(guard, 'Finish the write'); assert 'The write was not finished: the tag holds something else by now.' in texts(guard) and 'Finish the write' not in texts(guard, 'Button')
