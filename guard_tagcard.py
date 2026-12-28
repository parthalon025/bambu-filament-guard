"""A spool's own OpenTag3D tag in the guard: the card's Tag tab with its buttons and what they do, and the `tag` command.

It is a module of its own, as guard_nozzle is: guard_tag knows what a tag's bytes mean, guard_reader reaches a tag,
guard_ledger counts, and this puts the three before the user. On the card it is an extension (guard_ui.EXTENSIONS names
it): imported, it registers the tab, the buttons and their actions.

Nothing here writes to a tag by itself. Each write is one press of a button, or one command, and is of what that names:
  a tray's amount   what the guard counts for the tray, or the printer's reading less what the running print still needs,
                    with the prints kept for the spool; a tag with no spool on it becomes that spool's
  the prints        what the prints counted since the tag was written took (guard_ledger.on_tags)
  a drying          one more, on that day
  a correction      the figures typed in the window
  the write again   one that was cut short, from what guard_ledger.begin_write kept of it
The tag last read stays on the tab until another is read, whichever plate the card shows. It came from a USB reader or
from a file a phone app saved, and a change goes back the way it came: to the tag on the reader, or into a new file."""
import os, sys, copy, json, time, hashlib, datetime
from dataclasses import dataclass, field
import filament_guard as fg
import guard_ledger, guard_reader, guard_tag

APART = 10.0                                # grams from which the tag and the printer's reading are said to differ: a printer that
                                            # reports a percentage moves in steps of 10 g on a 1 kg spool
SHOWN = 60                                  # characters of a text off a tag that are shown: anyone can write to one
SEEN = {'scan': None, 'busy': None, 'said': None}      # what the tab shows: the tag last read; what is under way; (what came of the last press, its tone)


@dataclass
class Scan:
    """A tag as it was read, and what it says. contents: guard_tag.TagContents, None where it holds no spool; blank: it
    holds nothing; cut: a write to it was cut short; why: what it holds instead. path, data: the file it came from."""
    dump: guard_reader.Dump
    contents: guard_tag.TagContents | None = None
    blank: bool = False
    cut: bool = False
    why: str = ''
    newer: bool = False
    path: str = ''
    data: bytes = b''

    @property
    def uid(self): return self.dump.uid or None

    @property
    def message(self): return known_by(self.dump.area)

    @property
    def note(self): return self.noted()

    def noted(self, state=None):
        """What is known of its spool beside what it says (guard_ledger.tag_note), now or in this state."""
        return guard_ledger.tag_note(self.uid, self.message, state)

    @property
    def unmade(self):
        """Was a write to it begun of which it took nothing? It is whole, as it was, and the write can still be made."""
        return bool(self.contents and self.message and kept_whole(self.note.get('pending')) == self.message)

    @property
    def free(self):
        """May it be made a spool's tag? Not one that says it is of a newer OpenTag3D (that is a spool's, and only this
        guard cannot read it), nor one whose write can still be finished."""
        return self.contents is None and not self.newer and not (self.cut and self.note.get('pending'))

    @property
    def other(self):
        """Does it hold a message that is no spool's: a link, a contact?"""
        return self.contents is None and not (self.newer or self.blank or self.cut)

def kept_whole(pending):
    """The message a tag held, and holds, when nothing of the write kept (guard_ledger.begin_write) reached it; '' else. Only
    from that message can the write still be made: made from a later one, it wrote the amount of before a weigh-in back."""
    return pending['before'] if pending and pending.get('unmade') else ''

def known_by(area):
    """The name guard_ledger keeps a tag's message by, '' for none: short, as the state file holds one for each message known."""
    found = guard_tag.find_ndef(area)
    return hashlib.sha256(guard_tag.unwrap_tlv(area)).hexdigest()[:32] if found and found[2] else ''

def look(dump, path='', data=b''):
    """What a tag that was read says, as a Scan. A write begun and not yet seen (guard_ledger.begin_write) is done when
    the tag holds its message: the read back of a reader's write, or a phone that wrote the file."""
    scan, found = Scan(dump, path=path, data=data), guard_tag.find_ndef(dump.area)
    if scan.uid and (scan.message or found): guard_ledger.arrived(scan.uid, scan.message, not path)
    if found and not found[2]: scan.cut = guard_tag.cut_short(dump.area) or bool(scan.note.get('pending')); scan.blank = not scan.cut
    elif not found and not any(dump.area): scan.blank = True
    else:
        try: scan.contents = guard_tag.decode_tag(dump.area)
        except guard_tag.OpenTagError as e: scan.why, scan.newer = str(e), isinstance(e, guard_tag.UnsupportedVersionError)
    return scan


# ---------------------------------------------------------------- what is written
# Each of these gives the Write for a scan by the state file as it is when the tag lies there (state): put calls it then. Worked
# out when the button was pressed, a print counted while the guard waited for the tag was neither in the amount nor kept.

@dataclass
class Write:
    """What goes on a tag: area, its memory for messages. holds: the prints kept for it that are in its amount; settles: the
    amount is known whatever a print the guard could not count drew; spool: whose it is, as (the printer's serial, the
    tray's label), where that is named; counted: the amount is what the guard counts there; typed: the user gave it; enters: (tray, grams),
    where it is to be entered for that tray too; new: the tag had no spool on it; again: a write that was cut short, once more."""
    area: bytes
    holds: list = field(default_factory=list)
    settles: bool = False
    spool: tuple | None = None
    counted: bool = False
    typed: bool = False
    enters: tuple | None = None
    new: bool = False
    again: bool = False

    @property
    def dated(self):
        """When the amount in it was so, or None."""
        return guard_tag.when(guard_tag.decode_tag(self.area).guard.remaining_at)

def filled(scan, image, holds=(), **how): return Write(guard_tag.place(scan.dump.area, image), list(holds), **how)

def not_while_printing(scan, state):
    """An amount weighed while a print draws on the spool is not what will be left of it, and how much of the print is
    still to come cannot be read off a scale."""
    if guard_ledger.drawing(state, scan.uid, scan.message): raise guard_tag.OpenTagError('a print is drawing on this spool: weigh it and write the amount when that print is over')

