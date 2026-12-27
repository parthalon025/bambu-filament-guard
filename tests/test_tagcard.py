"""A spool's own tag before the user (guard_tagcard): the card's Tag tab, its buttons and what they do, and the `tag` command. The
reader and the tag on it are stand-ins (fake_reader.py); the card is a real one, and a machine without a screen skips it."""
import json

import pytest

import filament_guard as fg
import guard_ledger as gl
import guard_tag as ot
import guard_tagcard as tc
from fake_reader import Ntag, plug
from helpers import CFG, needing, part, printing, running, spool as loaded
from test_guard_reader import flipper

UID = '04A7B862C21B90'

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


# ---------------------------------------------------------------- the command

def tag(capsys, *args):
    code = fg.main(['tag', *args]); out = capsys.readouterr(); return code, out.out.strip()

def test_tag_read_says_what_is_on_it_and_writes_nothing(monkeypatch, capsys):
    t = on_tag(Ntag(), dry_cycles=2, dried_on='2026-12-10', cost=24.99, currency='USD'); plug(monkeypatch, t)
    code, out = tag(capsys, 'read')
    assert code == 0 and f'NTAG215, number {UID}' in out and 'PLA, Polar Filament' in out and 'The tag says 742 g are left, written on 16 Dec' in out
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
    watch = gl.JobWatch('SERIAL', CFG); print_part(h2d, watch, '2')
    scan = tc.look(tc.guard_reader.read(0)); what = tc.with_prints(scan); print_part(h2d, watch, '3')
    tc.put(scan, what, 0)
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

def test_a_write_the_tag_refused_at_its_first_page_leaves_it_as_it_was(state, h2d, monkeypatch, capsys):
    t = Ntag(); plug(monkeypatch, t); t.nak = {5}
    code, out = tag(capsys, 'write', '--from', 'A2'); assert code == 3 and out == 'the tag did not take page 5. Nothing was written'
    assert 'There is nothing on this tag yet' in tag(capsys, 'read')[1]                   # and not that a write to it was cut short

def test_a_write_that_arrived_though_the_guard_never_heard_is_not_taken_off_twice(state, h2d, monkeypatch, capsys):
    t = on_tag(Ntag()); reader = plug(monkeypatch, t); part(85.3); tag(capsys, 'read', '--into', 'A1'); print_part(h2d, gl.JobWatch('SERIAL', CFG), '2')
    scan = tc.look(tc.guard_reader.read(0)); n = len(reader.apdus); what = tc.with_prints(scan)
    monkeypatch.setattr(gl, 'arrived', lambda uid: (_ for _ in ()).throw(fg.StateBusy('held')))    # the tag is written, the state file is not
    with pytest.raises(fg.StateBusy): tc.put(scan, what, 0)
    monkeypatch.undo(); monkeypatch.setattr(fg, 'STATE_DIR', str(state)); plug(monkeypatch, t)
    assert len(gl.tag_note(UID)['used']) == 1 and tc.left_of(tc.look(tc.guard_reader.read(0))) == 657.2 and gl.tag_note(UID) == {}

def test_a_newer_guards_and_a_newer_standards_tags_are_not_spoilt(state, h2d, monkeypatch, capsys):
    t = Ntag(); plug(monkeypatch, t)
    fields = {'material': 'PLA', 'tag_version': 2.004}
    data = ot.build_tag(fields, ot.GuardRecord(remaining_g=5), require=False); t.memory[16:16 + len(data)] = data
    code, out = tag(capsys, 'read'); assert code == 0 and 'newer major version' in out
    assert tag(capsys, 'write', '--from', 'A2')[0] == 3 and t.written() == []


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
    assert 'PLA, Polar Filament' in labels and any(x.startswith('The tag says 742 g are left, written on 16 Dec') for x in labels)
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
    n = len(reader.apdus); reader.takes = n + 10; press(guard, "Write A2's amount")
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
