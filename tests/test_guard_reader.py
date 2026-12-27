"""A tag on a USB reader (guard_reader), against a stand-in of winscard.dll with a tag's memory behind it (fake_reader.py), and
the file a phone app saves of one."""
import pytest

import guard_reader as gr
import guard_tag as ot
from fake_reader import Classic, Key, Ntag, plug
from test_guard_tag import build

ACR, OTHER = 'ACS ACR122U PICC Interface 0', 'ACS ACR1252 Dual Reader PICC 0'


def image(grams=742.5, **over):
    return ot.build_tag(build(**over), ot.GuardRecord(remaining_g=grams, remaining_at='2026-12-16T19:00:00Z'))

def spool(kind='NTAG215', grams=742.5, uid='04A7B862C21B90'):
    """A tag with a spool on it."""
    tag = Ntag(kind, uid); data = image(grams)
    tag.memory[16:16 + len(data)] = data
    return tag

def changed(dump, grams):
    """The area of a tag with another amount on it."""
    contents = ot.decode_tag(dump.area); contents.guard.remaining_g = grams
    return ot.place(dump.area, ot.rewrite(contents, contents.guard, tag_type=dump.kind))


# ---------------------------------------------------------------- reading

@pytest.mark.parametrize('name', (ACR, OTHER))
@pytest.mark.parametrize('kind, room', (('NTAG215', 496), ('NTAG216', 872)))
def test_a_tag_is_read_whole_with_its_number_and_its_type(monkeypatch, name, kind, room):
    tag = spool(kind); reader = plug(monkeypatch, tag, names=(name,))
    dump = gr.read(1)
    assert (dump.uid, dump.kind, dump.reader) == ('04A7B862C21B90', kind, name)
    assert dump.memory[:4 * tag.lock] == bytes(tag.memory[:4 * tag.lock]) and dump.room == len(dump.area) == room    # what a phone reads, not all there is
    assert ot.decode_tag(dump.area).guard.remaining_g == 742.5
    assert tag.written() == [] and reader.open == 0                                       # nothing written, and nothing held open

def test_the_guard_waits_for_a_tag_to_be_laid_on_the_reader(monkeypatch):
    reader = plug(monkeypatch); reader.arrives = (4, spool())
    assert gr.read(5).uid == '04A7B862C21B90' and reader.waits == 4

def test_no_reader_no_service_and_no_tag_are_told_apart(monkeypatch):
    for how in ({'names': ()}, {'service': False}, {'names': ('Windows Hello for Business 1',)}):
        plug(monkeypatch, **how); assert gr.readers() == []
        with pytest.raises(gr.NoReader, match='no tag reader is connected'): gr.read(0)
    reader = plug(monkeypatch); assert gr.readers() == [ACR]
    with pytest.raises(gr.TagGone, match='no tag was laid on the reader'): gr.read(0.01)
    assert reader.open == 0
    reader = plug(monkeypatch, spool()); reader.held = True
    with pytest.raises(gr.ReaderError, match='another program is using the tag reader'): gr.read(0)

def test_a_security_key_in_its_own_reader_is_passed_over(monkeypatch):
    reader = plug(monkeypatch, spool(), names=(ACR, 'Yubico YubiKey 0')); reader.keys['Yubico YubiKey 0'] = Key()
    assert gr.read(0).uid == '04A7B862C21B90'
    reader.tag = None
    with pytest.raises(gr.TagGone, match='what lies on Yubico YubiKey 0 is no NFC tag'): gr.read(0.01)


# ---------------------------------------------------------------- what is refused

@pytest.mark.parametrize('atr', (None, 'FF08', '0003'))
@pytest.mark.parametrize('name', (ACR, OTHER))
def test_a_bambu_spools_own_tag_is_refused_and_never_sent_an_authentication_or_a_write(monkeypatch, name, atr):
    """Told by its card name, by its SAK, or, on a reader that names every tag an Ultralight, by giving no page without a key."""
    tag = Classic()
    if atr: tag.atr = tag.atr[:13] + bytes.fromhex(atr) + tag.atr[15:]
    reader = plug(monkeypatch, tag, names=(name,))
    with pytest.raises(gr.ReaderError, match="A Bambu spool's own tag can only be read by the printer"): gr.read(0)
    assert all(c[0] == 0x30 for c in tag.sent) and (atr == '0003' or not reader.apdus)      # 60h and 61h are the keys' commands, A0h a write
    assert not any(a[1] in (0x82, 0x86, 0x88, 0xD6) for a in reader.apdus)