def with_amount(scan, state, tray, grams, filament=None, at=None, **how):
    """What is on the spool now (grams), with the prints kept for it. tray: the one it is in, for a tag that
    holds no spool yet; None leaves the tag's own filament unquestioned. at: when that was so (now, when not given; 0: not
    known, and the tag then does not say: dated now, it would pass for one weighed during the print that runs).
    how: the rest of the Write."""
    stamped = guard_tag.stamp(at) if at != 0 else None
    if scan.contents is None:
        if not scan.free: raise guard_tag.OpenTagError('a write to this tag was cut short: finish it first' if scan.cut else scan.why)
        if tray is None: raise guard_tag.OpenTagError('there is no spool on this tag yet: name the tray its spool is in')
        record = guard_tag.GuardRecord(remaining_g=round(grams, 1), remaining_at=stamped, claimed_g=round(grams, 1))
        return filled(scan, guard_tag.new_tag(tray, record, filament, tag_type=scan.dump.kind), settles=True, new=True, **how)
    why = guard_tag.mismatch(scan.contents, tray) if tray else None
    if why: raise guard_tag.OpenTagError(f"this tag is another spool's: {why}. To use it for this one, erase it with a phone app first")
    if how.get('typed'): not_while_printing(scan, state)
    used = scan.noted(state).get('used', [])
    record = guard_tag.with_prints(scan.contents, used)
    record.remaining_g, record.remaining_at = round(grams, 1), stamped
    if record.claimed_g is None: record.claimed_g = round(grams + (record.delivered_g or 0.0), 1)    # what the spool was said to hold when the tag was first written: its own accuracy is what it gave of that
    return filled(scan, guard_tag.rewrite(scan.contents, record, tag_type=scan.dump.kind), used, settles=True, **how)

def with_tray(scan, state, serial, tray, filament=None, typed=None):
    """What the spool in a tray holds: typed, the grams the user gives for it, which are then entered for a tray the printer
    does not measure; else what the guard counts there now, or the printer's own reading. A tag says what is left after the
    print that runs, so what that still needs (after) comes off a reading; off a counted amount it has come already, or
    comes when the guard counts it."""
    label, spool = tray['label'], (serial, tray['label'])
    if tray.get('uncounted') and (measured(tray) or typed is not None): raise guard_tag.OpenTagError(f'a print the guard cannot count is drawing on {label}: write its amount when that print is over')
    if typed is not None:
        if tray.get('after') is not None: raise guard_tag.OpenTagError(f'a print is drawing on {label}: weigh the spool and write the amount when that print is over')
        return with_amount(scan, state, tray, typed, filament, typed=True, spool=spool, enters=None if measured(tray) else (tray, typed))
    if measured(tray): return with_amount(scan, state, tray, reading_of(tray) if tray.get('after') is None else tray['after'], filament, spool=spool)
    entry = state.get('spools', {}).get(serial, {}).get(label)
    if entry and guard_ledger.identity(tray) != [entry['type'], entry['colour']]: raise guard_tag.OpenTagError(f'{label} holds another spool now: check again')
    if not entry or entry.get('stale'): raise guard_tag.OpenTagError(f'the amount in {label} is not known: enter it first')
    return with_amount(scan, state, tray, entry['grams'], filament, guard_ledger.as_of(state, serial, entry), counted=True, spool=spool)

def spool_on(scan):
    if scan.contents is None: raise guard_tag.OpenTagError('a write to this tag was cut short: finish it first' if scan.cut else scan.why or 'there is no spool on this tag yet')
    return scan.contents

def with_prints(scan, state):
    contents, used = spool_on(scan), scan.noted(state).get('used', [])
    if not used: raise guard_tag.OpenTagError('no print was counted for this spool since its tag was written')
    return filled(scan, guard_tag.rewrite(contents, guard_tag.with_prints(contents, used), tag_type=scan.dump.kind), used)

def with_drying(scan, state, day=''):
    contents = spool_on(scan)
    try: day = datetime.date.fromisoformat(day).isoformat() if day else datetime.date.today().isoformat()
    except ValueError: raise guard_tag.OpenTagError(f'{day!r} is no day: write it like 2026-12-24') from None
    record = copy.deepcopy(contents.guard)
    record.dry_cycles, record.dried_on = (record.dry_cycles or 0) + 1, max(day, record.dried_on or day)
    return filled(scan, guard_tag.rewrite(contents, record, tag_type=scan.dump.kind))

# The correction window's fields: (the guard record's name for it, or 'weight' of the standard record; its words; how it is read)
FIGURES = (('remaining_g', 'Left on the spool, in grams', float), ('weight', 'Full spool, in grams', float), ('cost', 'Price of the spool', float), ('currency', 'Currency', str),
           ('purchased_on', 'Bought on', datetime.date), ('opened_on', 'Opened on', datetime.date), ('dry_cycles', 'Times dried', int), ('dried_on', 'Last dried on', datetime.date))

def figures(scan):
    """What each field of the correction window opens with, as text."""
    guard, fields = scan.contents.guard, scan.contents.fields
    values = {key: getattr(guard, key, None) for key, _, _ in FIGURES}
    values['remaining_g'], values['weight'] = guard_tag.left_on(scan.contents, scan.note), fields.get('weight') or None
    return {key: '' if v is None else f'{v:g}' if isinstance(v, float) else str(v) for key, v in values.items()}

