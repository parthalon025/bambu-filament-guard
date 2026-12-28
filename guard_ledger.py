"""Amounts entered by hand, for spools the printer cannot measure (no RFID tag, an external holder), and the prints
that draw on them.

An entry belongs to one tray of one printer and to the material and colour that tray held when it was entered. It
ends (ended) when the printer reports another filament there, starts to measure the tray itself, or reports the tray
empty after it was seen holding that filament: at a check (apply), and at the follower's look once two in a row agree.

Counting down errs to the low side, because a figure that is too low warns early and one that is too high loses a
print:
  - a print is counted in full when it starts to run, also when it is later cancelled;
  - what a print needs beyond the amount of its tray comes off the spools AMS auto refill goes on with (take_off): the
    others of the tray's backup group, in the order the printer lists them, where it reports its groups; else the
    other loaded spools of the same filament, the fullest first; none while auto refill is off. An entered spool's
    part comes off its entry. When the tray's own amount is not known, how much that is cannot be told, and the
    entries of that filament are out of date;
  - an amount entered while a print runs (or after it was counted) has what that print still needs of it taken off at
    the next look at the printer (catch_up): the amount weighed is what the spool held then, and the print goes on.
    What it needs is taken from the layer the printer was last seen at before the entry was made ('typed', note_job),
    not from the layer of that look, which may be minutes later: what was printed in between was on the spool when it
    was weighed. A print that was over by that look has all it needed from there on taken off; when another job has
    taken its place, what it drew cannot be told, and the entry is out of date (ended_meanwhile).
    Of a print whose slice has no per-layer profile all it needs comes off; a print the guard cannot count at all makes
    such an entry out of date, like any other entry of the trays it may draw on;
  - a print the guard cannot count (not sliced on this computer, or its tray cannot be told) makes the entries of
    the trays it used "out of date": unknown again, until the amount is entered again; and with them the entered spools
    of the same filament, which it may have gone on from.
    So does a filament of a print that its slice has no weight for (fg.parse_plate), for the entry of its own tray.
  - when the printer was not followed for ten minutes or more (this computer asleep, the link down) and shows
    another job than the last one counted, every entry of that printer is out of date: more than one print may
    have come and gone.
  - an entry made ten minutes or more before a follower's first look at the printer, with nothing following the
    printer in between (no guard was running), is out of date at that look: it takes what has run for the baseline.
A printer in LAN-only mode gives every job the id 0, so a job sent again has the key of the run before it. Kept with
the key of the job last counted is therefore whether that job was last seen over ('ended', in the state file): found
on the printer again after that, it is another run, counted like a new job, or after ten minutes unfollowed making the
entries out of date. And a key whose id is 0, or that has none, does not tell one run from the next at all: after ten
minutes or more unfollowed, every entry is out of date whatever such a printer shows (the same job, finished, may be
a second run of it). Not seen is what is left of that: a print that starts and ends, or takes the place of one last
seen running, within less than ten minutes unfollowed, when the printer names it exactly like the print before it.

A spool with an OpenTag3D tag of its own (guard_tag) is known by the tag's number: its entry names it ('tag'), and what
each print takes off the entry is also kept for the tag (state 'tags'), until it is written there. See spool_tag.

For the check of the next print, owed() tells what the job the printer runs still needs from each tray: the per-layer
profile of the slice it was made from, from the printer's layer to the end. filament_guard takes that off the trays the
printer measures, and not off an entered amount, which had the whole job taken off when the job started.

JobWatch, the standing read-only link to a printer, also serves learning (guard_learn.py): with the setting "learn" on,
a printer is followed while a check has looked at it within LOOKED, or while it prints, and each look goes to the
guard_learn.Recorder too. Entered amounts are counted exactly as without it."""
import re, threading, time, uuid
import filament_guard as fg

STARTED = ('RUNNING', 'PAUSE', 'FINISH', 'FAILED')        # states in which a job has drawn filament and its tray mapping is its own
RUN = ('RUNNING', 'PAUSE')                                 # states in which a job runs
NO_JOB = ['-', '-']
NOTED = '_noted'                                           # where note_job puts, in a status, what is known of when its job started
GAP = 600                                                  # seconds without a report from the printer after which jobs may have been missed
SILENT = 60                                                # seconds without a report after which the status held is no longer the printer's:
                                                           # the link is ended and made anew (up to 1.4.0 a link gone silent was read on as
                                                           # if live, and the prints of those hours were never taken off)
AWAY = 1800                                                # seconds an entry made with its tray empty waits for its spool: the spool on the
                                                           # scale is put back at once; one first seen later may be another of its kind
LOOKED = 1800                                              # seconds a printer a check looked at is followed for learning: a print sent
                                                           # after the check is seen from its start
PRINTING = 2 * 3600                                        # seconds a printer last seen printing is still followed for learning, or for a tag: while it
                                                           # answers, every look renews it; past this, a printer gone offline mid-print
                                                           # (or whose access code changed) is no longer tried every minute for ever
UNDER_WAY = 600                                            # seconds the printer may go on reading as free after a send: the owner's H2D shows the job
                                                           # some two minutes after Send is pressed, and the dialog may have stood open before
SLACK = 2                                                  # layers a report may be behind the one before it and still be of the same run (ended_meanwhile)
SENDS_KEPT = 10                                            # "Send print job"s kept in the state file ('sent'), each with the plates that could go
SAME_GRAMS = 0.05                                          # grams: a plate offered at a send and a slice kept need the same when each filament's
                                                           # grams agree this far (both are the G-code header's, given to the hundredth)
KNOWN = 10                                                 # messages of a tag whose prints are told apart (spool_tag): the last ones written or saved
GONE = 50                                                  # names kept of the messages before those, which tell an old copy from a message written elsewhere
UNKNOWN = 1e6                                              # grams: 'over' of an entry where what the print needs beyond it is not known. fg.credit takes no more than that still needs


def identity(tray):
    return [tray['type'].upper(), tray['colour']]

def serials(state=None):
    """The printers that have an entered amount."""
    return [s for s, book in (fg.load_state() if state is None else state).get('spools', {}).items() if book]

def followed(cfg, state=None):
    """The printers to follow: those with an entered amount; with learning on, also one a check looked at within LOOKED
    (in this process or another: it goes through the state file), or that was printing at its last look (a guard
    started during a print follows it on). So is, learning or not, a printer whose print is off a tag (counted_for_a_tag),
    until that print is over: with its spool taken out in a pause nobody saw the end of it, and the same job started again
    passed for the one that was off."""
    state = fg.load_state() if state is None else state
    out = {s for s, book in state.get('spools', {}).items() if book}
    out |= {s for s, at in state.get('printing', {}).items() if time.time() - (at or 0) < PRINTING and (cfg.get('learn') or counted_for_a_tag(state, s))}
    if cfg.get('learn'): out |= {s for s, at in state.get('looked', {}).items() if time.time() - at < LOOKED}
    return sorted(out)

def lapse(e, why, most=None):
    """Makes an entry out of date and keeps why, for the note of the filament that rests on it (fg.assess): up to 1.5.0
    every such note blamed "a print the guard could not count". The first reason stands. Returns True when it made
    the entry out of date.
    most: the grams its spool holds at most, where the reason is a draw of unknown size on that same spool. Kept for the
    spool of a tag: a plate that needs more is short all the same. For an amount typed during a print the callers keep it
    themselves (ended_meanwhile, catch_up), and it then stands. None where another spool may be in the tray by now: it goes."""
    if most is None: e.pop('most', None)
    elif e.get('tag') and not e.get('stale'): e['most'] = most
    if e.get('stale'): return False
    e['stale'], e['why'] = True, why; return True

def ended(e, t, empty):
    """Why an entry has ended, or '' while it stands. t: its tray among the loaded ones, else None; empty: the status
    says that tray is without a spool. An empty tray ends an entry only once the tray was seen holding the entry's
    filament since the entry was made ('loaded'): the weight is typed while the spool is still on the scale, and up to
    1.4.0 the check that follows took the entry away again."""
    if t is None: return 'the tray is empty' if empty and e.get('loaded') else ''
    if t['grams'] is not None: return 'the printer measures the tray now'
    return '' if identity(t) == [e['type'], e['colour']] else f"the tray holds {t['type'].upper()} {t['colour']} now"

def settle(book, trays, empty, only=None, since=None):
    """One status against a printer's entries (book): an entry whose tray holds its filament is marked 'loaded', and one
    that has ended (ended) is dropped, with a line in the log. An entry whose tray is first seen holding its filament
    more than AWAY after it was made is out of date: typed with the spool on the scale, it would else wait without limit
    for any spool of its material and colour. empty: the trays without a spool; only: {label: why}, the endings that
    may be carried out (all, when not given); since: when the status was reported (now, when not given): an entry made
    after that is left as it is."""
    by, now = {t['label']: t for t in trays}, time.time() if since is None else since
    for label, e in list(book.items()):
        if e['at'] > now: continue
        why = ended(e, by.get(label), label in empty)
        if why and (only is None or only.get(label) == why): del book[label]; fg.log(f'{label}: amount ended: {why}')
        elif not why and label in by and not e.get('loaded'):
            e['loaded'] = True
            if now - e['at'] > AWAY and lapse(e, f'its spool was not seen back in its tray within {AWAY // 60} minutes'):
                fg.log(f'{label}: amount out of date: its spool was first seen in the tray more than {AWAY // 60} minutes after it was entered')

def apply(trays, serial, complete=True, seen=None):
    """Gives the trays the printer cannot measure the amount entered for them (grams, and 'entered': when), or marks
    them 'stale' when that amount is out of date. Drops the entries that have ended (ended): another filament in the
    tray, a tray the printer now measures, or a tray that is empty. Empty is a tray that is not among the loaded ones
    when the status is complete, i.e. has its spools, and shows a spool in an AMS: a report still in pieces, with an
    "ams" part and no tray in it yet, would end every entry. seen: the entries as before_check gives them, for the amounts."""
    def change(state):
        book = state.get('spools', {}).get(serial, {})
        settle(book, trays, set(book) if complete and any(not t['label'].startswith('Ext') for t in trays) else ())
        for t in trays:
            e = book.get(t['label'])
            if e and not e.get('stale'): e = (seen or book).get(t['label'], e)
            if e and e.get('stale'):
                t['stale'], t['why'] = e['at'], e.get('why')
                if e.get('most') is not None: t['most'] = e['most']
            elif e:
                t['grams'], t['weight'], t['entered'], t['accounted'], t['missed'] = e['grams'], e['first'], e['at'], e.get('job'), e.get('missed')
                t['over'], t['gave'], t['source'], t['written'] = e.get('over'), e.get('gave'), e.get('source'), e.get('written')
                if e.get('excess'): t['excess'] = e['excess']
    fg.update_state(change)
    return trays

def told_of(job):
    """What is known of when a job (note_job) started, as candidates reads it."""
    return {k: job[k] for k in ('at', 'clear', 'before', 'unseen', 'held', 'spools') if job.get(k)}