def test_another_type_is_refused_until_it_is_registered(monkeypatch):
    tag = spool('NTAG216'); tag.version = bytes.fromhex('0004040201001503'); plug(monkeypatch, tag)
    with pytest.raises(gr.ReaderError, match='not a tag the guard uses'): gr.read(0)
    monkeypatch.setattr(ot, 'TAG_TYPES', dict(ot.TAG_TYPES)); monkeypatch.setattr(ot, 'TAG_VERSIONS', dict(ot.TAG_VERSIONS))
    ot.register_tag_type('NTAG-BIG', 888, version=tag.version)
    dump = gr.read(0); assert dump.kind == 'NTAG-BIG'
    assert gr.write(dump, changed(dump, 9.0), 0).kind == 'NTAG-BIG'

def test_an_ntag213_is_refused(monkeypatch):
    plug(monkeypatch, Ntag('NTAG213'))
    with pytest.raises(gr.ReaderError, match='not a tag the guard uses'): gr.read(0)

def test_a_tag_whose_type_cannot_be_asked_is_refused(monkeypatch):
    tag = spool(); tag.version = b''; plug(monkeypatch, tag)
    with pytest.raises(gr.ReaderError, match='did not say what type it is'): gr.read(0)

@pytest.mark.parametrize('at, value, why', ((15, 0x0F, 'read only'), (12, 0x00, 'not set up'), (11, 0x01, 'locked'), (4 * 130, 0x02, 'locked'), (4 * 131 + 3, 0x20, 'password')))
def test_a_tag_that_may_not_be_written_is_said_before_anything_is(monkeypatch, at, value, why):
    tag = spool(); plug(monkeypatch, tag); dump = gr.read(0); area = changed(dump, 100.0)
    tag.memory[at] = value; began = []
    with pytest.raises(gr.ReaderError, match=why): gr.write(gr.read(0), lambda: began.append(1) or area, 0)
    assert tag.written() == [] and not began


# ---------------------------------------------------------------- writing

def test_only_the_pages_that_change_are_written_and_they_are_read_back(monkeypatch):
    tag = spool(); plug(monkeypatch, tag); dump = gr.read(0); before = bytes(tag.memory); area = changed(dump, 657.2)
    back = gr.write(dump, area, 0)
    assert ot.decode_tag(back.area).guard.remaining_g == 657.2 and tag.area()[:496] == area
    differ = {p for p in range(135) if before[4 * p:4 * p + 4] != tag.memory[4 * p:4 * p + 4]}
    assert set(tag.written()) == differ | ({4} if len(differ) > 1 else set()) and len(differ) < 5    # page 4 holds the message's length
    assert all(4 <= p <= 129 for p in tag.written())                                    # never the number, the lock bytes, the container or the configuration
    assert before[:16] == tag.memory[:16] and before[4 * 130:] == tag.memory[4 * 130:]
    del tag.sent[:]; gr.write(back, area, 0); assert tag.written() == []                   # the same again: nothing to write

def test_a_new_tag_gets_its_length_last(monkeypatch):
    tag = Ntag(); plug(monkeypatch, tag); dump = gr.read(0)
    gr.write(dump, ot.place(dump.area, image()), 0)
    assert tag.written()[-1] == 4 and tag.written().count(4) == 1                          # it is empty already: no need to empty it first
    assert ot.decode_tag(tag.area()).fields['material'] == 'PETG'

def test_what_stands_before_the_message_stays(monkeypatch):
    """Older tags leave the factory with a Lock Control TLV, and the length then lies across two pages."""
    tag = Ntag(); tag.memory[16:24] = bytes.fromhex('01038808660300FE'); plug(monkeypatch, tag); dump = gr.read(0)
    area = ot.place(dump.area, image()); back = gr.write(dump, area, 0)
    assert back.area[:5] == bytes.fromhex('0103880866') and ot.decode_tag(back.area).guard.remaining_g == 742.5
    assert tag.written()[-1] == 5