def corrected(scan, state, typed, opened, note):
    """The write for the figures typed, by the field; those left as they opened (opened: figures, as the window showed them)
    stay as they are on the tag. An amount that was typed is what is on the spool now: the prints that were off the figure
    shown (note: scan.note then) are in it, and one counted since is not. With the figures of the moment of Save, a print
    counted behind the open window made the amount look typed, and wrote it back over that print."""
    contents = spool_on(scan)
    changed = {key: typed[key].strip() for key, _, _ in FIGURES if typed.get(key, opened[key]).strip() != opened[key]}
    if not changed: raise guard_tag.OpenTagError('nothing was changed')
    values = {}
    for key, words, kind in FIGURES:
        text = changed.get(key)
        if text is None: continue
        value = None
        if text:
            try: value = datetime.date.fromisoformat(text).isoformat() if kind is datetime.date else int(text) if kind is int else text.upper() if kind is str else fg.typed_grams(text)
            except ValueError: value = None
            sound = guard_tag.GUARD_SOUND.get(key, lambda v: type(v) is float and 1 <= v <= 65535)
            if value is None or not sound(value):
                raise guard_tag.OpenTagError(f"{words}: {'a day, like 2026-12-24' if kind is datetime.date else 'up to 8 letters' if kind is str else 'a number'}")
        elif key in ('remaining_g', 'weight'): raise guard_tag.OpenTagError(f'{words}: a number')
        values[key] = value
    weighed = 'remaining_g' in values
    if weighed: not_while_printing(scan, state)
    used = note.get('used', []) if weighed else []
    record = guard_tag.with_prints(contents, used)
    weight = values.pop('weight', None)
    for key, value in values.items(): setattr(record, key, value)
    if weighed:
        record.remaining_at = guard_tag.stamp()
        if record.claimed_g is None: record.claimed_g = round(record.remaining_g + (record.delivered_g or 0.0), 1)
    image = guard_tag.rewrite(contents, record, fields={'weight': weight} if weight else None, tag_type=scan.dump.kind)
    return filled(scan, image, used, settles=weighed and scan.noted(state).get('doubted') == note.get('doubted'), typed=weighed)

def finishing(scan, state):
    """The write that was cut short, once more. Of a write begun on another computer nothing is kept here."""
    pending = scan.noted(state).get('pending')
    if kept_whole(pending) != scan.message if kept_whole(pending) else not scan.cut: raise guard_tag.OpenTagError('no write to this tag was cut short')
    if not pending: raise guard_tag.OpenTagError("what was being written is not known on this computer: write a tray's amount to it, and it is that spool's again")
    return Write(bytes.fromhex(pending['area']), again=True)

def put(scan, what, seconds=guard_reader.WAIT, path=''):
    """Writes what(scan, state) (a Write) to the tag the scan was read from, on the reader, or into the file `path` for a scan
    of a file. Worked out and noted (guard_ledger.begin_write) in one step of the state file, once the tag lies there. Gives
    (the tag as it is then: read back, or, of a file, the scan as it was, as the tag still holds that; what it says is on
    the spool, in grams)."""
    made = []
    def begin(state):
        w = what(scan, state); made.append(w)
        if scan.path:                                                       # before it is noted: without a file, no phone can write it
            data = guard_reader.to_file(scan.dump, w.area, scan.data)
            with open(path, 'wb') as f: f.write(data)
        if scan.uid: guard_ledger.begin_write(state, scan.uid, w, scan.message, known_by(w.area), bool(scan.path))
        elif w.enters: guard_ledger.note_entry(state, w.spool[0], *w.enters)
        return w.area
    begun = lambda: fg.update_state(begin)
    if scan.path: begun()
    else:
        try: scan = look(guard_reader.write(scan.dump, begun, seconds))
        except guard_reader.Refused:
            if scan.uid and not made[-1].again: guard_ledger.no_write(scan.uid)   # of one cut short before, the tag still holds a part
            raise
    return scan, guard_tag.remaining_of(guard_tag.decode_tag(made[-1].area))


# ---------------------------------------------------------------- in words

def plain(text):
    """A text off a tag as it may be shown: on one line, printable, and no longer than SHOWN."""
    text = ' '.join(''.join(c if c.isprintable() else ' ' for c in str(text or '')).split())
    return text if len(text) <= SHOWN else text[:SHOWN - 1] + '…'

def spool_name(contents):
    f = contents.fields
    kind = '-'.join(x for x in (plain(f.get('material')), plain(f.get('material_mod'))) if x)
    maker = plain(f.get('manufacturer'))
    return ' '.join(x for x in (kind, plain(f.get('color_name'))) if x) + (f', {maker}' if maker and maker != 'Unknown' else '')

def colour_of(contents): return '#' + str(contents.fields.get('color_1') or '808080FF')[:6]

def coloured(contents, tray): return fg.colour_distance(tray.get('colour') or '', colour_of(contents)) <= fg.DEFAULTS['colour_tolerance']

def prints_text(n): return f"{n} print{'s' if n != 1 else ''}"

def at_text(at): return time.strftime('on %d %b at %H:%M', time.localtime(at))

def amount_lines(scan):
    """[(line, tone)]: what the tag says is left, and what has come off it since."""
    guard, note = scan.contents.guard, scan.note
    if guard.remaining_g is None: return [('The tag does not say how much is left on the spool.', 'muted')]
    at, used = guard_tag.when(guard.remaining_at), note.get('used', [])
    lines = [(f'The tag says {guard.remaining_g:.0f} g ' + (f'were left {at_text(at)}.' if at else 'are left.'), 'text')]
    if used:
        lines.append((f"{prints_text(len(used))} since took {sum(p['g'] for p in used):.0f} g: {guard_tag.left_on(scan.contents, note):.0f} g are left. "
                      f"{'They are' if len(used) != 1 else 'It is'} not on the tag yet.", 'warn'))
    if note.get('doubt'): lines.append((f"The spool may hold less than that, and how much less is not known: {note['doubt']}. Weigh it, enter the amount and write it to the tag.", 'danger'))
    return lines

def history_text(scan):
    """What else the tag keeps of its spool, on one line; '' for nothing."""
    g, out = scan.contents.guard, []
    if g.delivered_g is not None:
        gave = f"{prints_text(g.prints or 0)} took {g.delivered_g:.0f} g"
        if g.remaining_g == 0 and g.accuracy is not None: gave += f' of the {g.claimed_g:.0f} g it was said to hold ({g.accuracy * 100:.0f} %)'
        out.append(gave)
    if g.dry_cycles or g.dried_on: out.append(f"dried {g.dry_cycles or 1} time{'s' if (g.dry_cycles or 1) != 1 else ''}" + (f', last on {g.dried_on}' if g.dried_on else ''))
    if g.opened_on: out.append(f'opened on {g.opened_on}')
    if g.purchased_on: out.append(f'bought on {g.purchased_on}')
    if g.cost is not None: out.append(f"{g.cost:.2f} {plain(g.currency)}".strip())
    text = ' · '.join(out)
    return text[:1].upper() + text[1:]