def typed_now(state, serial):
    """What an entry made now keeps of the job on the printer ('typed', see enter); None when nothing is known of it."""
    on = state.get('on', {}).get(serial)
    if on and on.get('ran'):
        same = numbered(on['key']) or time.time() - (on.get('seen') or 0) < GAP
        return {'key': on['key'], 'layer': on.get('layer') if same else 0, NOTED: told_of(on)}
    return {'key': NO_JOB, 'layer': 0} if on or state.get('clear', {}).get(serial) else None

def opened_book(state, serial):
    """The printer's entries, for one to be entered or taken out. Without any, the printer's next sighting is the baseline."""
    book = state.setdefault('spools', {}).setdefault(serial, {})
    if not book:
        for kept in ('jobs', 'ended', 'runs'): state.get(kept, {}).pop(serial, None)
    return book

def note_entry(state, serial, tray, grams, source=None, tag=None, written=None, message=None):
    """enter, within a step on the state file that is under way."""
    label = tray['label']
    before = old = state.get('spools', {}).get(serial, {}).get(label)
    if old and (tag is not None or identity(tray) != [old['type'], old['colour']]): old = None
    spool, off = tag or (old or {}).get('tag'), False
    if spool:
        held = message_of(spool_tag(state, spool), message)
        now_on = heard_of(state, serial)
        off = source == 'tag' and bool(now_on) and next((p for p in [*held.get('used', []), dict(held, run=held['off'][2], job=held['off'][1], serial=held['off'][0]) if held.get('off') else {}] if p and on_printer(state, serial, run_of(p))), False)
        if tag: held.pop('of', None)                                         # whatever tray it was written from: its spool is in this one
    book = opened_book(state, serial)
    e = book[label] = {'type': tray['type'].upper(), 'colour': tray['colour'], 'grams': float(grams), 'first': float(grams), 'at': time.time()}
    typed = typed_now(state, serial)
    if typed: e['typed'] = typed
    if source: e['source'] = source
    if source == 'tag': e['written'] = written if written and written <= e['at'] else 0      # a date to come is none
    if off:
        # What the print needs beyond this spool, and what this one gave for another, go on with it: without them the check took
        # the print for one that needs nothing more, and a spool it goes on to was "enough". The entry it replaces has them as they are now.
        e['job'] = e['drew'] = now_on['key']
        if before and before.get('tag') == spool and before.get('job') == e['job'] and not before.get('stale'): off = dict({'over': 0.0}, **before)
        if off.get('over', UNKNOWN): e['over'] = off.get('over', UNKNOWN)
        if off.get('excess', off.get('over', UNKNOWN)): e['excess'] = off.get('excess', off.get('over', UNKNOWN))
        for k in ('gave', 'lent'):
            if off.get(k): e[k] = dict(off[k])
    elif spool and now_on: e['during'] = [now_on['key'], now_on.get('held')]
    if old and old.get('id'): e['id'] = old['id']
    if not spool: return
    e['tag'] = spool
    if source == 'tag': held['dated'] = e['written']
    for s, other in state['spools'].items():
        for l in [l for l, x in other.items() if x.get('tag') == spool and x is not e]:
            del other[l]; fg.log(f"{l}: amount ended: its spool's tag is in {label} now")

def enter(serial, tray, grams, source=None, tag=None, written=None, message=None):
    """Records grams for tray ({'label', 'type', 'colour'}); None removes the entry. Gives the grams. grams may be a function
    of the state file as it is in the step that writes the entry (guard_tag.enter_reading): a figure worked out ahead of that
    step had a print missing that was counted in between, and note_entry then took that print for one that is off it.
    The amount is what is on the spool now. The job the printer shows then has not been taken off it ('job' is not set): if that job has started, what it
    still needs of the tray comes off at the next look (catch_up); if not, the whole job comes off when it starts.
    'typed' keeps what is known of the printer at that moment (note_job): 'key', the job that ran, NO_JOB when none was seen
    running; 'layer', the one it was last seen at, never a later one than it was at, None when the printer did not say; and
    what is known of when it started (NOTED). A printer that names every job alike and was not seen for GAP may have begun
    anew: layer 0. Not kept for a printer that was never looked at.
    source: where the amount came from, when it was not typed by hand: 'tag' for a reading off a spool's own OpenTag3D
    tag (guard_tag). It is kept on the entry so the card can say which, and is left off a typed amount, whose entries
    keep the shape they had before tags existed.
    tag: that tag's number, when it is known. One spool is in one tray: an entry of the same tag in another tray, of any
    printer, ends. The job on the printer has not to be taken off again when it is off the tag's amount already: it is on the
    tag's own list of prints, or was in the figure as it was written, and it is known to be that run (on_printer). An amount
    typed over an entry of a tag, for the same filament, stays that tag's: the prints that follow are still its spool's.
    written: when the tag's amount was so (since_written); kept as 0 where the tag does not say. message: which of the tag's
    messages it is (spool_tag). Kept as 'during' is the job that runs meanwhile, for the first look (overtaken)."""
    def change(state):
        g = grams(state) if callable(grams) else grams
        if g is not None: note_entry(state, serial, tray, g, source, tag, written, message)
        else: opened_book(state, serial).pop(tray['label'], None)
        return g
    grams = fg.update_state(change)
    if grams is None: fg.forget_copy(fg.os.path.join(fg.STATE_DIR, 'state.json'))
    how = {'tag': ' read from its tag'}.get(source, '')
    fg.log(f"{tray['label']}: amount " + ('removed' if grams is None else f'entered{how}, {float(grams):.0f} g'))
    return grams

# ---------------------------------------------------------------- the spools that have a tag of their own (guard_tag)

def spool_tag(state, uid):
    """What the state file keeps for a tag (state 'tags'), made where there is nothing yet: {'known': {message: ...}, 'on':
    the message last seen on it, 'pending': a write begun on a reader and not yet seen on the tag (begin_write), 'gone':
    the last GONE messages that were let go of when more than KNOWN had been written after them, each by the start of its
    name, 'older': that there were more of those}.
    More than one message is known of a tag: the one on it, the one before, and each copy saved for a phone to write, of
    which any may be on it when it is read next. A message is told by a name (guard_tagcard.known_by), '' for a tag nothing
    was seen on. Of each, as each lacks other prints:
      'used'     [{'g', 'job', 'serial', 'run', 'at'}], the prints taken off the spool that are not in the message
      'doubt'    why the spool may hold less than that by an unknown amount, and since when ('doubted')
      'off'      the run (run_of) that its amount already has off it, where the tag was written while that ran; beside it, and
                 in each print of 'used', 'over', 'excess', 'gave' and 'lent' as that run's entry had them (take_off)
      'of'       whose amount it says: the 'id' of an entry, '' for a tray the printer measures; not there: the entry's
                 that has this tag (kept_for)
      'dated'    when its amount was so, as far as it says: what a running print takes of it goes by that (on_tags)
      'at'       when it was begun or saved; 'saved': the same, for a copy the tag has not been seen with yet
    With one list for the tag, the first of two copies had its print taken off again when the phone wrote that one."""
    tag = state.setdefault('tags', {}).setdefault(uid, {})
    tag.setdefault('known', {}).setdefault(tag.setdefault('on', ''), {}); return tag

def let_go(tag, message):
    """Was this message of the tag let go of? Once more than GONE were, any that is not known may be one of them."""
    return bool(message) and message not in tag.get('known', {}) and (message[:8] in tag.get('gone', []) or bool(tag.get('older')))

def message_of(tag, message=None):
    """What is kept of this message of a tag; of the one last seen on it, for one that was never known. Of one that was let
    go of it is not known which prints are missing from it: with the list of another, a print was silently given back."""
    known = tag.get('known', {})
    if let_go(tag, message): return {'doubt': f'it {"is" if message[:8] in tag.get("gone", []) else "may be"} a copy from before the last {KNOWN} changes, and which prints are not in it is no longer known', 'doubted': time.time()}
    return known[message] if message in known else known.get(tag.get('on'), {})

def entries(state): return [e for book in state.get('spools', {}).values() for e in book.values()]

def kept_for(state, e):
    """The messages, of any tag, that what is drawn off this entry's spool is kept for: the ones that say its amount ('of'),
    and of the tag on its spool the ones that say no other's. Whether a tag took a write from another tray is not
    known before it is seen on it: until then the prints of each tray are kept for the message that says its amount."""
    ids = {x['id'] for x in entries(state) if x.get('id')} | {''}
    return [m for uid, tag in state.get('tags', {}).items() for m in [*tag.get('known', {}).values()] + ([tag['pending']] if tag.get('pending') else [])
            if (m['of'] == e.get('id') if m.get('of') in ids else e.get('tag') == uid)]

def put_in_doubt(state, e, why):
    """The entry's spool was drawn on, or may have been, by an amount nobody knows: no tag's figure for it holds either."""
    for m in kept_for(state, e): m['doubt'], m['doubted'] = why, time.time()

def own_id(e): return e.setdefault('id', uuid.uuid4().hex[:8])

def carried(state, uid, m):
    """The tag was seen with this message on it: it is the tag of the spool whose amount that says ('of'). The entry that
    had the tag keeps the messages that say its own amount: a phone may yet write a copy of one. Returns True when the tag changed hands."""
    mine, had = next((e for e in entries(state) if m.get('of') and e.get('id') == m['of']), None), [e for e in entries(state) if e.get('tag') == uid]
    if (mine is None and m.get('of') != '') or had == ([mine] if mine else []): return False
    ids = {e['id'] for e in entries(state) if e.get('id')} | {''}
    for e in had:
        for x in state['tags'][uid]['known'].values():
            if x is not m and x.get('of') not in ids: x['of'] = own_id(e)
        del e['tag']
    if mine: mine['tag'] = uid
    return True

def tag_note(uid, message=None, state=None):
    """What is known of a tag's spool beside what the tag says, its message being `message` or the one last seen: 'used',
    'doubt' and 'doubted' (see spool_tag); 'pending', a write begun on a reader; 'saved', when a copy was saved that the
    tag has not been seen with. {} for a tag that no entry has named, or none."""
    tag = (fg.load_state() if state is None else state).get('tags', {}).get(uid, {}) if uid else {}
    held = message_of(tag, message)
    out = dict({k: held[k] for k in ('used', 'doubt', 'doubted') if held.get(k)}, pending=tag.get('pending'), saved=max((m['saved'] for m in tag.get('known', {}).values() if m.get('saved')), default=None))
    return {k: v for k, v in out.items() if v}

def run_of(p):
    """The run of a job a kept print was: [the printer, the job's key, when it was counted there]."""
    return [p.get('serial'), p['job'], p.get('run')]

def runs_off(m):
    """The runs that are off a message's amount already, or kept to be taken off it."""
    return [run_of(p) for p in m.get('used', [])] + [r for r in [m.get('off')] if r]