def every_cut(monkeypatch, make, area_of):
    """The tag after a write that was cut at each exchange in turn: (the exchange, the tag, what was said)."""
    for takes in range(400):
        tag = make(); reader = plug(monkeypatch, tag); dump = gr.read(0); area, before = area_of(dump), bytes(tag.memory)
        reader.takes = takes
        try: gr.write(dump, area, 0)
        except gr.ReaderError as e: yield takes, tag, before, area, e
        else: return

def test_a_tag_taken_away_at_any_moment_never_reads_as_a_wrong_amount(monkeypatch):
    """Whatever exchange the tag goes at, it holds the old amount, the new one, or reads as cut short."""
    seen = set()
    for takes, tag, before, area, e in every_cut(monkeypatch, spool, lambda dump: changed(dump, 99.0)):
        memory = tag.area()[:496]
        if ot.cut_short(memory): what = 'cut'; assert isinstance(e, gr.CutShort) and 'cut short after' in str(e)
        else: what = ot.decode_tag(memory).guard.remaining_g; assert what in (742.5, 99.0)
        if bytes(tag.memory) != before: assert isinstance(e, gr.CutShort)                    # and it is said whenever the tag is not as it was
        seen.add(what)
    assert seen == {742.5, 'cut', 99.0}

def test_a_cut_write_of_a_new_tag_leaves_one_that_reads_as_empty(monkeypatch):
    for takes, tag, before, area, e in every_cut(monkeypatch, Ntag, lambda dump: ot.place(dump.area, image())):
        found = ot.find_ndef(tag.area())
        assert found[2] == 0 or tag.area()[:496] == area

def test_a_page_the_tag_does_not_take_is_said(monkeypatch):
    tag = spool(); plug(monkeypatch, tag); dump = gr.read(0); area = changed(dump, 99.0)
    tag.nak = {4}
    with pytest.raises(gr.Refused, match='did not take page 4. Nothing was written'): gr.write(dump, area, 0)
    assert ot.decode_tag(tag.area()).guard.remaining_g == 742.5
    tag.nak = {gr.steps(dump.memory, dump.holding(area))[1][0]}
    with pytest.raises(gr.CutShort, match='cut short after 1 of'): gr.write(dump, area, 0)
    assert ot.cut_short(tag.area())

def unheard(tag, nth):
    """The tag takes its nth page written from now on, and the reader does not hear that it did: it answers 63 00, as for a refusal."""
    raw, seen = tag.raw, []
    def answer(command):
        out = raw(command)
        if command[0] == 0xA2:
            seen.append(1)
            if len(seen) == nth: return None
        return out
    tag.raw = answer

def test_a_page_whose_answer_was_lost_is_not_taken_for_a_refusal(monkeypatch):
    tag = spool(); plug(monkeypatch, tag); dump = gr.read(0); area = changed(dump, 99.0); unheard(tag, 1)
    with pytest.raises(gr.CutShort, match='cut short after 0 of .* whether the tag took the first is not known'): gr.write(dump, area, 0)
    assert ot.cut_short(tag.area())

def test_a_last_page_whose_answer_was_lost_leaves_a_whole_tag(monkeypatch):
    tag = spool(); plug(monkeypatch, tag); dump = gr.read(0); area = changed(dump, 99.0); unheard(tag, len(gr.steps(dump.memory, dump.holding(area))))
    assert ot.decode_tag(gr.write(dump, area, 0).area).guard.remaining_g == 99.0

def test_a_refusal_that_cannot_be_checked_is_a_write_cut_short(monkeypatch):
    """The tag answers nothing more after the page: whether it took it is not known."""
    tag = spool(); plug(monkeypatch, tag); dump = gr.read(0); area, raw, gone = changed(dump, 99.0), tag.raw, []
    def silent(command):
        if command[0] == 0xA2: gone.append(1)
        return None if gone else raw(command)
    tag.raw = silent
    with pytest.raises(gr.CutShort, match='cut short after 0'): gr.write(dump, area, 0)

def test_a_page_the_tag_took_and_did_not_keep_is_found_on_reading_it_back(monkeypatch):
    tag = spool(); plug(monkeypatch, tag); dump = gr.read(0); area = changed(dump, 99.0)
    tag.worn = {gr.steps(dump.memory, dump.holding(area))[1][0]}
    with pytest.raises(gr.CutShort, match='does not hold what was written'): gr.write(dump, area, 0)