def state_text(scan):
    """What a tag without a spool on it is, in a line."""
    if scan.cut:
        return 'A write to this tag was cut short: its message is empty, with a spool\'s data behind it (an app that erased it may leave the same).' + (
            ' Lay it back and press Finish the write.' if scan.note.get('pending') else " What was being written is not known on this computer: write a tray's amount to it, and it is that spool's again, without its history.")
    if scan.blank: return 'There is nothing on this tag yet.'
    if scan.newer: return f'The guard cannot read this tag: {plain_long(scan.why)}'
    return f'There is no spool on this tag: {plain_long(scan.why)}. A write puts one there, and what it holds now is gone.'

def plain_long(text): return ' '.join(str(text).split()).rstrip('.')

UNMADE = 'The last write did not reach the tag: nothing was written, and it is as it was. Lay it back and press Finish the write.'

def left_of(scan): return guard_tag.left_on(scan.contents, scan.note) if scan and scan.contents else None

def measured(tray): return tray.get('grams') is not None and not tray.get('entered')

def reading_of(tray): return tray.get('reading') if tray.get('reading') is not None else tray.get('grams')

def amount_in(res, tray):
    """(the grams a tray's spool holds, when that was so): what the guard counts for it now, or the printer's reading of
    this answer. (None, None) when it is not known."""
    import guard_ui
    now = guard_ui.counted_now(res, tray)
    if now is not None: return now, time.time()
    return (reading_of(tray), res.get('at') or time.time()) if measured(tray) else (None, None)

def entry_of(res, label):
    return fg.load_state().get('spools', {}).get(res['printer']['serial'], {}).get(label) or {}

def places(scan, res):
    """The trays the tag's spool may be in: the one it was read into or written from, else each of its material and colour
    (of its material alone, where none is of its colour); for a tag that may become any spool's, each tray whose amount
    is known."""
    trays = [t for t in res.get('spools') or [] if isinstance(t, dict)]
    own = [t for t in trays if scan.uid and entry_of(res, t['label']).get('tag') == scan.uid]
    if own: return own
    if scan.contents:
        same = [t for t in trays if not guard_tag.mismatch(scan.contents, t)]
        return [t for t in same if coloured(scan.contents, t)] or same
    return [t for t in trays if scan.free and amount_in(res, t)[0] is not None]

def apart(scan, tray):
    """How far the printer's own reading of a tray is above the tag's figure, in grams; None where it is not APART from it, or one is not known."""
    left = left_of(scan)
    if left is None or not measured(tray): return None
    d = reading_of(tray) - left
    return d if abs(d) >= APART else None

def counted_in(res, tray):
    """What the guard counts a tray's spool with for this plate, None where that is not known: what the answer counted, as what
    the running print still needs is off that, or what is counted by now where that is less."""
    now = amount_in(res, tray)[0]
    return None if now is None or tray.get('grams') is None else min(now, tray['grams'])

def need_of(res, label):
    """The answer's row this tray counts for, or None."""
    return next((r for r in res.get('rows') or [] if any(t['label'] == label for t in r['trays'])), None)

def filament_for(res, tray):
    """What the sliced plate says of the filament printed from this tray (density, temperature), or None."""
    same = [f for f in (res.get('plate') or {}).get('filaments') or [] if f['type'].upper() == tray['type'].upper()]
    return next((f for f in same if f.get('fid') and f['fid'] == tray.get('fid')), None) or next((f for f in same if f['colour'] == tray['colour']), None)


# ---------------------------------------------------------------- the Tag tab

def badge(res):
    """None while no tag was read, and for one with nothing to say; the prints that are not on it; '!' for what needs a look."""
    if SEEN['busy']: return '…', 'muted'
    scan = SEEN['scan']
    if not scan: return None
    if scan.cut or scan.contents and scan.note.get('doubt'): return '!', 'danger'
    where = places(scan, res)
    if scan.unmade or len(where) == 1 and apart(scan, where[0]) is not None: return '!', 'warn'
    used = scan.note.get('used', []) if scan.contents else []
    return (str(len(used)), 'warn') if used else None