def heard_of(state, serial):
    """The job on the printer (note_job), or None: also when the printer was not heard of for GAP, as it may show another by now."""
    now = state.get('on', {}).get(serial)
    return now if now and time.time() - (now.get('seen') or 0) < GAP else None

def on_printer(state, serial, run):
    """Is this run (run_of), which was counted, the job last seen on the printer? Only when that has been seen there without
    a break since before the run was counted ('held', note_job). Neither its key tells it, as a printer in LAN-only mode names every
    job alike, and one started again has the number it had; nor that no end of it was seen, where nobody looked. Where it
    is not certain it is another run, and comes off the tag's amount once more: too low, never too high."""
    now = state.get('on', {}).get(serial) or {}
    return bool(run and run[0] == serial and run[1] == now.get('key') and now.get('held') and (run[2] or 0) >= now['held'])

def messages(state): return [m for tag in state.get('tags', {}).values() for m in [*tag.get('known', {}).values(), tag.get('pending')] if m]

def counted_for_a_tag(state, serial): return any(on_printer(state, serial, run) for m in messages(state) for run in runs_off(m))

def as_of(state, serial, e):
    """When an entry's grams were so, for a tag they are written to: when they were entered, or the tag they are from said
    so; and when the job last counted was, once it is off them. Never the time of writing: a print that ran by then and is
    not off them yet would have only its rest taken off them (since_written). 0 where that tag did not say."""
    counted = state.get('runs', {}).get(serial) if e.get('job') and e['job'] == state.get('jobs', {}).get(serial) else None
    return max(e.get('written', e['at']), counted or 0)

def drawing(state, uid, message=None):
    """Is a print that is off this tag's amount still going on? Then what is on the spool now is not what will be left. As far
    as was seen: not when the printer has not been heard of for GAP. Here a job of the same key is enough (compare
    on_printer): started again, it draws on that spool too."""
    held = message_of(state.get('tags', {}).get(uid, {}), message)
    return any(run[0] and (heard_of(state, run[0]) or {}).get('key') == run[1] for run in runs_off(held))

def beyond(e): return dict({'over': e.get('over') or 0.0, 'excess': e.get('excess') or 0.0}, **{k: dict(e[k]) for k in ('gave', 'lent') if e.get(k)})

def on_tags(state, serial, book, key, took, drawn, doubt, out=(), whole=None, held=None):
    """Keeps for each tag whose spool a job draws on what that job took: to be written to the tag when the user asks for
    it, and taken off the tag's figure until then: read again as it stands, the tag would put the print's grams back. It is
    kept for every message known of the tag, and for the write under way, but once for each run: an amount typed for the
    spool while that prints has what is left of the print taken off it (catch_up), which the message has off it in full. So
    for a print caught up with (held: since when it has been seen on the printer) a message whose amount is from before it,
    or does not say from when it is, has all that the print needs kept for it (whole: by the tray), not what came off the entry.
    took: take_off's; drawn: {tray: grams the job needs}, for the entries that were out of date before the job (out), whose
    grams are not counted down but were drawn all the same; doubt: {tray: why what the job took cannot be told}.
    An entry keeps the job that drew on it ('drew'): an amount written from it to a tag has that job off it."""
    grams, now, run = {}, time.time(), [serial, key, state.get('runs', {}).get(serial)]
    def has(m): return any(r[:2] == run[:2] and (r[2] == run[2] or (r[2] or 0) >= (run[2] or now)) for r in runs_off(m))     # that run is in the message's list, or off its amount
    given = {}                                                               # what a spool gave for another tray, which that tray's need does not say
    for label, g, beyond_of in took:
        grams[label] = grams.get(label, 0.0) + g
        if beyond_of: given[label] = given.get(label, 0.0) + g
    for label in out: grams[label] = drawn.get(label) or 0.0
    for label, e in book.items():
        g = round(grams.get(label, 0.0), 2)
        if g > 0: e['drew'] = key
        elif e.get('drew') != key: e.pop('drew', None)
        for m in kept_for(state, e):
            took_of_it = max(g, round((whole or {}).get(label, 0.0) + given.get(label, 0.0), 2)) if held and (m.get('dated') or 0) < held else g
            if took_of_it > 0 and not has(m): m.setdefault('used', []).append(dict({'g': took_of_it, 'job': key, 'serial': serial, 'run': run[2], 'at': now}, **({} if label in out else beyond(e))))
        if label in doubt: put_in_doubt(state, e, doubt[label])

def begin_write(state, uid, what, before, after, saved=False):
    """Notes what is about to be written to a tag, ahead of its first byte, in the step that worked it out (guard_tagcard.put):
    a print counted before that is in the amount, and one counted after it is kept for the tag. what: a
    guard_tagcard.Write; before, after: the names of the tag's message as it was read and as it will be; saved: it goes
    into a file, for a phone to write. Until the tag is seen with it (arrived) the message before counts, and the tag stays
    with the tray it was: the prints of the tray the amount is of are kept for the new message meanwhile ('of').
    A write on a reader is kept whole ('pending'): cut short, or never made, it can then be finished.
    An amount weighed for a tray (what.enters) is entered for it here too: with the tag alone written, nothing followed the
    printer, and the prints that came were on neither."""
    if what.again: state['tags'][uid]['pending'].pop('unmade', None); return  # one that was cut short, once more: all is noted
    was = None
    if what.enters:
        old = state.get('spools', {}).get(what.spool[0], {}).get(what.spool[1])
        note_entry(state, what.spool[0], *what.enters); was = [*what.spool, old, state['spools'][what.spool[0]][what.spool[1]]['at']]
    tag, now = spool_tag(state, uid), time.time()
    entry = state['spools'][what.spool[0]][what.spool[1]] if what.counted or what.enters else None
    held, new = {} if what.new else message_of(tag, before), {'at': now}      # a tag without a spool on it is given to one: what is kept of it was another's
    left = [p for p in held.get('used', []) if p not in what.holds]
    if left: new['used'] = left
    if held.get('doubt') and not what.settles: new['doubt'], new['doubted'] = held['doubt'], held.get('doubted')
    if what.counted: off = [what.spool[0], entry['job'], state.get('runs', {}).get(what.spool[0])] if entry.get('drew') and entry['drew'] == entry.get('job') == state.get('jobs', {}).get(what.spool[0]) else None
    elif what.typed: off = None                                              # weighed: what a running print still needs is on the spool
    else: off = run_of(what.holds[-1]) if what.holds else held.get('off')
    if off: new.update({k: v for k, v in (beyond(entry) if what.counted else what.holds[-1] if what.holds else held).items() if k in ('over', 'excess', 'gave', 'lent')}, off=off)
    if what.dated: new['dated'] = what.dated
    if what.spool: new['of'] = own_id(entry) if entry else ''
    elif 'of' in held: new['of'] = held['of']
    if not what.new: tag['known'].setdefault(before, dict(held, at=held.get('at') or now))
    if saved: tag['known'][after] = dict(new, saved=now); tag.pop('pending', None)      # a later change than one still to finish, which would undo it
    else: tag['pending'] = dict(new, id=after, before=before, area=what.area.hex(), was=was)
    for m in sorted((m for m in tag['known'] if m not in ('', tag['on'], before, after)), key=lambda m: tag['known'][m].get('at') or 0)[:-KNOWN]:
        del tag['known'][m]; tag.setdefault('gone', []).append(m[:8])
    if len(tag.get('gone', [])) > GONE: tag['gone'], tag['older'] = tag['gone'][-GONE:], True

def no_write(uid):
    """The write begun was refused before the tag took anything of it: it is as if it had not been asked for. An amount entered
    with it is taken back, but not once a print has come off it: the one before has that print still in it."""
    def change(state):
        serial, label, old, at = (state.get('tags', {}).get(uid, {}).pop('pending', None) or {}).get('was') or (None,) * 4
        book = state.get('spools', {}).get(serial, {}); e = book.get(label)
        if e and e['at'] == at and e['grams'] == e['first'] and not e.get('stale'):
            if old: book[label] = old
            else: del book[label]
            fg.log(f'{label}: the amount entered with the write to its tag is taken back: the tag refused it')
    fg.update_state(change)

def arrived(uid, message, on_reader=True):
    """The tag was read with this message on it. A write begun with it has then arrived, also one that a phone made of a
    saved copy, and the prints that are not in it are the ones that count; the tag is then the tray's that it was written
    from (carried). When the tag itself (on_reader; a file may be an old one) still holds the message from before a write
    begun, nothing of that was written ('unmade'), and it is kept to be made. It is dropped when the tag holds another whole
    message, and when one it was unmade on is empty (message ''): that was erased since."""
    def change(state, look=False):
        tag = state.get('tags', {}).get(uid) or {}; p, known = tag.get('pending'), tag.get('known', {})
        came, gone = bool(p and p['id'] == message), let_go(tag, message)
        unmade = bool(p and not came and message and p.get('before') == message)
        if not message:
            if look: return bool(p and on_reader and p.get('unmade'))
            if p and p.get('unmade'): del tag['pending']
            return
        if look: return came or gone or bool(p and on_reader and not (unmade and p.get('unmade'))) or (message in known and (tag.get('on') != message or bool(known[message].get('saved')) or carried(state, uid, known[message])))
        if came: tag['known'] = dict(known, **{message: {k: v for k, v in p.items() if k in ('used', 'doubt', 'doubted', 'off', 'over', 'excess', 'gave', 'lent', 'of', 'dated', 'at')}})
        elif gone: tag['known'][message] = dict(message_of(tag, message), at=time.time())
        if unmade and on_reader: p['unmade'] = True
        elif came or on_reader: tag.pop('pending', None)
        if message in tag.get('known', {}):
            tag['on'] = message
            for m in tag['known'].values(): m.pop('saved', None)             # copies made of what was on it before
            carried(state, uid, tag['known'][message])
    if change(fg.load_state(), look=True): fg.update_state(change)


def layers_of(status):
    """The job's layer count; None while the printer prepares it, when it may still show that of the job before."""
    return status.get('total_layer_num') if status.get('gcode_state') not in ('PREPARE', 'SLICING') else None

def layer_told(status):
    """Does the printer say which layer it is on?"""
    try: return int(status.get('layer_num')) >= 0
    except (TypeError, ValueError): return False

def layer_of(status):
    """The layer the printer is on; 0 when it does not say, and while it prepares a job, when it may still show the last
    layer of the job before."""
    return int(status['layer_num']) if layer_told(status) and status.get('gcode_state') in RUN else 0

def job_key(status):
    return [str(status.get('task_id') or status.get('subtask_id') or status.get('job_id') or ''), status.get('subtask_name') or '']

def numbered(key):
    """Does the job's number tell it from others? One in LAN-only mode is 0."""
    return key[0] not in ('0', '')

def same_job(a, b):
    """Two keys of one job: a job's name may come in a later report than its number."""
    return a == b or (a[0] == b[0] and numbered(a))