def test_the_guards_end_waits_for_the_pages_of_a_write_and_for_nothing_else(monkeypatch):
    import threading
    tag = spool(); reader = plug(monkeypatch, tag); dump = gr.read(0); area, at, go = changed(dump, 99.0), threading.Event(), threading.Event()
    raw = tag.raw
    def slow(command):
        if command[0] == 0xA2: at.set(); go.wait(5)
        return raw(command)
    tag.raw = slow; t = threading.Thread(target=lambda: gr.write(dump, area, 0)); t.start(); at.wait(5)
    threading.Timer(0.1, go.set).start(); gr.finish(); assert ot.decode_tag(tag.area()).guard.remaining_g == 99.0
    t.join(); assert not gr.WRITING.is_set()
    with pytest.raises(gr.TagGone): plug(monkeypatch); gr.write(dump, area, 0)                  # no tag: it never began
    assert not gr.WRITING.is_set()

def test_another_tag_or_one_that_changed_is_not_written(monkeypatch):
    tag = spool(); reader = plug(monkeypatch, tag); dump = gr.read(0); area, began = changed(dump, 99.0), []
    reader.tag = spool(uid='04112233445566')
    with pytest.raises(gr.ReaderError, match='another tag lies on the reader'): gr.write(dump, lambda: began.append(1) or area, 0)
    reader.tag = spool(grams=500.0)
    with pytest.raises(gr.ReaderError, match='has changed since it was read'): gr.write(dump, lambda: began.append(1) or area, 0)
    assert not began and reader.tag.written() == []

def test_no_page_outside_the_user_memory_can_be_asked_for(monkeypatch):
    plug(monkeypatch, spool())
    with gr.tag(0) as t:
        for page in (0, 2, 3):
            with pytest.raises(gr.ReaderError, match='not one the guard writes'): t.write(page, bytes(4))


# ---------------------------------------------------------------- the phone way

def flipper(tag):
    """The tag as NFC Tools and the Flipper Zero write it in a .nfc file."""
    return ('Filetype: Flipper NFC device\nVersion: 4\nDevice type: NTAG/Ultralight\nUID: ' + tag.uid.hex(' ').upper() + '\nATQA: 00 44\nSAK: 00\nMifare version: '
            + tag.version.hex(' ').upper() + f'\nPages total: {tag.pages}\n' + ''.join(f'Page {n}: {tag.memory[4 * n:4 * n + 4].hex(" ").upper()}\n' for n in range(tag.pages))
            + 'Failed authentication attempts: 0\n').encode()

@pytest.mark.parametrize('kind', ('NTAG215', 'NTAG216'))
def test_a_file_reads_as_the_tag_and_goes_back_in_its_own_form(kind):
    tag = spool(kind)
    for form, data in (('.bin', bytes(tag.memory)), ('.nfc', flipper(tag))):
        dump = gr.of_file(data)
        assert (dump.uid, dump.kind) == ('04A7B862C21B90', kind) and ot.decode_tag(dump.area).guard.remaining_g == 742.5
        new = gr.to_file(dump, changed(dump, 99.0), data); again = gr.of_file(new)
        assert len(new) == len(data) and ot.decode_tag(again.area).guard.remaining_g == 99.0
        assert again.memory[:16] == dump.memory[:16] and again.memory[4 * tag.lock:] == dump.memory[4 * tag.lock:]   # a phone that writes the whole file changes no lock
        if form == '.nfc': assert [a for a, b in zip(data.splitlines(), new.splitlines()) if a != b and not a.startswith(b'Page ')] == []

def test_a_file_that_is_no_tags_whole_memory_is_refused():
    whole = bytes(spool().memory)
    for data in (b'', b'hello', whole[:504], bytes(1024), bytes(540), whole + bytes(8), b'Filetype: Flipper NFC device\nPage 0: zz\n',
                 flipper(spool()).replace(b'11 03\n', b'0F 03\n')):
        with pytest.raises(gr.ReaderError, match='file'): gr.of_file(data)
    blank = bytearray(whole); blank[:9] = bytes(9)
    assert gr.of_file(bytes(blank)).uid == ''                                              # a file made up without a tag has no number