def build_tab(parent, res, card):
    """The Tag tab: one line while there is no reader and nothing was read; the turning ring while the guard waits for a
    tag; then what the tag says, and under it a row for each tray its spool may be in: what the guard counts there, what
    the tag says, what this plate needs, and what can be done."""
    import tkinter as tk
    import guard_ui as ui
    px, small, row, scan = card.px, ui.FONT['small'], [0], SEEN['scan']
    def line(text, colour='muted', size=small, bold=False, **how):
        card._label(parent, text, colour, size, bold, wrap=ui.WRAP, row=row[0], column=0, **how); row[0] += 1
    def marked(tone, text, colour):                                     # a mark beside its words: the state is never colour alone
        box = tk.Frame(parent, bg=card.t['surface']); box.grid(row=row[0], column=0, sticky='w', pady=(0, px(ui.PAD['sm']))); row[0] += 1
        (card.spinner(box, row=0, column=0) if tone == 'spin' else card.mark(box, tone, ui.SIZE['mark_line'], row=0, column=0, sticky='n')).grid(padx=(0, px(ui.PAD['sm'])))
        card._label(box, text, colour, small, wrap=ui.WRAP - ui.SIZE['mark'] - ui.PAD['sm'], row=0, column=1)
    if SEEN['busy']: marked('spin', SEEN['busy'], 'muted')
    elif SEEN['said']: marked(SEEN['said'][1], SEEN['said'][0], 'danger' if SEEN['said'][1] == 'danger' else 'text')
    if not scan:
        if not SEEN['busy']: line('Lay the tag of a spool on the reader and press Read tag.' if guard_reader.readers() else
                                  'No tag reader is connected, and no tag was read. Open tag file… reads the copy of a tag that a phone app saved.')
        return
    contents = scan.contents
    if contents:
        head = tk.Frame(parent, bg=card.t['surface']); head.grid(row=row[0], column=0, sticky='w'); row[0] += 1
        card.swatch(head, colour_of(contents), row=0, column=0, padx=(0, px(ui.PAD['sm'])))
        card._label(head, spool_name(contents), 'text', ui.FONT['body'], True, row=0, column=1)
        for text, tone in amount_lines(scan): line(text, tone, pady=(px(ui.PAD['xs']), 0))
        if scan.unmade: line(UNMADE, 'warn', pady=(px(ui.PAD['xxs']), 0))
        if history_text(scan): line(history_text(scan), pady=(px(ui.PAD['xxs']), 0))
        for text in contents.warnings: line(plain_long(text)[:1].upper() + plain_long(text)[1:] + '.', pady=(px(ui.PAD['xxs']), 0))
        if scan.note.get('saved'): line(f"A changed copy was saved {at_text(scan.note['saved'])}: the guard has not yet read it on the tag.", 'warn', pady=(px(ui.PAD['xxs']), 0))
    else: line(state_text(scan), 'danger' if scan.cut or scan.newer else 'text')
    line(f"{scan.dump.kind}, " + (f'number {scan.uid}' if scan.uid else 'without its number: the prints to come cannot be kept for it') + (f', from {os.path.basename(scan.path)}' if scan.path else ''),
         pady=(px(ui.PAD['xxs']), 0))
    where = places(scan, res)
    if not where:
        if contents or scan.free: line(f'No loaded tray holds {guard_tag.tray_identity(contents)[0]}.' if contents else 'The amount of no loaded spool is known: enter one first.', pady=(px(ui.PAD['md']), 0))
        return
    table = tk.Frame(parent, bg=card.t['surface']); table.grid(row=row[0], column=0, sticky='w', pady=(px(ui.PAD['md']), 0))
    heads, right, gap = ('Tray', 'The guard counts', 'The tag says', 'This plate needs', '', '', ''), (1, 2, 3), px(ui.PAD['lg'])
    for col, text in enumerate(heads): card._label(table, text, 'muted', small, row=0, column=col, sticky='e' if col in right else 'w', padx=(0, gap))
    tk.Frame(table, bg=card.t['divider'], height=px(ui.SIZE['hairline'])).grid(row=1, column=0, columnspan=len(heads), sticky='ew', pady=(px(ui.PAD['xs']), 0))
    left, busy = left_of(scan), bool(SEEN['busy'])
    for i, tray in enumerate(where):
        at, top, r = 2 + 2 * i, px(ui.PAD['sm']), need_of(res, tray['label'])
        entry, (grams, _) = entry_of(res, tray['label']), amount_in(res, tray)
        need, reserve = (r.get('need'), r.get('reserve') or 0.0) if r else (None, None)
        for col, text in ((0, f"{tray['label']}  {tray.get('name') or tray['type']}"), (1, '?' if grams is None else f'{grams:.0f} g'),
                          (2, '-' if left is None else f'{left:.0f} g'), (3, '-' if need is None else f'{need:.0f} g')):
            card._label(table, text, 'text', ui.FONT['body'], row=at, column=col, sticky='e' if col in right else 'w', padx=(0, gap), pady=(top, 0))
        have = counted_in(res, tray)                                    # never the tag's own figure: the guard may not count that one, and green says that it is enough
        tone = 'muted' if have is None or need is None else 'ok' if have >= need + reserve else 'warn' if have >= need else 'danger'
        card.meter(table, have if have is not None else left, need, reserve, tone, row=at, column=4, padx=(0, gap), pady=(top, 0))
        if not busy:
            if left is not None and not measured(tray) and not scan.note.get('doubt'):
                card._button(table, f"Read into {tray['label']}", lambda label=tray['label']: card.act('tag_enter', res, label), row=at, column=5, padx=(0, px(ui.PAD['sm'])), pady=(top, 0))
            if grams is not None and (contents or scan.free):
                card._button(table, f"Write {tray['label']}'s amount", lambda label=tray['label']: card.act('tag_write', res, label), row=at, column=6, pady=(top, 0))
        card._label(table, note_text(scan, res, tray, entry, need), 'muted', small, wrap=ui.WRAP, row=at + 1, column=0, columnspan=len(heads), pady=(px(ui.PAD['xxs']), 0))

def note_text(scan, res, tray, entry, need):
    """Where the amount of a tray comes from, how it stands to the tag, and what the plate costs of this spool."""
    d, out = apart(scan, tray), []
    if measured(tray): out.append("The guard counts the printer's own reading" + (f": {abs(d):.0f} g {'more' if d > 0 else 'less'} than the tag says" if d is not None else ''))
    elif entry.get('stale'): out.append('The amount is out of date' + (f": {entry['why']}" if entry.get('why') else ''))
    elif entry: out.append(('Read from the spool\'s tag' if entry.get('source') == 'tag' else 'Entered by hand') + f" {at_text(entry['at'])}, less the prints since")
    else: out.append('The printer reports no amount, and none was entered')
    contents = scan.contents
    if contents:
        if not coloured(contents, tray): out.append('the tray holds another colour than the tag names')
        cost = contents.cost_of(need) if need is not None else None
        if cost is not None: out.append(f'this plate takes {cost:.2f} {plain(contents.guard.currency)}'.rstrip() + ' of the spool')
        # Just read in while a print runs: the follower takes that print off at its next look (guard_ledger.catch_up), and names it in the entry.
        if (res.get('printer') or {}).get('state') in fg.BUSY and entry.get('source') == 'tag' and not entry.get('job'): out.append('the running print is not taken off this yet: check again in a few seconds')
    return '. '.join(x[:1].upper() + x[1:] for x in out) + '.'


# ---------------------------------------------------------------- what the buttons do