def taken_off(status, state, serial):
    """Is the job the printer shows the run that the entries carrying its key have had taken off them? Not while the
    printer prepares it: a job is counted when it runs. Nor when the job counted was last seen over: the one on the
    printer is then another run under the same key, which the follower has yet to count."""
    return status.get('gcode_state') in RUN and not state.get('ended', {}).get(serial)

def mapped_labels(status):
    """The tray of each filament of the job the printer shows: its label, '' for a filament that is not used (65535),
    None for a tray that cannot be named (fg.pos_label reads the numbers). None in all when the printer reports no
    mapping."""
    mapping = status.get('mapping')
    if not isinstance(mapping, list) or not mapping: return None
    return ['' if code in (65535, -1) else fg.pos_label(code, status) for code in mapping]

def drawn_on(status):
    """The trays the job the printer shows may draw on: the ones its tray mapping names; every loaded tray when the
    mapping cannot be read, or names a tray that is not loaded: the print has then gone on from another spool, and
    which one cannot be read."""
    labels, loaded = mapped_labels(status), {t['label'] for t in fg.trays_of(status)[0]}
    return loaded if labels is None or None in labels or not {l for l in labels if l} <= loaded else {l for l in labels if l}

def job_plate(status):
    """The plate number of the job the printer shows, from the file it prints ("/data/Metadata/plate_1.gcode" on the
    H2D), or None when the printer does not say (an A1 mini printing from its SD card reports ''). It is the plate's
    number in its project, which the guard does not know of a slice (fits): it is said in the log, not matched."""
    m = re.search(r'plate_(\d+)\.gcode$', str(status.get('gcode_file') or ''))
    return int(m.group(1)) if m else None

def takes(s, labels):
    """Can a tray mapping (labels, as mapped_labels gives them; None: the printer reports none) be one of slice s's
    filaments: an entry for each filament the slice uses, or an entry for each filament of the project with the slice's
    slots the ones in use ('' for a filament that is not used)."""
    if labels is None: return True
    fils = s.get('filaments') or []
    if len(labels) == len(fils) and '' not in labels: return True
    return {n + 1 for n, label in enumerate(labels) if label != ''} == {f['slot'] for f in fils}

def fits(s, name, layers, labels=None):
    """Could a job of this name, layer count and tray mapping (labels: see takes) have been made from slice s? Bambu
    Studio names a job "<project>", "<project>_<plate name>", or "<project>_plate_2" for a plate without a name. The
    plate the printer names (job_plate) is not asked: s['plate'] is the number of Bambu Studio's temporary file
    (fg.plate_number), which counts every plate that copy of Bambu Studio has sliced since it started, of any project.
    On 2026-12-16 the plate of a five-plate project named after its plate 1 printed as plate_1, and the guard kept the project's
    slices as plates 2 and 3: up to then the job matched neither."""
    if not (name == s['title'] or name.startswith(s['title'] + '_')): return False
    if layers and s.get('layers') and int(layers) != int(s['layers']): return False
    return takes(s, labels)

def alike(a, b):
    """Do two slices (or a slice and a plate offered at "Send print job") need the same: as many layers, and each
    filament, by slot, its grams within SAME_GRAMS?"""
    fa, fb = a.get('filaments') or [], b.get('filaments') or []
    same = lambda x, y: x == y or (x is not None and y is not None and abs(x - y) <= SAME_GRAMS)
    return a.get('layers') == b.get('layers') and len(fa) == len(fb) and all(f['slot'] == g['slot'] and same(f['grams'], g['grams']) for f, g in zip(fa, fb))

def offered(s, sends):
    """When slice s, as it was sliced, was last offered at "Send print job" (sends: the state file's 'sent'): a plate of
    its project that needs the same (alike). None when it never was."""
    return max((x['at'] for x in sends or [] for p in x['plates'] if p['title'] == s['title'] and alike(p, s)), default=None)

def note_send(plates, now=None):
    """Keeps the plates that can go at a "Send print job" (plates: [(project title, the guard's plate number, the plate as
    fg.parse_plate gives it)]): every plate the sending Bambu Studio has sliced, since which of them is sent cannot be
    read. The slices kept that one of them is (offered) are marked 'sent' with the time, and fg.remember_slice marks a
    slice remembered after the send: Bambu Studio opens the dialog as soon as it has sliced, before the guard has the
    slice's profile. A plate sliced again after it was sent needs another amount, and is not marked."""
    now = time.time() if now is None else now
    send = {'at': now, 'plates': [{'title': title, 'plate': no, 'layers': plate.get('layers'),
                                   'filaments': [{'slot': f['slot'], 'grams': f['grams']} for f in plate['filaments']]} for title, no, plate in plates]}
    def change(state):
        state['sent'] = (state.get('sent', []) + [send])[-SENDS_KEPT:]
        for s in state.get('slices', []):
            if offered(s, [send]): s['sent'] = now
        # A plate sent before the guard has remembered its slice ("slice all", and it is still at the plates before): kept
        # as it is, without a profile. The job was else counted by the plate's earlier slice, or by another plate's.
        for title, no, plate in plates:
            if plate.get('made') and not any(s['title'] == title and alike(s, plate) for s in state.get('slices', [])):
                state.setdefault('slices', []).insert(0, {'title': title, 'plate': no, 'layers': plate.get('layers'), 'at': now, 'made': plate['made'], 'sent': now,
                    'filaments': [{k: f[k] for k in ('slot', 'grams', 'type', 'colour', 'fid', 'nozzle') if k in f} for f in plate['filaments']]})
    fg.update_state(change)

def project_slices(name, slices):
    """The slices of the project a job of this name is named after: the project whose title is the job's name; failing
    that, the one with the longest title that, followed by "_", starts it. By the newest title that starts it, a job
    "Bracket_v2" would be counted by a newer slice of the project "Bracket"."""
    titles = {s['title'] for s in slices if name == s['title'] or name.startswith(s['title'] + '_')}
    title = name if name in titles else max(titles, key=len, default=None)
    return [s for s in slices if s['title'] == title]

def made(s):
    """When slice s was made: its G-code's own time where that is kept, else when the guard remembered it."""
    return s.get('made') or s.get('at') or 0

def candidates(name, layers, slices, labels=None, noted=None):
    """The slices a job may have been made from, newest first: those of the project it is named after (project_slices)
    that fit it (fits), and of those, when "Send print job" offered any, the ones offered at the latest such send. A job
    is not matched to another project's slice: nothing of that project fits, nothing does.
    noted: what the guard knows of when the job started (note_job). A slice made after the job was seen on the printer
    is not what it prints, and a send after that did not start it: the plate sent next, 40 g, once counted for the
    225 g plate that was printing, and the answer was "enough" (issue 44). So a job that ran before the guard could
    see its slice fits none. The sends tell which slice it is only where exactly one of them can have started the job:
    after the job before it was seen, and not longer than UNDER_WAY before the printer was last free, as it reads free
    for minutes after Send. Else all that fit stand; so they do where a slice was offered again since the job was seen,
    and for a printer that names every job alike, whose jobs have no such time."""
    fit, told, noted = [s for s in project_slices(name, slices) if fits(s, name, layers, labels)], noted is not None, noted or {}
    if noted.get('unseen'): return []
    if noted.get('at'): fit = [s for s in fit if made(s) <= noted['at']]
    sends = {s['sent'] for s in fit if s.get('sent')}
    if told:                                                                 # a caller that knows nothing of the job goes by the latest send
        if not noted.get('at') or (sends and max(sends) > noted['at']): return fit
        sends = {at for at in sends if at > max(noted.get('before') or 0, (noted.get('clear') or 0) - UNDER_WAY)}
        if len(sends) != 1: return fit
    return [s for s in fit if s.get('sent') == max(sends)] if sends else fit

def match_slice(name, layers, slices, labels=None, noted=None):
    """The slice a job was made from: the newest of its candidates when they all need the same (alike) or are all slices
    of one plate, else None. None also when nothing fits it: not sliced on this computer while the guard watched, and
    not counted. Two plates that fit alike and need differently (two plates of one project with the same layers) are
    told apart only by a send that offered one and not the other. Until then which of them the printer runs is not
    guessed: owed() and draws() count the one that needs most (versions), and learning records none
    (guard_learn.Recorder). A plate sliced again to need differently is matched to its newest slice as before:
    owed() and draws() count the one of its slices that needs most, and learning keeps its record as not sound."""
    c = candidates(name, layers, slices, labels, noted)
    one_plate = len({(s['title'], s.get('plate')) for s in c}) == 1
    return c[0] if c and (one_plate or all(alike(s, c[0]) for s in c)) else None

def versions(status, slices):
    """The slices the job the printer shows may have been made from: its candidates, and the earlier slices of their
    plates that fit it too, which fg.remember_slice keeps: with the newest alone, a plate sliced again while it prints
    (fewer copies for the next run) has the running job counted by the new slice, 91 g where it needs 205 g. Which of
    them the printer runs cannot be read, so owed() and draws() take the largest need among them."""
    name, layers, labels = status.get('subtask_name') or '', layers_of(status), mapped_labels(status)
    plates = {(s['title'], s.get('plate')) for s in candidates(name, layers, slices, labels, status.get(NOTED))}
    until = (status.get(NOTED) or {}).get('at')                              # an earlier slice of the plate may be the one that prints, a later one not
    return [x for x in slices if (x['title'], x.get('plate')) in plates and fits(x, name, layers, labels) and not (until and made(x) > until)]

def unmatched(status, slices):
    """Why the job the printer shows is matched to no slice (match_slice), in one line for the log; '' when it is."""
    name, layers, labels = status.get('subtask_name') or '', layers_of(status), mapped_labels(status)
    noted = status.get(NOTED)
    if match_slice(name, layers, slices, labels, noted): return ''
    told = lambda some: '; '.join(f"{fg.plate_words(dict(s, plate=s)) or 'a plate'}, {s.get('layers')} layers, " + ' + '.join('?' if f['grams'] is None else f"{f['grams']:.0f} g" for f in s.get('filaments') or [])
                                  for s in some[:6]) + ('; ...' if len(some) > 6 else '')
    plate, used = job_plate(status), None if labels is None else sum(1 for label in labels if label != '')
    job = f'job "{name}" (' + ', '.join(x for x in (f'plate {plate}' if plate else '', f'{layers} layers' if layers else '',
                                                     '' if used is None else f"{used} filament{'s' if used != 1 else ''}") if x) + ') is matched to no slice: '
    own, c = project_slices(name, slices), candidates(name, layers, slices, labels, noted)
    noted = noted or {}
    if noted.get('unseen'): return job + 'it was on the printer before the guard watched, so which slice it prints cannot be told'
    if not own: return job + 'no project of that name was sliced on this computer while the guard watched'
    if not c and noted.get('at') and candidates(name, layers, slices, labels): return job + f'the slices of "{own[0]["title"]}" that fit it were made after it started'
    if not c: return job + f'none of the slices of "{own[0]["title"]}" fits it: ' + told(own)
    return job + 'it fits these alike, ' + ('offered together at the last "Send print job"' if c[0].get('sent') else 'and no "Send print job" told them apart') + ': ' + told(c)