def redraw(guard):
    """The card drawn again, on the tab it shows, when a full card is open: the tag is the same whatever answer it holds."""
    card = guard.card
    if card.is_open() and card.res is not None and not card.one_line and not card.res['error']: card.select(card.tab)

def said(guard, text, tone='ok'):
    SEEN['said'] = (text[:1].upper() + text[1:] + ('' if text.endswith('.') else '.'), tone); fg.log(f'tag: {text}'); redraw(guard)

def run(guard, busy, work):
    """work() -> (the tag as it is now or None, what to say, its tone where that is not 'ok') on a thread of its own, with `busy` beside the turning ring
    meanwhile. One at a time: a press while one is under way does nothing. After a write that was cut short the tag shows as that."""
    if SEEN['busy']: return
    SEEN.update(busy=busy, said=None); redraw(guard)
    def safely():
        try: return (*work(), 'ok')[:3]
        except (guard_tag.OpenTagError, OSError) as e: return e, str(e), 'danger'
    def then(out):
        scan, text, tone = out; SEEN['busy'] = None
        if isinstance(scan, Scan): SEEN['scan'] = scan
        elif isinstance(scan, guard_reader.CutShort) and SEEN['scan']: SEEN['scan'] = Scan(SEEN['scan'].dump, cut=True)
        said(guard, text, tone)
    guard.later(safely, then, lambda: then((None, 'that did not work: the log has why', 'danger')))

LAY = 'Lay the tag on the reader, and leave it there until this says that it is done…'

def write(guard, what, done, scan=None, ready=None):
    """Puts a change (what(scan, state): a Write) on the tag last read, or the one it was made for (scan), the way it came: asks
    where to save the file, or waits for the tag. What is wrong with it is said before either. done: in words, what was
    written ({g}: the grams then on the tag). ready(): called ahead of the write, with the tag on the reader."""
    scan, path = scan or SEEN['scan'], ''
    try: what(scan, fg.load_state())
    except (guard_tag.OpenTagError, OSError) as e: return said(guard, str(e), 'danger')
    if scan.path:
        path = ask_save(guard, scan.path)
        if not path: return
    def work():
        if ready:
            if not scan.path: guard_reader.read()
            ready()
        new, grams = put(scan, what, path=path)
        words = done.format(g=f'{grams or 0:.0f} g')
        return new, (f'{words}: saved as {os.path.basename(path)}. Write that file to the tag with the phone' + ('' if scan.uid else '. The file names no tag, so the guard cannot tell when it is done')
                     if scan.path else f'{words}: written to the tag and read back')
    run(guard, 'Saving the file…' if scan.path else LAY, work)

def read(guard, res, arg=None):
    run(guard, LAY, lambda: (look(guard_reader.read()), 'the tag was read'))

def open_file(guard, res, arg=None):
    path = ask_open(guard)
    if path: run(guard, 'Reading the file…', lambda: (of_path(path), f'{os.path.basename(path)} was read'))

def of_path(path):
    with open(path, 'rb') as f: data = f.read(1 << 20)
    return look(guard_reader.of_file(data, os.path.basename(path)), path, data)

def enter(guard, res, label):
    """Reads the tag's amount into a tray, as an entered amount, and checks the plate again with it."""
    scan, tray = SEEN['scan'], next(t for t in res['spools'] if t['label'] == label)
    try: grams = guard_tag.enter_reading(res['printer']['serial'], tray, spool_on(scan), uid=scan.uid, message=scan.message)
    except (guard_tag.OpenTagError, OSError) as e: return said(guard, str(e), 'danger')
    said(guard, f"{label} holds {grams:.0f} g, as read from its tag" + ('' if scan.uid else ': the prints to come cannot be kept for a tag without its number'))
    guard.recheck(res, guard.card.beside)

def write_tray(guard, res, label):
    """Of a tray the printer measures, the reading is asked for anew: the card's may be from before a print."""
    serial, now = res['printer']['serial'], {'tray': next(t for t in res['spools'] if t['label'] == label)}
    fil = filament_for(res, now['tray'])
    def ready():
        try: now['tray'] = loaded(guard.cfg, label, serial)[1]
        except (ValueError, fg.PrinterError) as e: raise guard_tag.OpenTagError(f'{e}. Nothing was written') from None
    write(guard, lambda scan, state: with_tray(scan, state, serial, now['tray'], fil), f"{label}'s {{g}}", ready=ready if measured(now['tray']) else None)

def write_prints(guard, res, arg=None): write(guard, with_prints, 'the prints since')

def note_drying(guard, res, arg=None): write(guard, with_drying, "today's drying")

def finish(guard, res, arg=None):
    """The write that was cut short once more. The tag is read anew first: which of its pages are new is not known. When it
    turns out that the tag took none, that is said, and the write is made at the next press."""
    known = SEEN['scan'].unmade
    def work():
        begun = SEEN['scan'].note.get('pending') or {}; scan = look(guard_reader.read())
        if scan.contents and not scan.cut and not (known and scan.unmade):
            if scan.unmade: return scan, 'nothing was written: the tag is as it was. Press Finish the write to write it', 'warn'
            if scan.uid == SEEN['scan'].uid and scan.message == begun.get('id'): return scan, 'the write is on the tag: there is nothing left to finish'
            return scan, 'the write was not finished: the tag holds something else by now', 'warn'
        return put(scan, finishing)[0], 'the write is finished: written to the tag and read back'
    run(guard, LAY, work)