def spool_in(tray): return [*identity(tray), tray.get('spool') or '']

def spools_in(status):
    """What each tray holds (spool_in); {} for a report the guard cannot read: the note of the job must not fail on it."""
    try: return {t['label']: spool_in(t) for t in fg.trays_of(status)[0]}
    except Exception: return {}

def note_job(serial, status, state=None):
    """Keeps in the state file the job the printer has on it, or that it has none, and puts what is known of when the
    job started into the status (NOTED), where candidates reads it. fg.remember_slice does not let go of a slice such a
    job may be printed from.
    The printer's own number of a job tells it from others, whatever its layer count, which may come later than the job.
    Kept of a job ('on'): name, layers, key; 'held', since when it has been seen on the printer without a break (GAP), which holds
    for a printer that names every job alike too: a job that is prepared once it ran is another run; 'ran', whether it was running then, and 'layer', the one it was at (None when the printer did not say), for an amount entered during it (enter), written to the minute while the printer has no entered amount; 'before', when the job before it was first seen ('began'); 'at', when it was first seen; 'clear', when the printer was last seen
    without it; 'spools', what each tray held then (spool_in); 'seen', when it was last seen, to the minute; 'unseen': the guard has not seen the printer without it
    since it began to watch ('since' to 'until', fg.watch), so its slice may be one the guard never saw. Kept of a printer without
    a job ('clear'): when it was last seen so, to the minute. A printer that names every job alike does not say whether
    this is the job seen before: nothing is told of when it started. A state file that cannot be written now leaves
    the note as it was."""
    now, state = time.time(), fg.load_state() if state is None else state
    def noted(state):
        """(the job kept so far, when the printer was last seen free, the job as it is to be kept or None)"""
        old, clear = state.get('on', {}).get(serial), state.get('clear', {}).get(serial)
        if status.get('gcode_state') not in fg.BUSY: return old, clear, None
        job = {'name': status.get('subtask_name') or '', 'layers': status.get('total_layer_num'), 'key': job_key(status)}
        if old and (all(old.get(k, job[k]) == job[k] for k in job) or (job['key'][0] not in ('0', '') and (old.get('key') or [None])[0] == job['key'][0])): job = dict(old, **job)
        else:
            job['clear'] = max(clear or 0, (old or {}).get('seen') or 0) or None
            if job['key'][0] not in ('0', ''):
                job['at'] = now
                if state.get('began', {}).get(serial): job['before'] = state['began'][serial]
                if state.get('since') and ((job['clear'] or 0) < state['since'] or (state.get('until') or 0) > state['since']): job['unseen'] = True
        ran = status['gcode_state'] in RUN
        if not job.get('held') or now - job.get('seen', 0) >= GAP or (job.get('ran') and not ran):
            job['held'] = now
            if job.get('ran'): job.pop('spools', None)
        job['ran'] = ran
        if not job.get('spools'): job['spools'] = spools_in(status)
        if now - job.get('seen', 0) > 60: job['seen'] = now
        # A later layer alone is not worth a write of the whole state file every few seconds where there is nothing to count down.
        layer = layer_of(status) if layer_told(status) else None
        if state.get('spools', {}).get(serial) or job != old or 'layer' not in job or (layer is not None and layer < (job['layer'] or 0)): job['layer'] = layer
        return old, clear, job
    def keep(state):                                                         # worked out anew: a job another process saw end since is not put back, and this is then a run of its own
        job = noted(state)[2]
        if job:
            state.setdefault('on', {})[serial] = job
            if job.get('at'): state.setdefault('began', {})[serial] = job['at']
        else: state.get('on', {}).pop(serial, None); state.setdefault('clear', {})[serial] = now
        return job
    old, clear, job = noted(state)
    try:
        if job != old if job else old or now - (clear or 0) > 60: job = fg.update_state(keep)
    except OSError: pass
    if job: status[NOTED] = told_of(job)
    else: status.pop(NOTED, None)

def look_at_printers(cfg):
    """Asks each printer Bambu Studio knows once what it prints, when the guard starts: a job already on it then was
    started unseen (note_job), and a printer without one is known to be free from now on. A printer found with a job on it
    is marked as printing, as a follower marks it (JobWatch.mark_printing): with learning on it is followed (followed()),
    and the guard does not go before that print is over (fg.Guard.go_with_studio)."""
    try: conf = fg.bs_conf(); printers = fg.known_printers(conf)
    except Exception: return                                                 # the first check says what is wrong with the configuration
    for p in printers:
        try:
            ip = fg.printer_ip(p['serial'], cfg)
            if not ip: continue
            status = fg.read_status(ip, p['serial'], conf['access_code'][p['serial']])
            note_job(p['serial'], status)
            if status.get('gcode_state') in fg.BUSY: fg.update_state(lambda st: st.setdefault('printing', {}).__setitem__(p['serial'], time.time()))
        except Exception as e: fg.log(f"{p['name']}: what it prints could not be read at the start: {e}")

def sends_unknown():
    """"Send print job" opened and what it offers is not kept (checks paused, "at_send" off, a plate that could not be
    read): the sends kept no longer tell which plate was sent last, so they are let go, and a job is counted by the one
    that needs most of all that fit it."""
    def change(state):
        state.pop('sent', None)
        for s in state.get('slices', []): s.pop('sent', None)
    fg.update_state(change)

def paired(status, slices, all_labels):
    """The job the printer shows, filament by filament: (the slice it was made from, [(tray label, filament of that
    slice)], the trays whose draw cannot be told). The pairs are [] when they cannot be told, and the trays in doubt are
    then every loaded tray (the mapping cannot be read) or the mapped ones (the slice or a filament's tray is unknown)."""
    labels = mapped_labels(status)
    if labels is None and len(all_labels) != 1: return None, [], set(all_labels)   # no mapping and several trays: any of them may be in use
    if labels is not None and None in labels: return None, [], set(all_labels)     # a tray that cannot be named: none is certain
    used = set(all_labels) if labels is None else {l for l in labels if l}
    s = match_slice(status.get('subtask_name') or '', layers_of(status), slices, labels, status.get(NOTED))
    if not s: return None, [], used                                                # not sliced on this computer, or which slice cannot be told: the trays are known, the grams are not
    fils = s['filaments']
    if labels is None: pairs = [(all_labels[0], f) for f in fils]
    elif all(labels) and len(labels) == len(fils): pairs = list(zip(labels, fils))                     # one entry per filament in use
    else: pairs = [(labels[f['slot'] - 1] if 0 < f['slot'] <= len(labels) else '', f) for f in fils]  # one entry per filament of the project
    if not all(label for label, _ in pairs): return s, [], used                     # a filament without a tray: the mapping is not read right
    return s, pairs, set()

def filaments_of(status, slices):
    """{tray label: what the slice says of the filament the job the printer shows draws from that tray}, in a tray's
    shape for fg.same_filament: for a tray that is no longer loaded, it tells which spools the print may have gone on
    from. A slice kept by a guard before 1.5.0 does not say, and its trays are not in it. Of a job that may be printed
    from more than one slice (versions), a tray is in it where they all say the same of its filament."""
    out, labels = None, [t['label'] for t in fg.trays_of(status)[0]]
    for v in versions(status, slices):
        _, pairs, _ = paired(status, [v], labels)
        one = {label: {'label': label, 'type': f['type'], 'colour': f['colour'], 'fid': f.get('fid') or '', 'nozzle': f.get('nozzle')} for label, f in pairs if f.get('type') and f.get('colour')}
        out = one if out is None else {label: x for label, x in out.items() if one.get(label) == x}
    return out or {}

def draws(status, slices, all_labels):
    """({tray label: grams} the job the printer shows draws, the trays whose draw cannot be told). Of a plate kept in
    several slices that fit the job (versions), per tray the largest; and when one of them leaves a tray in doubt, no
    draw is told. A filament the slice has no weight for (fg.parse_plate) puts its own tray among those in doubt, and
    leaves the other trays their draws: dropped with it, an entered spool the job also draws on was neither counted
    down nor made out of date."""
    drawn, doubt, told = {}, set(), True
    for v in versions(status, slices) or [None]:
        _, pairs, unknown = paired(status, [v] if v else [], all_labels)
        if not pairs: told = False                                           # this slice pairs no tray with a filament: every tray it names is in doubt
        one = {}
        for label, f in pairs:
            if f['grams'] is None: unknown = unknown | {label}
            else: one[label] = one.get(label, 0.0) + f['grams']
        doubt |= unknown; drawn.update({label: max(g, drawn.get(label, 0.0)) for label, g in one.items()})
    return ({label: g for label, g in drawn.items() if label not in doubt} if told else {}), doubt

def owed(status, slices, since=None):
    """({tray label: grams the job the printer shows still needs from it}, counted). counted: None when no job is on
    the printer; False when one is and what it still needs cannot be told (not sliced on this computer while the guard
    watched, no profile, a tray that cannot be named), and then nothing is guessed; True with the grams. Still needed is
    the slice's per-layer profile from the printer's layer to the end, that layer counted whole: a figure too low loses
    a print, one too high only warns early. In PREPARE, or without a layer, all of it: a printer that prepares a job may
    still show the last layer of the job before. Of a plate kept in several slices that fit the job (versions), per tray
    the largest: never less than the job needs; and when one of them cannot be told, none is.
    since: {tray: layer}, the amounts entered during the job and from where it is to be taken off them (typed_since). What
    the job needs of such a tray is counted from there; so is what it needs of another tray it may have gone on from to
    such a spool: one of the same filament, or no longer loaded, but not one whose reading shows what it gave since."""
    if status.get('gcode_state') not in fg.BUSY: return {}, None
    trays, _ = fg.trays_of(status)
    by, out = {t['label']: t for t in trays}, {}
    def start(label):
        t = by.get(label)
        return min([layer_of(status)] + [n for l, n in (since or {}).items() if l == label or (l in by and (t is None or (not t['grams'] and fg.same_filament(t, by[l]))))])
    for v in versions(status, slices) or [None]:
        s, pairs, _ = paired(status, [v] if v else [], [t['label'] for t in trays])
        profile = fg.load_profile(s) if pairs else None
        if not profile or any(f['slot'] not in profile for _, f in pairs): return {}, False
        one = {}
        for label, f in pairs: one[label] = one.get(label, 0.0) + sum(profile[f['slot']][start(label):])
        out.update({label: max(g, out.get(label, 0.0)) for label, g in one.items()})
    return out, True

def since_written(status, slices, written):
    """{tray: all the job the printer shows needs of it}, for the trays whose amount was read from a tag (written: {tray: when
    the tag says it was so, 0 where it does not, None for an amount from elsewhere}), unless that was after the job was first
    seen, and it has been seen without a break since ('held', note_job). Such an amount is what the spool held before
    anything the job has drawn: all of it comes off, not what is left to print; also where that is not certain."""
    early = from_before(status, written)
    return {l: g for l, g in draws(status, slices, [t['label'] for t in fg.trays_of(status)[0]])[0].items() if l in early} if early else {}

def from_before(status, written):
    held = (status.get(NOTED) or {}).get('held')
    return {l for l, at in written.items() if at is not None and not (held and at >= held)}

def gone_on(status, slices, written, rest, excess):
    """{tray: why} for the trays with an amount from a tag of before the job (written: as since_written has it) that the
    print may have gone on to before the tag was read in: what it drew there is on no list, and how much that is cannot be
    told. Seen of that is a tray of the job that is empty, reads 0 g, holds another spool than when the job was first seen
    (note_job), or is an entered one of which the print needs less (rest: owed) than goes beyond it (excess: of the entries
    counted before, whichever spools that was then taken off). Not with auto refill off."""
    early, trays, seen = from_before(status, written), {t['label']: t for t in fg.trays_of(status)[0]}, (status.get(NOTED) or {}).get('spools') or {}
    if not early or status.get('gcode_state') not in RUN or fg.backup_groups(fg.refill_of(status)) == []: return {}
    fils, out = filaments_of(status, slices), {}
    for l in draws(status, slices, list(trays))[0]:
        t, was = trays.get(l), seen.get(l)
        now = t and spool_in(t)
        other = bool(t and was and (was[:2] != now[:2] or (was[2] and now[2] and was[2] != now[2])))
        why = ('is empty' if not t else 'holds another spool than when that print was first seen' if other else 'reads 0 g' if t['grams'] is not None and t['grams'] <= 0
               else 'has run out' if excess.get(l, 0.0) > rest.get(l, 0.0) + 1e-6 else '')
        who = fils.get(l) or (dict(t, type=was[0], colour=was[1]) if other else t)
        if why: out.update({x: f'{l} {why}, and the running print may have gone on to {x} before its tag was read' for x in early if x in trays and x != l and (not who or fg.same_filament(who, trays[x]))})
    return out

def take_off(book, trays, need, now, fils=None, groups=None, late=False, still=None, guessed=None):
    """Takes what a job needs of each tray (need: {label: grams}) off the entries counted in this step (now: their
    labels), and what it needs beyond a tray's amount off the spools AMS auto refill goes on with (fg.same_filament;
    groups: fg.backup_groups): the others of the tray's backup group in the printer's order, where it reports them;
    else the other loaded spools of the same filament, the fullest first; none while auto refill is off. fg.credit
    takes it off them the same way while the job prepares. An entered spool's part comes off its entry; that of a spool the
    printer measures is left to its reading. A tray's amount is its entry's grams, or the reading of a tray the
    printer measures (trays: fg.trays_of). Where it is not known (no tag and no entry, or an entry out of date), what
    goes beyond it cannot be told, and the entered spools of its filament become out of date. So they do for a tray
    that is no longer loaded: the print has gone on from another spool; of its filament as the slice names it (fils:
    filaments_of), or, when the slice does not, any spool. (A tray that is gone is in no group the printer reports now:
    its spools are told by its filament, whatever groups says.)
    The same where what the job draws on a tray cannot be told (need None: a job the guard cannot count, a filament
    without a weight): the entered spools of that tray's filament may be what it goes on from.
    Kept with the entries while the job runs, for fg.credit: 'over', what the job needs beyond an entry that no entered
    spool gave (credit takes it off the spools the printer measures until their readings have fallen by it); 'excess', all it
    needs beyond that entry; 'gave',
    {tray: grams} an entry gave for a tray the printer measures (credit does not take that off again). For an entry made
    later: 'lent', {tray: grams} the entered spools gave for this one. The amount of a spool entered again has nothing
    taken off it, so what the job needs beyond a tray is then divided anew, in the same order, over the entries made since
    (now) and those that stand. What stands keeps what was taken off it, and counts here with as much of that as the job
    may still draw: of a print that has gone on to them, the first in the order are taken to be used up first.
    late: the job runs already (catch_up). Where the printer reports no groups and the tray may have run out by now, the
    print is on one of the other spools, and of several it is not known which: the fullest now need not be the fullest
    then. An entry made since then has all of it taken off, whatever the order gives it, and that is not noted as given:
    credit goes on taking it off the spool it takes for the one in use. A tray typed as empty has run out; one typed with
    some grams on it is taken to have them still.
    still: what the job needs from the layer it is at now, where need counts from an earlier one. 'gave' goes by it: with
    grams in it that were drawn before, credit left as many too few to the spools the printer measures. Nor is what an
    entry that stands still holds and may be drawn on for, by the order, noted as given by one after it (one that has given
    nothing yet: spare); nor what one gave for a measured tray that has run out, though all of it may be drawn: noted twice, it was owed by nobody
    once the first of them was entered again.
    guessed: for a check (before_check), a list: the trays are added whose needs were taken off like that, on a guess.
    Returns ([(label, grams taken off its entry, the tray they were needed beyond or None)], [(label made out of date,
    why, in the log's words)])."""
    by, took, doubt = {t['label']: t for t in trays}, [], []
    def most(l): return book[l]['grams'] + sum(g for x, g, b in took if x == l and b)      # which spool the AMS goes on to is a guess: what was taken off for that may still be there
    for label, n in need.items():
        t, e = by.get(label), book.get(label)
        own, who, pairs = e if e and not e.get('stale') else None, t or (fils or {}).get(label), groups if t else None
        typed_empty = own and label in now and not own['grams']
        mates = [o['label'] for o in trays if o['label'] in now and o['label'] != label and not book[o['label']].get('stale') and (fg.same_filament(who, o, pairs) if who else not own)]
        # A tag's spool whose entry is out of date already is not counted down, and may be the one the print goes on to: what its tag says holds no longer either.
        behind = [o['label'] for o in trays if o['label'] in now and o['label'] != label and book[o['label']].get('stale') and book[o['label']].get('tag') and (fg.same_filament(who, o, pairs) if who else not own)]
        if n is None:
            doubt += [(l, f'what it draws on {label} cannot be told') for l in behind]
            for l in mates: lapse(book[l], f'a print the guard could not count drew on {label} and may have gone on from it', most(l)); doubt.append((l, f'what it draws on {label} cannot be told'))
            continue
        lent, spent = {l: g for l, g in ((own or {}).get('lent') or {}).items() if l not in now and l in book and l in by}, 0.0   # what the entries that stand gave; what is drawn of it
        if own and label in now:
            excess, lent = max(0.0, n - e['grams']), {}; over = excess
            if excess > 1e-6: e['excess'] = excess                           # as it was first: 'over' is less by what entered spools gave, and whether the print has gone on goes by all of it (gone_on)
            took.append((label, n - excess, None)); e['grams'] = max(0.0, e['grams'] - n)
        elif own: beyond = (e.get('over') or 0.0) + sum((e.get('lent') or {}).values()); excess = over = min(beyond, n); spent = beyond - excess    # counted before
        elif t and t['grams'] is not None:
            excess, lent = max(0.0, n - t['grams']), {l: x['gave'][label] for l, x in book.items() if l not in now and l in by and (x.get('gave') or {}).get(label)}
            if not t['grams']: spent = sum(lent.values())                    # run out: how much of it is drawn is not known, and may be all
        else:
            doubt += [(l, f"{label}'s amount is not known") for l in behind]
            for l in mates: lapse(book[l], f'a print on {label}, whose amount is not known, may have gone on from it', most(l)); doubt.append((l, f"{label}'s amount is not known"))
            continue
        if excess > 1e-6: doubt += [(l, f'it needs more than {label} holds') for l in behind]
        spare = {l: x['grams'] for l, x in book.items() if late and who and l in by and l not in now and l not in lent and l != label and not x.get('stale') and fg.same_filament(who, by[l], pairs)}
        have = {o['label']: book[o['label']]['grams'] + lent.get(o['label'], 0.0) if o['label'] in book else o['grams'] for o in trays       # in the trays' order, as credit takes equals
                if o['label'] in mates or o['label'] in lent or o['label'] in spare or (who and o['grams'] is not None and o['label'] not in book and fg.same_filament(who, o, pairs))}
        guess = excess if late and pairs is None and sum(g > 0 for g in have.values()) > 1 and (spent or typed_empty or (not own and not t['grams'])) else 0.0
        if guess and guessed is not None: guessed.append(label)
        after = 0.0 if guess else excess if own or still is None else min(excess, max(0.0, still.get(label, 0.0) - t['grams']))
        for l in fg.backup_order(label, list(have), pairs, have):
            if l in spare: after = max(0.0, after - spare[l]); continue
            if l in lent:
                drawn = min(spent, lent[l]); after = max(0.0, after - have[l] + (drawn if own else 0.0)); spent -= drawn; lent[l] -= drawn; excess = max(0.0, excess - lent[l]); over = max(0.0, over - lent[l]) if own else 0.0
                continue
            g = min(have[l], excess); excess -= g; real = min(have[l], after); after -= real; off = max(g, min(have[l], guess))
            if off <= 0 or l not in mates: continue                         # a measured spool's part shows in its reading: nothing to keep
            book[l]['grams'] -= off; took.append((l, off, label))
            if real <= 0: continue
            if own: over -= real; lent[l] = real
            else: gave = book[l].setdefault('gave', {}); gave[label] = gave.get(label, 0.0) + real
        if own and over > 1e-6: e['over'] = over
        elif own: e.pop('over', None)
        if own and any(lent.values()): e['lent'] = {l: g for l, g in lent.items() if g}
        elif own: e.pop('lent', None)
    return took, doubt

def count(serial, status, run=None):
    """Takes the job the printer shows off the entered amounts of the trays it uses (take_off), and notes it counted (for
    each entry and for the printer) in the same write: a count is never half done. run: what tells this run of it from
    another under the same key (on_printer): when it was counted."""
    key = job_key(status)
    def change(state):
        book = state.get('spools', {}).get(serial, {})
        if not book: return
        trays, _ = fg.trays_of(status)
        if trays: drawn, unknown = draws(status, state.get('slices', []), [t['label'] for t in trays])
        else: drawn, unknown = {}, set(book)                                 # a status without its spools: nothing is certain
        state.setdefault('jobs', {})[serial] = key; state.setdefault('ended', {})[serial] = status.get('gcode_state') not in RUN; state.setdefault('runs', {})[serial] = run or time.time()
        out = [label for label, e in book.items() if e.get('stale')]
        for label, e in book.items():
            e['job'] = key; [e.pop(k, None) for k in ('over', 'excess', 'gave', 'lent')]          # what the job before left to other spools is history
            if label in unknown: lapse(e, 'a print the guard could not count has drawn on it', e['grams'])
        took, doubt = take_off(book, trays, dict(drawn, **dict.fromkeys(unknown)), set(book), filaments_of(status, state.get('slices', [])), fg.backup_groups(fg.refill_of(status)))
        on_tags(state, serial, book, key, took, drawn, dict({label: 'a print the guard could not count has drawn on it' for label in unknown}, **{l: f'a print may have gone on to it: {b}' for l, b in doubt}), out)
        fg.log(f"job \"{status.get('subtask_name')}\" counted: " + (', '.join(f'{l} -{g:.0f} g' + (f' that it needs beyond {b}' if b else '') for l, g, b in took) or 'no entered spool drawn on')
               + (f"; out of date: {', '.join(sorted(l for l in unknown if l in book))}" if unknown & set(book) else '')
               + ''.join(f"; out of date: {l}, which the print may go on from: {b}" for l, b in doubt))
    fg.update_state(change)