def correct(guard, res, arg=None):
    """The window to correct what the tag says: its fields open with the figures as they are. Save writes the ones that were changed."""
    import tkinter as tk
    import guard_ui as ui
    card, scan = guard.card, SEEN['scan']
    if card.asking is not None and card.asking.winfo_exists() and card.asked == 'tag': card.asking.lift(); card.asking.focus_force(); return
    card._unask(); card.asked = 'tag'
    t, px = card.t, card.px
    d = card.asking = tk.Toplevel(card.root, bg=t['surface'])                # one window that asks at a time, and it goes with its card (guard_ui.Card)
    d.configure(padx=px(ui.PAD['xl']), pady=px(ui.PAD['lg'])); d.title('Bambu Filament Guard'); d.attributes('-topmost', True); d.resizable(False, False)
    card._label(d, f'What the tag says of {spool_name(scan.contents)}', size=ui.FONT['heading'], bold=True, wrap=ui.WRAP_DIALOG, row=0, column=0, columnspan=2)
    card._label(d, 'What is left is the filament alone, without the spool. Days are written like 2026-12-24. A field left empty is taken off the tag.', 'muted', ui.FONT['small'],
                wrap=ui.WRAP_DIALOG, row=1, column=0, columnspan=2, pady=(px(ui.PAD['xs']), px(ui.PAD['lg'])))
    typed, fields, opened, note = {}, [], figures(scan), scan.note
    for i, (key, words, _) in enumerate(FIGURES, start=2):
        typed[key] = tk.StringVar(value=opened[key])
        card._label(d, words, row=i, column=0, padx=(0, px(ui.PAD['lg'])), pady=(0, px(ui.PAD['sm'])))
        e = tk.Entry(d, textvariable=typed[key], width=ui.FIELD_CHARS, bg=t['raised'], fg=t['text'], insertbackground=t['text'], relief='flat', font=card._font(ui.FONT['body']),
                     highlightthickness=px(ui.SIZE['hairline']), highlightbackground=t['border'], highlightcolor=t['accent'], selectbackground=t['accent'], selectforeground=t['on_accent'])
        e.grid(row=i, column=1, sticky='w', ipady=px(ui.PAD['xs']), ipadx=px(ui.PAD['sm']), pady=(0, px(ui.PAD['sm']))); fields.append(e)
    wrong = card._label(d, '', 'danger', ui.FONT['small'], wrap=ui.WRAP_DIALOG, row=len(FIGURES) + 2, column=0, columnspan=2)
    def accept(*_):
        texts = {key: v.get() for key, v in typed.items()}
        what = lambda scan, state: corrected(scan, state, texts, opened, note)
        try: what(scan, fg.load_state())
        except (guard_tag.OpenTagError, OSError) as e: wrong.configure(text=str(e)[:1].upper() + str(e)[1:] + '.'); return
        d.destroy(); write(guard, what, 'the correction', scan=scan)
    card._button(d, 'Save', accept, focus=True, kind='primary', row=len(FIGURES) + 3, column=0, sticky='w', pady=(px(ui.PAD['md']), 0))
    for e in fields: e.bind('<Return>', accept)
    d.bind('<Escape>', lambda e: d.destroy())
    d.update_idletasks()
    (x, y), area = card.spot or ui.SPOT, ui.work_area(card.owner or int(card.win.wm_frame(), 16))
    d.geometry(f'+{max(area.left, min(x, area.right - d.winfo_reqwidth()))}+{max(area.top, min(y, area.bottom - d.winfo_reqheight()))}')
    card._native(d, fade=False)
    d.focus_force(); fields[0].focus_set(); fields[0].select_range(0, 'end')

KINDS = [('Tag memory', ' '.join('*' + form for form in guard_reader.FORMS))]

def ask_open(guard):
    from tkinter import filedialog
    return filedialog.askopenfilename(parent=guard.card.win, title='A tag saved by a phone app', filetypes=KINDS)

def ask_save(guard, path):
    from tkinter import filedialog
    name, form = os.path.splitext(os.path.basename(path))
    return filedialog.asksaveasfilename(parent=guard.card.win, title='The file for the phone to write', initialdir=os.path.dirname(path), initialfile=f'{name} new{form}', defaultextension=form,
                                        filetypes=[('Tag memory', '*' + form)])


# ---------------------------------------------------------------- the command

def loaded(cfg, label, printer=None):
    """(the printer, the tray) that `label` names, as the printer reports it now, with the amount entered for it. Where a
    print draws on the tray: 'after', the reading less what that still needs (guard_ledger.owed), or 'uncounted', when that
    cannot be told. ValueError says why not."""
    conf = fg.bs_conf(); known = fg.known_printers(conf)
    if printer:
        import guard_learn
        known = [p for p in known if guard_learn.named(printer, p['serial'], {q['serial']: q['name'] for q in known})]
    if not known: raise ValueError(f'no printer is {printer}' if printer else 'Bambu Studio holds no LAN access code for a printer: open the printer once on its Device tab')
    found, why = [], []
    for p in known:
        try:
            ip = fg.printer_ip(p['serial'], cfg)
            if not ip: raise fg.PrinterError(fg.NOT_ANNOUNCED)
            status = fg.read_status(ip, p['serial'], conf['access_code'][p['serial']])
            if not fg.can_judge(status): raise fg.PrinterError('did not report its spools')
            trays = guard_ledger.apply(fg.trays_of(status)[0], p['serial'], fg.has_spools(status))
            status, state = dict(status), fg.load_state(); guard_ledger.note_job(p['serial'], status, state)
            need, counted = guard_ledger.owed(status, state.get('slices', []))
            for t in trays:
                if counted is False and t['label'] in guard_ledger.drawn_on(status): t['uncounted'] = True
                elif need.get(t['label']): t['after'] = max(0.0, (t['grams'] or 0.0) - need[t['label']])
            found += [(p, t) for t in trays if t['label'].upper() == label.upper()]
        except fg.PrinterError as e: why.append(f"{p['name']}: {e}")
    if not found: raise ValueError('; '.join(why + [f'no spool is loaded in {label.upper()}']))
    if len(found) > 1: raise ValueError(f"{len(found)} printers have a spool in {label.upper()}: name one with --printer ({', '.join(p['name'] for p, _ in found)})")
    return found[0]