def typed_since(book, key):
    """{tray: the layer of the job (key) it was entered at (enter)}, for the entries that no job has been taken off yet: 0
    for one made before the job was seen running. One is not in it when the layer is not known: the job is then taken
    off from the layer it is at."""
    out = {l: e['typed']['layer'] if same_job(e['typed']['key'], key) else 0 for l, e in book.items() if e.get('typed') and not e.get('job') and not e.get('stale')}
    return {l: layer for l, layer in out.items() if layer is not None}

def ended_meanwhile(serial, status, state=None):
    """Entries made while a job ran that is no longer the one that runs, before the ledger had taken it off them. The job
    shown is that one, over: it ran on to its end, and what it needed from the layer it was at then comes off (catch_up),
    also when it was cancelled. Another job is shown, or one of a printer that names every job alike at an earlier layer
    (by more than SLACK: a check may judge a report a little older than the follower's last): how the first ended, and
    what it drew, is not known, and the entries are out of date. What was typed is then still the most the spool holds
    ('most'), and a plate that needs more is short (fg.assess)."""
    if 'gcode_state' not in status: return
    key, busy = job_key(status), status['gcode_state'] in fg.BUSY
    back = layer_of(status) + SLACK if busy and not numbered(key) and (status['gcode_state'] not in RUN or layer_told(status)) else None
    def lost(e):
        typed = e.get('typed') or {'key': NO_JOB}
        if e.get('stale') or e.get('job') or typed['key'] == NO_JOB: return None
        if not same_job(typed['key'], key) or (back is not None and back < (typed['layer'] or 0)): return 'another'
        return None if busy else 'over'
    now = {lost(e) for e in (fg.load_state() if state is None else state).get('spools', {}).get(serial, {}).values()}
    def change(st):
        for l, e in st.get('spools', {}).get(serial, {}).items():
            if lost(e) == 'another' and lapse(e, 'the print that ran when it was entered was over before the guard looked at the printer'):
                e['most'] = e['grams']; put_in_doubt(st, e, e['why']); fg.log(f"{l}: amount out of date: {e['why']}")
    if 'another' in now: fg.update_state(change)
    if 'over' in now: catch_up(serial, status, state)

def before_check(serial, status):
    """The printer's entries as a check is to count them (status: noted by note_job), as it may come before the follower's
    look and where nothing follows the printer. Entries whose print is over are dealt with (ended_meanwhile). Where an
    entered spool gave for another one, or which one gives is not known, catch_up is worked out for this check alone and
    not kept: fg.credit can take a running job off an amount entered since, but not divide anew what those spools gave
    (take_off). Not where that would make an entry out of date: an amount far too small for the plate then read "unknown".
    The follower's look decides on that."""
    overtaken(serial, status); ended_meanwhile(serial, status); state = fg.load_state()
    book = state.get('spools', {}).get(serial, {})
    if state.get('jobs', {}).get(serial) != job_key(status) or not taken_off(status, state, serial): return book
    given, guessed = any(e.get('gave') or e.get('lent') for e in book.values()), []
    then = catch_up(serial, status, fg.load_state(), view=guessed)
    return then if then and (given or guessed) else book

def catch_up(serial, status, state=None, view=None):
    """Entries the job the printer shows has not been taken off, although it was counted (or taken as the baseline) for
    the printer: made while it ran. What it still needs of their trays comes off now, as a print is counted in full
    (take_off: what it needs beyond a tray's amount included). When that cannot be told, the low side, as for a job
    that starts after the entry was made: with the slice known and only its per-layer profile missing, all the job
    needs comes off; otherwise (not sliced here, a tray that cannot be named) the entries of the trays the job may draw
    on are out of date. An entry of a tray such a job does not use is marked 'missed': a check takes the running print
    off it as far as it can tell then. What it still needs is counted from the layer the entry was made at (typed_since);
    of a job that is over by now, too: it is taken as it stood then, and an entry it makes out of date keeps what was typed
    as the most its spool holds. view (take_off's guessed): works on `state`, writes and logs nothing, and gives the
    entries as they would be, None when one of them would be out of date (before_check). Returns True when it changed an
    entry."""
    key, name = job_key(status), status.get('subtask_name')
    if not any(e.get('job') != key for e in ((fg.load_state() if state is None else state).get('spools', {}).get(serial, {}) or {}).values()): return False
    say = fg.log if view is None else lambda text: None
    def change(st):
        book = st.get('spools', {}).get(serial, {})
        late, (trays, _) = {l: e for l, e in book.items() if e.get('job') != key}, fg.trays_of(status)
        if not late: return False
        since, then = typed_since(late, key), status
        ran = [e['typed'] for e in late.values() if e.get('typed') and same_job(e['typed']['key'], key)]
        before = {l: e['grams'] for l, e in late.items() if not e.get('stale')}
        if ran and status.get('gcode_state') not in fg.BUSY: then = dict(status, gcode_state='RUNNING', layer_num=min(x['layer'] or 0 for x in ran), **{NOTED: ran[0].get(NOTED)})
        (need, counted), unknown = owed(then, st.get('slices', []), since), set()
        now_needs, written, slices = owed(status, st.get('slices', []))[0], {l: e.get('written') for l, e in late.items()}, st.get('slices', [])
        on, out = gone_on(then, slices, written, now_needs, {l: e.get('excess') or 0.0 for l, e in book.items() if l not in late}), [l for l, e in late.items() if e.get('stale')]
        whole = since_written(then, slices, written) if counted else {}; need = dict(need, **whole)
        all_of = draws(then, slices, [t['label'] for t in trays])[0] if counted else {}
        if counted is False:
            need, unknown = draws(then, st.get('slices', []), [t['label'] for t in trays]) if trays else ({}, set(late))
            for l, e in late.items():
                if l in unknown: lapse(e, 'a print the guard could not count has drawn on it', e['grams']); say(f'{l}: entered during "{name}", a print the guard cannot count: out of date')
                elif l not in need: e['missed'] = key
        took, doubt = take_off(book, trays, dict(need, **dict.fromkeys(unknown)), set(late), filaments_of(then, st.get('slices', [])), fg.backup_groups(fg.refill_of(status)), late=True,
                               still=now_needs if since else None, guessed=view)
        doubt += [(l, why) for l, why in on.items() if lapse(book[l], why, book[l]['grams'] + sum(g for x, g, b in took if x == l and b))]
        dated = [l for l in before if late[l].get('stale')]
        if view is not None and dated: return False
        if then is not status: [late[l].update(most=before[l]) for l in dated]
        on_tags(st, serial, late, key, took, need, dict({l: 'a print the guard could not count has drawn on it' for l in unknown}, **{l: f'a print may have gone on to it: {b}' for l, b in doubt}), out,
                all_of, (then.get(NOTED) or {}).get('held'))
        for l, g, b in took:
            say(f'{l}: entered during "{name}": ' + (f'what that print still needs beyond {b}, {g:.0f} g' if b else f'all that print needs of it, {need[l]:.0f} g (the amount on its tag is from before)' if l in whole else f'what that print still needs of it, {need[l]:.0f} g' if counted else
                                                           f'all that print needs of it, {need[l]:.0f} g (how far it is cannot be told)') + f", taken off: {book[l]['grams']:.0f} g")
        for l, b in doubt: say(f"{l}: entered during \"{name}\": out of date, as the print may go on from it: {b}")
        for e in late.values(): e['job'] = key
        return bool(late)
    if view is not None: return state['spools'][serial] if change(state) else None
    return fg.update_state(change)

def overtaken(serial, status, state=None):
    """The first look at the printer since an amount was entered for a tag's spool while a job ran ('during'): makes it out of
    date, and what the tag says doubtful, when that run is no longer on the printer. It ended in between, so nothing was
    taken off for it (catch_up): a tag read in at the last layer stood with the whole print still in it."""
    now = [job_key(status), (status.get(NOTED) or {}).get('held')]
    if not any('during' in e for e in (fg.load_state() if state is None else state).get('spools', {}).get(serial, {}).values()): return
    def change(st):
        why = 'the print that ran when it was entered was over before the guard looked at the printer'
        for l, e in st.get('spools', {}).get(serial, {}).items():
            if e.pop('during', now) == now: continue
            put_in_doubt(st, e, why)
            if lapse(e, why, e['grams']): fg.log(f'{l}: amount out of date: {why}')
    fg.update_state(change)

def unfollowed(serial, before, followed):
    """Makes out of date, at a follower's first look, the entries made before `before` that nothing has followed the
    printer since (followed: when it was last followed, None: never). An amount entered with no guard running, on the
    card of "check --popup", would else be taken for the spool's amount by a guard started a day and two prints later:
    the first look counts nothing of what has run."""
    def change(state):
        why, old = 'it was entered long before the printer was first followed, which may have printed since', []
        for l, e in state.get('spools', {}).get(serial, {}).items():
            if e['at'] >= before or (followed and followed >= e['at']): continue
            put_in_doubt(state, e, why)
            if lapse(e, why): old.append(l)
        return old
    old = fg.update_state(change)
    if old: fg.log(f"entered amounts out of date: {', '.join(old)}: entered more than ten minutes before the printer was first followed, and it may have printed since")

def all_out_of_date(serial, why):
    """No entry of the printer holds any more, for this reason, nor does what the tags of their spools say: read in again, a
    tag gave back the amount from before the prints that were missed."""
    def change(state):
        for e in state.get('spools', {}).get(serial, {}).values(): lapse(e, why); put_in_doubt(state, e, why)
    fg.update_state(change); fg.log(f'entered amounts out of date: {why}')


class JobWatch(threading.Thread):
    """Follows one printer while it is to be followed (followed()): a standing, read-only subscription to its status,
    looked at every 3 seconds. Each job is counted once, when it is first seen running (or already over), for the
    entered amounts; and every look goes to the learning's Recorder while learning is on. A job counted and since seen
    over, found on the printer again, is another run of it (`ended`, kept in the state file: the next guard knows it
    too)."""
    def __init__(self, serial, cfg):
        import guard_learn
        super().__init__(daemon=True)
        self.serial, self.cfg, self.stopped = serial, cfg, threading.Event()
        state = fg.load_state()
        self.recorder, self.entered, self.said = guard_learn.Recorder(serial), serial in serials(state), set()
        self.printing = self.marked(state)                                   # when a look last saw it printing (kept in the state file); 0: not printing
        self.counted = state.get('jobs', {}).get(serial)                     # the key of the last job counted; None = take the first sighting as the baseline
        self.ended = bool(state.get('ended', {}).get(serial))                # was that job last seen not running? Then the same key on the printer is another run
        self.followed = state.get('followed', {}).get(serial)                # when the printer last reported, at the last look (kept in the state file, to the minute)
        self.saved = 0.0
        self.seen = (None, None)                                             # (state, key) at the last look that was dealt with
        self.going = {}                                                      # {tray: why} the entries the last look found ended
        self.lost = False                                                    # the last link got no report: look for the printer's address again
        self.told = None                                                     # the key of the last job the log was told of, matched or not

    def look(self, status, gap=False, state=None, at=None):
        """status: the printer's whole status now. gap: it was not followed for a while before this look. at: when the
        printer reported it (now, when not given). Returns True when it counted a job (or, failing that, made the
        entries out of date). An entry made while this job ran is caught up with it (catch_up). What cannot be dealt
        with now (fg.StateBusy: the state file could not be written) is left for the next look."""
        gstate, key, held = status.get('gcode_state'), job_key(status), (status.get(NOTED) or {}).get('held')
        running, done = gstate in RUN, False
        overtaken(self.serial, status, state)
        ended_meanwhile(self.serial, status, state)
        if (gstate, key) != self.seen or gap:
            again = key == self.counted and gstate in fg.BUSY and (self.ended or not running)   # the job counted is on the printer anew: another run of it
            if self.counted is None:                                         # baseline: what runs or has run is not counted, what is being prepared will be
                self.remember(key if gstate in STARTED else NO_JOB, not running, held or time.time()); unfollowed(self.serial, (time.time() if at is None else at) - GAP, self.followed)
            elif gap and (key != self.counted or again or key[0] in ('0', '')):   # prints may have come and gone unseen: this one, and how many before it?
                away = f'{((time.time() if at is None else at) - self.followed) / 60:.0f} minutes' if self.followed else 'a while'
                all_out_of_date(self.serial, f'the printer was not followed for {away} and ' + ('has printed since' if key != self.counted or again else
                                                                                                 'may have printed since: it names every job alike'))
                self.remember(key if gstate in STARTED else NO_JOB, not running, time.time()); done = True
            elif gstate in STARTED and (key != self.counted or (again and running)):   # a new job, or the same one started anew
                run = time.time()
                try: count(self.serial, status, run)
                except fg.StateBusy: raise                                   # not counted: the next look tries again
                except Exception as e:
                    all_out_of_date(self.serial, f'a job could not be counted ({e.__class__.__name__}: {e})')
                self.remember(key, not running, run); done = True
            elif again: self.remember(NO_JOB, True)                          # prepared anew: another run in whatever state it is seen next, also cancelled
            elif not self.ended and not (running and key == self.counted): self.remember(self.counted, True)   # the job counted is over
            self.seen = (gstate, key)
        if running and key == self.counted and not done and held and held > ((fg.load_state() if state is None else state).get('runs', {}).get(self.serial) or 0):
            self.remember(key, False, held)                                  # not followed for GAP: the entries stand, by its number, but it is not known to be the run that is off the tags (on_printer)
        if gstate in STARTED and key == self.counted: catch_up(self.serial, status, state)
        return done

    def see(self, status, state=None, at=None):
        """One look at the printer's whole status: for the entered amounts (look) while there are any, and for learning.
        state: the state file as read for this look, else read here. at: when the printer last reported (now, when not
        given): GAP or more since the report of the look before is a gap, in which jobs may have come and gone. A state
        file that cannot be written now is said in the log (once) and tried again at the next look: no count is taken as
        done until it is written. A job on the printer that is matched to no slice is said in the log once, with why
        (unmatched): with learning on, by the Recorder, which records nothing of the print then."""
        state, at = fg.load_state() if state is None else state, time.time() if at is None else at
        entered = self.serial in serials(state)
        status = dict(status); note_job(self.serial, status, state)          # first: what is counted below goes by when the job started
        try:
            if entered and not self.entered: self.restart(state)
            self.entered = entered
            if entered: self.look(status, gap=bool(self.followed) and at - self.followed > GAP, state=state, at=at); self.end(status, state, at)
            self.mark_followed(at); self.printing = self.marked(state); self.mark_printing(status.get('gcode_state') in fg.BUSY)   # the look at the guard's start may have marked it since
        except fg.StateBusy as e: self.say(f'following the printer: {e}; tried again at the next look')
        if status.get('gcode_state') in fg.BUSY and job_key(status) != self.told and not self.cfg.get('learn'):
            self.told = job_key(status); why = unmatched(status, state.get('slices', []))
            if why: fg.log(why)
        if self.cfg.get('learn'):
            try: self.recorder.look(status)
            except Exception as e: self.say(f'learning: {e.__class__.__name__}: {e}')   # learning never stops the entered amounts' count

    def end(self, status, state, at):
        """Ends the entries whose spool is gone, as a check does (apply), on a status that has its spools: ended at
        checks alone, an entry outlives the change to another spool of its material and colour whenever no plate is
        sliced while the tray is empty. Only what two looks in a row agree on is ended, as one report may carry a piece of the AMS; and a tray is
        empty when the status says so (the external holder never does)."""
        import guard_learn
        if 'ams' not in status: return
        book, trays, empty = state.get('spools', {}).get(self.serial, {}), fg.trays_of(status)[0], guard_learn.emptied(status)
        by = {t['label']: t for t in trays}
        gone = {l: why for l, e in book.items() if e['at'] <= at for why in [ended(e, by.get(l), l in empty)] if why}
        agreed, self.going = {l: why for l, why in gone.items() if self.going.get(l) == why}, gone
        if agreed or any(l in by and l not in gone and not e.get('loaded') and e['at'] <= at for l, e in book.items()):
            fg.update_state(lambda st: settle(st.get('spools', {}).get(self.serial, {}), trays, empty, agreed, at))

    def restart(self, state):
        """The printer has its first entered amount while followed for learning: as a follower started now would, the
        next sighting is the baseline (enter() has cleared the job counted)."""
        self.counted, self.ended, self.seen = state.get('jobs', {}).get(self.serial), bool(state.get('ended', {}).get(self.serial)), (None, None)

    def wanted(self, state=None):
        """Still to be followed: an entered amount, or learning has a reason (followed()), or a job it is recording."""
        return self.serial in followed(self.cfg, state) or bool(self.cfg.get('learn') and self.recorder.job is not None)

    def at_work(self, now=None):
        """Is a print being followed that the guard must not leave: the printer prints, or the record of its print is not
        closed yet? Not when it has not been heard of for GAP: a printer that was switched off does not hold the guard. The
        state file's mark counts too: this follower may not have heard the printer yet (look_at_printers)."""
        now = time.time() if now is None else now
        last, printing = self.recorder.last, max(self.printing, self.marked())
        return bool(self.is_alive() and ((printing and now - printing < GAP) or (self.recorder.job is not None and last and now - last[0] < GAP)))

    def marked(self, state=None):
        return (fg.load_state() if state is None else state).get('printing', {}).get(self.serial) or 0

    def say(self, text):
        """Logs a failure once per follower and reason: a printer that stays away would otherwise fill the log every minute."""
        if text not in self.said: self.said.add(text); fg.log(text)

    def mark_printing(self, on):
        """Keeps in the state file when a look last saw the printer printing (to the minute), or 0 when it did not."""
        now = time.time()
        if (on and now - self.printing > 60) or (not on and self.printing):
            self.printing = now if on else 0; fg.update_state(lambda st: st.setdefault('printing', {}).__setitem__(self.serial, self.printing))

    def remember(self, key, ended, run=None):
        """Keeps the job counted, and whether it was last seen over, for this follower and the next. run: for a job not
        counted before, what tells this run of it (on_printer)."""
        self.counted, self.ended = key, ended
        fg.update_state(lambda st: (st.setdefault('jobs', {}).__setitem__(self.serial, key), st.setdefault('ended', {}).__setitem__(self.serial, ended),
                                    run and st.setdefault('runs', {}).__setitem__(self.serial, run)))

    def mark_followed(self, at):
        self.followed = at
        if self.followed - self.saved > 60:
            self.saved = self.followed
            fg.update_state(lambda st: st.setdefault('followed', {}).__setitem__(self.serial, self.followed))

    def run(self):
        """Follows the printer on a link of its own, made anew whenever it falls silent. A status is looked at only while
        the printer reports: one with no report in the last SILENT seconds is the printer's status no longer (the Wi-Fi
        gone, the printer at another address), and nor is the one held while this thread stood still that long (the
        computer asleep), whatever arrives on waking. The link is then ended and made again, the address looked up
        afresh, from an empty status; and as only a look renews 'followed', the first status after a silence of GAP or
        more is one after a gap."""
        while not self.stopped.is_set() and self.wanted():
            link = None
            try:
                conf = fg.bs_conf(); ip = fg.printer_ip(self.serial, self.cfg, refresh=self.lost)
                if ip and self.serial in conf.get('access_code', {}):
                    status, lock, heard, opened = {}, threading.Lock(), [], time.time()   # heard: when the first and the latest report came
                    def on_report(d):
                        with lock: fg.merge(status, d); heard[1:] = [time.time()]
                    def on_refused(rc): self.say(f'following the printer: {ip} refused the access code Bambu Studio holds for it')
                    link = fg.printer_link(ip, self.serial, conf['access_code'][self.serial], f'bambu-filament-guard-jobs-{fg.os.getpid()}', on_report, on_refused)
                    passed = opened                                                  # when this loop last came round
                    while not self.stopped.wait(3):
                        now, before = time.time(), passed; passed = now
                        try: state = fg.load_state()                                 # read once a look: who is followed, and what is entered
                        except fg.StateBusy as e:                                    # held elsewhere: that costs this look, not the link, whose
                            self.say(f'following the printer: {e}; tried again at the next look'); continue   # ending leaves a minute and more unseen
                        if not self.wanted(state): self.stopped.set(); break        # no entered amount, and nothing for learning to watch
                        with lock: first, latest = (heard[0], heard[-1]) if heard else (None, None)
                        if first is None:
                            if now - opened > 40: self.lost = True; break            # no report: the address or the access code has changed
                            continue
                        if now - latest > SILENT or now - before > SILENT:
                            self.lost = True; self.say('following the printer: no report for a minute: the link is made anew'); break
                        if now - first < 3: continue                                 # the printer sends its first report in pieces
                        with lock: snap = fg.json.loads(fg.json.dumps(status))
                        if 'gcode_state' not in snap: continue
                        self.lost = False
                        self.see(snap, state, latest)
            except Exception as e:
                self.say(f'following the printer: {e.__class__.__name__}: {e}')
            finally:
                if link: link.loop_stop(); link.disconnect()
            self.stopped.wait(60)