def facts(scan):
    """The tag for --json."""
    c, note = scan.contents, scan.note
    return {'number': scan.uid, 'type': scan.dump.kind, 'state': 'spool' if c else 'cut short' if scan.cut else 'blank' if scan.blank else 'other', 'why': scan.why or None,
            'fields': {k: v for k, v in c.fields.items() if v} if c else None, 'spool': {k: getattr(c.guard, k) for k in guard_tag.GUARD_SOUND if getattr(c.guard, k) is not None} if c else None,
            'left_g': left_of(scan), 'prints_since': [p['g'] for p in note.get('used', [])], 'doubt': note.get('doubt'), 'warnings': c.warnings if c else []}

def tag_text(scan):
    lines = [f"{scan.dump.kind}" + (f', number {scan.uid}' if scan.uid else '')]
    if not scan.contents: return '\n'.join(lines + ['  ' + state_text(scan)])
    lines += ['  ' + spool_name(scan.contents)] + ['  ' + text for text, _ in amount_lines(scan)]
    if scan.unmade: lines.append('  ' + UNMADE)
    if history_text(scan): lines.append('  ' + history_text(scan))
    return '\n'.join(lines + [f'  {plain_long(w)}' for w in scan.contents.warnings])

def command(a, cfg):
    """`tag read`, `tag write` and `tag file`. Prints the tag as it is at the end, as text or (--json) as JSON. Returns the exit
    code: 0 when all that was asked is done, else 3 with one line of why (with --json, {"error": ...}). What is missing on
    the command line is said before a tag or a printer is asked for."""
    def not_done(why): print(json.dumps({'error': why}) if a.json else why); return 3
    change = [] if a.way == 'read' else [name for name, on in (('--from', a.tray), ('--grams', a.grams is not None), ('--prints', a.prints), ('--dried', a.dried is not None), ('--again', a.again)) if on]
    into, save, source = getattr(a, 'into', None), getattr(a, 'save', None), getattr(a, 'tray', None)
    if a.way == 'write' and not change or len(change) > 1 and change != ['--from', '--grams']: return not_done('name one thing to write: --from TRAY, --grams N, --prints, --dried or --again')
    if '--grams' in change and not 0 <= a.grams <= 10000: return not_done('--grams: a number of grams from 0 to 10000')
    if save and into: return not_done("--into with --save: a copy is on no tag yet. Enter its amount from the new file, with a command of its own")
    if getattr(a, 'replace', False) and '--from' not in change: return not_done('--replace goes with --from TRAY')
    if a.way == 'file' and bool(change) != bool(save): return not_done('a change to a tag file needs --save FILE, where the changed copy goes' if change else '--save needs a change to save')
    if save and os.path.exists(save): return not_done(f'{save} is there already: name another file')
    done = []
    try:
        printer, tray = loaded(cfg, source or into, a.printer) if source or into else (None, None)
        if a.way != 'file': print(f'Lay the tag on the reader, and leave it there (waiting {a.wait:.0f} s)', file=sys.stderr)
        scan = of_path(a.file) if a.way == 'file' else look(guard_reader.read(a.wait))
        if change:
            if source:
                if scan.other and not a.replace: return not_done('the tag holds a message that is no spool\'s (a link, a contact): add --replace to write over it')
                if measured(tray) or a.grams is not None: printer, tray = loaded(cfg, source, printer['serial'])   # as it is with the tag there: a print may have begun during the wait
                what = lambda scan, state: with_tray(scan, state, printer['serial'], tray, typed=a.grams)
            elif a.grams is not None: what = lambda scan, state: with_amount(scan, state, None, a.grams, typed=True)
            else: what = with_prints if a.prints else finishing if a.again else lambda scan, state: with_drying(scan, state, a.dried)
            scan, _ = put(scan, what, a.wait if a.way != 'file' else 0, save or '')
            done.append(f'saved as {save}: write it to the tag with the phone' if save else 'written to the tag and read back')
            if source and a.grams is not None and not measured(tray): done.append(f"{tray['label']} holds {a.grams:.0f} g, as weighed")
        if into:
            if source and into.upper() != tray['label'].upper(): printer, tray = loaded(cfg, into, a.printer)
            grams = guard_tag.enter_reading(printer['serial'], tray, spool_on(scan), uid=scan.uid, message=scan.message)
            done.append(f"{tray['label']} holds {grams:.0f} g, as read from its tag")
    except (guard_tag.OpenTagError, fg.PrinterError, ValueError, OSError) as e: return not_done('; '.join(done + [str(e)]))
    print(json.dumps(dict(facts(scan), done=done), indent=1) if a.json else '\n'.join([tag_text(scan)] + done))
    return 0


def has(test):
    """A button's test: a tag was read, nothing is under way, and test(scan) holds."""
    return lambda res: not res['error'] and not SEEN['busy'] and SEEN['scan'] is not None and bool(test(SEEN['scan']))

if sys.platform == 'win32':                     # the card is Windows' own: guard_ui calls the Windows API as it is imported
    import guard_ui
    guard_ui.register_tab('tag', 'Tag', build_tab, badge, order=60)
    guard_ui.register_button('tag_read', 'Read tag', 'tag_read', lambda res: not res['error'] and not SEEN['busy'] and bool(guard_reader.readers()), tab='tag')
    guard_ui.register_button('tag_open', 'Open tag file…', 'tag_open', lambda res: not res['error'] and not SEEN['busy'], tab='tag')
    guard_ui.register_button('tag_prints', 'Write prints to tag', 'tag_prints', has(lambda scan: scan.contents and scan.note.get('used')), tab='tag')
    guard_ui.register_button('tag_finish', 'Finish the write', 'tag_finish', has(lambda scan: not scan.path and (scan.cut and scan.note.get('pending') or scan.unmade)), tab='tag')
    guard_ui.register_button('tag_dried', 'Note a drying', 'tag_dried', has(lambda scan: scan.contents), tab='tag')
    guard_ui.register_button('tag_correct', 'Correct…', 'tag_correct', has(lambda scan: scan.contents), tab='tag')
for name, fn in {'tag_read': read, 'tag_open': open_file, 'tag_enter': enter, 'tag_write': write_tray, 'tag_prints': write_prints, 'tag_finish': finish, 'tag_dried': note_drying,
                 'tag_correct': correct}.items(): fg.register_action(name, fn)
