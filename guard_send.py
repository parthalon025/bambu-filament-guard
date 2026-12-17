"""Apply recommended, in Bambu Studio's "Send print job" dialog: fill(pid, plan, res) sets each filament's tray there to
the one the guard recommends, and reads each one back. It never presses Send or Print, never sends the printer
anything, never changes the project, and touches no filament that is not in the plan.

How, and why so (Bambu Studio 02.09.02: SelectMachine.cpp, AmsMappingPopup.cpp, AmsMappingPopupUpdate.cpp, the same
at .62 and .65):
- A filament's box in the dialog (MaterialItem) and each tray in the list it opens (MappingItem) are wxPanels that draw
  themselves. Each has a window, but no text, no name, and nothing UI Automation can invoke or select. So the guard
  clicks them by posting a button press to the box's or the tray's own window: the pointer does not move, and the
  click cannot land anywhere else (on Send least of all), whatever moves on the screen meanwhile.
- Nothing in them can be read as text (and Bambu Studio's log is encrypted), so the guard reads what they draw: the
  filament's colour on each box, each tray's colour in the list, and the check mark Bambu Studio puts on the tray a
  filament is set to. Which tray in the list is which follows from its layout (a box per AMS, in the order of their
  ids, the trays in slot order) and is taken only where the colours on the screen fit the printer's trays one way only.
- After each pick it opens the list again and reads the check mark: that is the dialog's own setting. A pick that did
  not take is reported as such; one that set another tray is put back to the tray it was on.
The OS is behind Desktop, which the tests replace with a fake of the dialog."""
import collections, contextlib, re, time
import filament_guard as fg

BUILT_FOR = (2, 9)                      # Bambu Studio 02.09: the dialog's code this module was written from
# Sizes and places in Bambu Studio's own units (DIPs: pixels at 100 % scaling), from AmsMappingPopup.cpp.
CELL, CELL_TALL = (67, 52), 86          # a filament's box: 65 x 50 and a 1-DIP border round it; taller with a nozzle line under it
ITEM = (48, 60)                         # a tray in the list (MAPPING_ITEM_REAL_SIZE)
CELL_BAND = (4, 8, 4, 6)                # (x, y, w, h) on a box: its upper band, the filament's colour, clear of its name and the selection ring
ITEM_FILL = (5, 12, 4, 6)               # on a tray: its colour, under the remaining-amount bar, left of the check mark, above the tray's name
ITEM_MARK = (24, 10, 20, 20)            # on a tray: the check mark, a dark corner triangle with a white tick (mapping_item_checked.svg)
GREYS = ('#EEEEEE', '#CECECE')          # a tray that cannot be picked for this filament; a pickable tray of unknown filament
NEAR, SAME, GREY_NEAR, MARK_DIFF = 2.5, 40, 12, 60    # DIPs a size may be off by; colour distances (fg.colour_distance) for "the same"
OPEN_WAIT, CLOSE_WAIT, SETTLE_WAIT, POLL = 3.0, 2.0, 1.5, 0.1    # seconds

Win = collections.namedtuple('Win', 'hwnd parent x y w h')     # a window: its parent's handle and its place, in DIPs


# ---------------------------------------------------------------- the result

def fill(pid, plan, res=None, desk=None):
    """Sets each filament of plan ([{'slot': int, 'tray': 'C1'}]) to its tray in the "Send print job" dialog of the Bambu
    Studio copy with this process id. res is the answer the plan came from (evaluate()): its plate and the printer's
    trays (res['spools'], else the trays of its rows) are what the dialog is checked against; without it nothing is
    done. Returns {'filled': [{'slot', 'tray'}], 'failed': [{'slot', 'tray', 'why'}], 'reason': str}: reason says why
    nothing was tried ('' when it was), why what stopped one filament. A failed filament is left as it was.
    Blocking: a second or two per filament, while the tray list opens, closes and opens again."""
    desk, out = desk or Desktop(), {'filled': [], 'failed': [], 'reason': ''}
    todo, seen = [], set()
    for e in plan or []:                                                 # one tray per filament: the first named
        if e.get('tray') and e['slot'] not in seen: seen.add(e['slot']); todo.append({'slot': e['slot'], 'tray': e['tray']})
    def refuse(reason):
        out['reason'], out['failed'] = reason, [dict(e, why=reason) for e in todo]
        return out
    if not todo: return refuse('there is no recommended tray to set')
    version = fg.studio_version()
    wrong = built_for(version)
    if wrong: return refuse(wrong)
    dialog = desk.send_dialog(pid)
    if not dialog: return refuse('the "Send print job" dialog is not open')
    if not res or not (res.get('plate') or {}).get('filaments'): return refuse("the guard's answer for this plate was not given, so the dialog could not be checked against it")
    trays, complete = trays_known(res)
    cells, why = read_cells(desk, dialog, res['plate']['filaments'])
    if why: return refuse(why)
    for n, e in enumerate(todo):
        now, why = read_cells(desk, dialog, res['plate']['filaments'])
        if why or {s: c.hwnd for s, c in now.items()} != {s: c.hwnd for s, c in cells.items()}:
            for rest in todo[n:]: out['failed'].append(dict(rest, why='the dialog changed while the guard was setting it'))
            break
        why = set_tray(desk, pid, dialog, cells.get(e['slot']), e, trays, complete)
        if why: out['failed'].append(dict(e, why=why))
        else: out['filled'].append(e)
    return out

def summary(result):
    """The result in one sentence, for the card: "Set B2 for filament 1; pick C1 for filament 2 yourself (C1 is greyed
    out in the tray list)." What fill() left alone is to be picked by hand; Send is always pressed by hand."""
    done = [f"set {e['tray']} for filament {e['slot']}" for e in result['filled']]
    left = [f"pick {e['tray']} for filament {e['slot']} yourself" + (f" ({e['why']})" if e.get('why') and e['why'] != result['reason'] else '') for e in result['failed']]
    text = '; '.join(done + left)
    if result['reason']: text = f"Nothing was set: {result['reason']}" + (f'. {text[:1].upper()}{text[1:]}' if text else '')
    return (text[:1].upper() + text[1:] + '.') if text else ''

def built_for(version):
    """'' when this module knows the dialog of that Bambu Studio version (its major and minor, 02.09), else why not."""
    try: major, minor = (int(p) for p in str(version).split('.')[:2])
    except ValueError: return "Bambu Studio's version could not be read, so its dialog could not be trusted to be the one the guard knows"
    if (major, minor) != BUILT_FOR:
        return f"the guard knows the dialog of Bambu Studio {BUILT_FOR[0]}.{BUILT_FOR[1]}, not of {major}.{minor} ({version})"
    return ''

def trays_known(res):
    """({label: tray}, complete) of the printer the answer is for: res['spools'] has every loaded tray (complete: a tray
    it does not name is empty); else the rows' trays, which may leave some out."""
    if res.get('spools'): return {t['label']: t for t in res['spools']}, True
    return {t['label']: t for r in res.get('rows', []) for t in r.get('trays', [])}, False


# ---------------------------------------------------------------- one filament

def set_tray(desk, pid, dialog, cell, entry, trays, complete):
    """Sets one filament's tray; None when the check mark then sits on it, else why not. The filament is left on the
    tray it was on whenever the guard cannot confirm it moved to the one asked for."""
    slot, label = entry['slot'], entry['tray']
    if cell is None: return f'filament {slot} is not on the plate in the dialog'
    if label.startswith('Ext'): return 'the guard sets AMS trays only'
    tray = trays.get(label)
    if tray is None: return f'{label} is not among the printer\'s loaded trays'
    lst, why = open_list(desk, pid, dialog, cell, trays, complete)
    if why: return why
    before = lst.marked()
    if before is None or before == '?':
        close_list(desk, lst.popup)
        return f'the guard cannot see which tray filament {slot} is on now, so it could not put it back'
    if before == label:
        close_list(desk, lst.popup)
        return None
    item = lst.items.get(label)
    if item is None:
        close_list(desk, lst.popup)
        return f'the guard cannot tell {label} apart from the other trays in the tray list'
    if not lst.offered(label, tray):
        close_list(desk, lst.popup)
        return f'{label} is greyed out in the tray list: Bambu Studio does not offer it for this filament'
    if not desk.click(item.hwnd):
        close_list(desk, lst.popup)
        return 'the tray list closed before the guard could pick from it'
    if not until(desk, lambda: not desk.visible(lst.popup), CLOSE_WAIT): close_list(desk, lst.popup)
    now, why = read_mark(desk, pid, dialog, cell, trays, complete)
    if why: return f'the guard could not read back what it set ({why}): check that filament {slot} shows {label}'
    if now == label: return None
    if now == before: return f'the pick did not take: filament {slot} is still on {before}'
    back = put_back(desk, pid, dialog, cell, before, trays, complete)
    now = now if now != '?' else 'a tray the guard cannot name'
    return f'Bambu Studio set {now} instead' + (f', and the guard put it back on {before}' if back else f', and the guard could not put it back on {before}: check it')

def put_back(desk, pid, dialog, cell, label, trays, complete):
    """Picks the tray a filament was on before; True when the check mark is there again."""
    lst, why = open_list(desk, pid, dialog, cell, trays, complete)
    if why: return False
    item = lst.items.get(label)
    if item is None or not desk.click(item.hwnd):
        close_list(desk, lst.popup); return False
    if not until(desk, lambda: not desk.visible(lst.popup), CLOSE_WAIT): close_list(desk, lst.popup)
    now, why = read_mark(desk, pid, dialog, cell, trays, complete)
    return not why and now == label

def read_mark(desk, pid, dialog, cell, trays, complete):
    """(label, why): the tray the dialog has the filament on now, read from the check mark in its tray list, which is
    opened for it and closed again without a pick. '?' for a tray the guard cannot name."""
    lst, why = open_list(desk, pid, dialog, cell, trays, complete)
    if why: return None, why
    now = lst.marked()
    close_list(desk, lst.popup)
    return (now, None) if now else (None, 'no tray in the list has the check mark')


# ---------------------------------------------------------------- the dialog's filament boxes

def read_cells(desk, dialog, filaments):
    """({slot: Win}, why) of the dialog's filament boxes: in the order Bambu Studio makes them, the plate's filaments by
    slot (on an H2D without the Track Switch, the left nozzle's in their own group, left of the right's), each showing
    that filament's colour. Any box that does not fit, and there is no answer: another plate, most likely."""
    wins = desk.children(dialog)
    boxes = [w for w in wins if abs(w.w - CELL[0]) <= NEAR and (abs(w.h - CELL[1]) <= NEAR or w.h >= CELL_TALL - NEAR)]
    groups = sorted(grouped(boxes).values(), key=lambda g: min(w.x for w in g))
    fils = sorted(filaments, key=lambda f: f['slot'])
    if len(groups) == 1: expected = [fils]
    elif len(groups) == 2: expected = [[f for f in fils if f.get('nozzle') == 'left'], [f for f in fils if f.get('nozzle') != 'left']]
    else: return {}, 'the filament boxes could not be found in the dialog'
    cells = {}
    for group, want in zip(groups, expected):
        group = reading_order(group)
        if len(group) != len(want): return {}, "the dialog's filaments are not the plate's the guard checked (is another plate chosen there?)"
        for w, f in zip(group, want):
            if fg.colour_distance(average(desk.pixels(w.hwnd, CELL_BAND)), f['colour']) > SAME:
                return {}, "the dialog's filaments are not the plate's the guard checked (is another plate chosen there?)"
            cells[f['slot']] = w
    return cells, None


# ---------------------------------------------------------------- the tray list

class TrayList:
    """The tray list as read: its window, {label: Win} of the trays the guard could name, and of every tray its colour
    and whether it has the check mark."""
    def __init__(self, popup):
        self.popup, self.items, self.colour, self.mark, self.names, self.error = popup, {}, {}, {}, {}, None

    def marked(self):
        """The tray with the check mark: its label, '?' when the guard cannot name it or more than one has it, None when none."""
        on = [h for h, m in self.mark.items() if m]
        if len(on) != 1: return '?' if on else None
        return self.names.get(on[0], '?')

    def offered(self, label, tray):
        """Whether the list offers this tray: it shows the tray's own colour, not the grey of one that cannot be picked."""
        return fg.colour_distance(self.colour[self.items[label].hwnd], tray['colour']) <= SAME

    def key(self):
        return sorted(self.names.items()), sorted(self.mark.items()), sorted(self.colour.items())

def tray_lists(desk, pid, dialog):
    """The handles of the dialog's tray lists that are open: its windows of their own that hold trays."""
    return [h for h in desk.popups(pid, dialog) if any(near(w, ITEM) for w in desk.children(h))]

def open_list(desk, pid, dialog, cell, trays, complete):
    """(TrayList, why): opens the filament's tray list (a click on its box) and reads it, once it reads the same twice in
    a row: the list draws itself after it shows. A list left open from before is closed first, as a click elsewhere would."""
    for h in tray_lists(desk, pid, dialog): close_list(desk, h)
    if not desk.click(cell.hwnd): return None, 'the dialog changed while the guard was setting it'
    popup = until(desk, lambda: next(iter(tray_lists(desk, pid, dialog)), None), OPEN_WAIT)
    if not popup: return None, 'the tray list did not open (Bambu Studio may still be reading the printer)'
    last, end = None, desk.clock() + SETTLE_WAIT
    while True:
        lst = read_list(desk, popup, trays, complete)
        if lst.error is None and last is not None and lst.key() == last.key(): return lst, None
        if desk.clock() >= end:
            close_list(desk, popup)
            return None, lst.error or 'the tray list did not settle'
        last = lst if lst.error is None else None
        desk.wait(POLL)

def close_list(desk, popup):
    """Closes a tray list without a pick, as a click outside it does (the list closes when it loses activation)."""
    if desk.visible(popup):
        desk.dismiss(popup)
        until(desk, lambda: not desk.visible(popup), CLOSE_WAIT)

def read_list(desk, popup, trays, complete):
    """Reads the open tray list: every tray's colour and check mark, and the label of each tray the guard can name.

    Bambu Studio makes a box (MappingContainer) per AMS, holding its trays in slot order, on the left nozzle's side or
    the right's (the right's alone where the printer has one nozzle or the Track Switch): in each, the 4-tray AMS units
    one under the other in the order of their ids, then the 1-tray AMS HT units, three to a row. The external spools
    stand on their own and are not named. The AMS units the printer reports are fitted into these boxes in that order;
    a box may be an AMS the guard knows no tray of (all its trays empty). Each fitting is tried against the colours on
    the screen: a tray shows its own colour, or grey where it cannot be picked. A tray gets a label only when every
    fitting that agrees with the screen gives it the same one."""
    lst, wins = TrayList(popup), desk.children(popup)
    places = {w.hwnd: w for w in wins}
    seen = [w for w in wins if near(w, ITEM)]
    for w in seen:
        lst.colour[w.hwnd] = average(desk.pixels(w.hwnd, ITEM_FILL))
        lst.mark[w.hwnd] = has_mark(desk.pixels(w.hwnd, ITEM_MARK), lst.colour[w.hwnd])
    kids = grouped(wins)
    boxes = [(places.get(p), reading_order(g, rows=False)) for p, g in grouped(seen).items() if all(near(k, ITEM) for k in kids.get(p, []))]
    if not boxes or any(b is None for b, _ in boxes): lst.error = 'the tray list could not be read'; return lst
    sides = sorted({b.parent for b, _ in boxes}, key=lambda p: places[p].x if p in places else 0)
    if len(sides) > 2: lst.error = 'the tray list could not be read'; return lst
    units = ams_units(trays)
    for side_no, side in enumerate(sides):
        here = [u for u in units if len(sides) == 1 or (u['side'] == 'left') == (side_no == 0)]
        for size in (4, 1):
            column = sorted([(b, items) for b, items in boxes if b.parent == side and len(items) == size], key=lambda bi: (round(bi[0].y), bi[0].x))
            fits = fittings(column, [u for u in here if u['size'] == size], lst.colour, trays, complete)
            if not fits:
                lst.error = "the tray list does not show the printer's trays as the guard reads them"; return lst
            for b, items in column:
                for s, w in enumerate(items):
                    names = {f.get(b.hwnd) for f in fits}
                    if len(names) == 1 and None not in names: lst.names[w.hwnd] = tray_label(names.pop(), s, size)
    lst.items = {label: places[h] for h, label in lst.names.items()}
    return lst

def ams_units(trays):
    """[{'name', 'size', 'side'}] of the AMS units the printer's trays are in, in Bambu Studio's order: A..D (4 trays),
    then HT-A.. (1). side: the nozzle the unit feeds, 'left' or else 'right'."""
    units = {}
    for label, t in trays.items():
        m = re.fullmatch(r'([A-H])([1-4])', label) or re.fullmatch(r'(HT-[A-H])()', label)
        if not m: continue
        u = units.setdefault(m.group(1), {'name': m.group(1), 'size': 4 if m.group(2) else 1, 'side': 'right'})
        if t.get('nozzle') == 'left': u['side'] = 'left'
    return sorted(units.values(), key=lambda u: (-u['size'], u['name']))

def tray_label(unit, slot, size):
    return f'{unit}{slot + 1}' if size == 4 else unit

def fittings(column, units, colours, trays, complete):
    """Every way the units fit into the boxes, in order (some boxes being units the guard knows no tray of) that agrees
    with the colours on the screen: [{box handle: unit name}]."""
    import itertools
    out = []
    for chosen in itertools.combinations(range(len(column)), len(units)):
        named = {column[i][0].hwnd: u['name'] for i, u in zip(chosen, units)}
        if all(fits_box(items, named.get(b.hwnd), len(items), colours, trays, complete) for b, items in column): out.append(named)
    return out

def fits_box(items, unit, size, colours, trays, complete):
    """Whether a box's trays show what that unit's trays would: each its own colour or grey. A unit the guard knows no
    tray of shows grey throughout, when the guard has all the printer's trays; anything, when it may not."""
    for s, w in enumerate(items):
        tray = trays.get(tray_label(unit, s, size)) if unit else None
        colour = colours[w.hwnd]
        grey = any(fg.colour_distance(colour, g) <= GREY_NEAR for g in GREYS)
        if tray: ok = grey or fg.colour_distance(colour, tray['colour']) <= SAME
        else: ok = grey or not complete
        if not ok: return False
    return True

def has_mark(px, colour):
    """Whether a tray's check-mark corner shows the mark: in its upper right triangle, pixels unlike the tray's colour
    (the dark triangle, or on a dark tray its white tick). Nothing else is drawn there."""
    if not px or not px[0]: return False
    h, w, hits, total = len(px), len(px[0]), 0, 0
    for i, row in enumerate(px):
        for j, p in enumerate(row):
            if (j + 0.5) / w > (i + 0.5) / h + 0.1:
                total += 1; hits += fg.colour_distance(hex_of(p), colour) > MARK_DIFF
    return total > 0 and hits >= max(2, 0.03 * total)


# ---------------------------------------------------------------- small helpers

def until(desk, test, seconds):
    """test()'s first true answer within the seconds given, asked every POLL; its last answer when none came."""
    end = desk.clock() + seconds
    while True:
        got = test()
        if got or desk.clock() >= end: return got
        desk.wait(POLL)

def near(w, size):
    return abs(w.w - size[0]) <= NEAR and abs(w.h - size[1]) <= NEAR

def grouped(wins):
    out = {}
    for w in wins: out.setdefault(w.parent, []).append(w)
    return out

def reading_order(wins, rows=True):
    """Windows as a grid is read: row by row from the top, each from the left (rows=False: from the left only)."""
    if not rows: return sorted(wins, key=lambda w: w.x)
    out, row = [], []
    for w in sorted(wins, key=lambda w: (w.y, w.x)):
        if row and abs(w.y - row[0].y) > NEAR * 2: out += sorted(row, key=lambda w: w.x); row = []
        row.append(w)
    return out + sorted(row, key=lambda w: w.x)

def hex_of(p):
    return '#%02X%02X%02X' % tuple(p)

def average(px):
    flat = [p for row in px for p in row]
    return hex_of([round(sum(p[i] for p in flat) / len(flat)) for i in range(3)]) if flat else '#000000'


# ---------------------------------------------------------------- Windows

class Desktop:
    """What fill() does to and reads from Windows, and nothing else: Bambu Studio's windows and where they are, the
    pixels on the screen, and button presses posted to one window. Places are in DIPs: pixels at 100 % scaling of the
    screen the window is on."""
    def __init__(self):
        import ctypes, ctypes.wintypes as wt
        self.ct, self.wt, H = ctypes, wt, ctypes.c_void_p
        u, g = self.u32, self.g32 = ctypes.WinDLL('user32', use_last_error=True), ctypes.WinDLL('gdi32')     # its own copies: argtypes set here reach no other module
        self.enum = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
        for name, res, args in (('GetDC', H, (wt.HWND,)), ('ReleaseDC', ctypes.c_int, (wt.HWND, H)), ('GetWindowRect', wt.BOOL, (wt.HWND, ctypes.POINTER(wt.RECT))),
                                ('GetClientRect', wt.BOOL, (wt.HWND, ctypes.POINTER(wt.RECT))), ('GetAncestor', wt.HWND, (wt.HWND, wt.UINT)),
                                ('GetWindow', wt.HWND, (wt.HWND, wt.UINT)), ('IsWindow', wt.BOOL, (wt.HWND,)), ('IsWindowVisible', wt.BOOL, (wt.HWND,)),
                                ('GetWindowThreadProcessId', wt.DWORD, (wt.HWND, ctypes.POINTER(wt.DWORD))), ('PostMessageW', wt.BOOL, (wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)),
                                ('EnumChildWindows', wt.BOOL, (wt.HWND, self.enum, wt.LPARAM)), ('EnumWindows', wt.BOOL, (self.enum, wt.LPARAM))):
            f = getattr(u, name); f.restype, f.argtypes = res, args
        for name, res, args in (('CreateCompatibleDC', H, (H,)), ('CreateCompatibleBitmap', H, (H, ctypes.c_int, ctypes.c_int)), ('SelectObject', H, (H, H)),
                                ('BitBlt', wt.BOOL, (H, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, H, ctypes.c_int, ctypes.c_int, wt.DWORD)),
                                ('GetDIBits', ctypes.c_int, (H, H, wt.UINT, wt.UINT, H, H, wt.UINT)), ('DeleteObject', wt.BOOL, (H,)), ('DeleteDC', wt.BOOL, (H,))):
            f = getattr(g, name); f.restype, f.argtypes = res, args
        self.dpi_of = getattr(u, 'GetDpiForWindow', None)                       # Windows 10 1607 and later
        if self.dpi_of: self.dpi_of.restype, self.dpi_of.argtypes = wt.UINT, (wt.HWND,)
        self.dpi_mode = getattr(u, 'SetThreadDpiAwarenessContext', None)
        if self.dpi_mode: self.dpi_mode.restype, self.dpi_mode.argtypes = H, (H,)

    @contextlib.contextmanager
    def physical(self):
        """Screen places in real pixels while inside: this thread per-monitor aware, whatever the process is."""
        old = self.dpi_mode(self.ct.c_void_p(-4)) if self.dpi_mode else None          # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
        try: yield
        finally:
            if old: self.dpi_mode(old)

    def scale(self, hwnd):
        return (self.dpi_of(hwnd) or 96) / 96.0 if self.dpi_of else 1.0

    def rect(self, hwnd):
        r = self.wt.RECT(); self.u32.GetWindowRect(hwnd, self.ct.byref(r)); return r

    def place(self, hwnd):
        r, s = self.rect(hwnd), self.scale(hwnd)
        return Win(hwnd, self.u32.GetAncestor(hwnd, 1) or 0, r.left / s, r.top / s, (r.right - r.left) / s, (r.bottom - r.top) / s)      # GA_PARENT

    def send_dialog(self, pid):
        """The handle of the "Send print job" dialog of that Bambu Studio copy, or None."""
        import guard_ui
        return next((h for h, p in guard_ui.send_dialogs().items() if p == pid), None)

    def children(self, hwnd):
        """[Win] of every visible window inside this one, at any depth."""
        found = []
        def each(h, _):
            if self.u32.IsWindowVisible(h): found.append(h)
            return True
        callback = self.enum(each)
        with self.physical():
            self.u32.EnumChildWindows(hwnd, callback, 0)
            return [self.place(h) for h in found]

    def popups(self, pid, owner):
        """The handles of the visible windows of their own that process pid shows for the window owner."""
        found = []
        def each(h, _):
            p = self.wt.DWORD(); self.u32.GetWindowThreadProcessId(h, self.ct.byref(p))
            if p.value == pid and self.u32.IsWindowVisible(h) and self.u32.GetWindow(h, 4) == owner: found.append(h)    # GW_OWNER
            return True
        self.u32.EnumWindows(self.enum(each), 0)
        return found

    def pixels(self, hwnd, box):
        """The pixels on the screen in box (x, y, w, h: DIPs from the window's top left corner), as rows of (r, g, b)."""
        with self.physical():
            r, s = self.rect(hwnd), self.scale(hwnd)
            x, y, w, h = r.left + round(box[0] * s), r.top + round(box[1] * s), max(1, round(box[2] * s)), max(1, round(box[3] * s))
            screen = self.u32.GetDC(None); mem = self.g32.CreateCompatibleDC(screen); bmp = self.g32.CreateCompatibleBitmap(screen, w, h)
            old = self.g32.SelectObject(mem, bmp)
            try:
                self.g32.BitBlt(mem, 0, 0, w, h, screen, x, y, 0x00CC0020)                          # SRCCOPY
                info = (self.ct.c_int32 * 16)(40, w, -h, 1 | (32 << 16))                          # BITMAPINFO: top-down, 32 bits a pixel, room for a colour table
                buf = (self.ct.c_ubyte * (w * h * 4))()
                self.g32.SelectObject(mem, old)
                self.g32.GetDIBits(mem, bmp, 0, h, self.ct.cast(buf, self.ct.c_void_p), self.ct.cast(info, self.ct.c_void_p), 0)
            finally:
                self.g32.DeleteObject(bmp); self.g32.DeleteDC(mem); self.u32.ReleaseDC(None, screen)
            return [[(buf[i + 2], buf[i + 1], buf[i]) for i in range(row * w * 4, (row + 1) * w * 4, 4)] for row in range(h)]

    def click(self, hwnd):
        """Posts a left button press and release to the middle of this window, and to no other: the pointer stays where it
        is. False when the window is gone."""
        if not self.u32.IsWindow(hwnd): return False
        r = self.wt.RECT()
        with self.physical(): self.u32.GetClientRect(hwnd, self.ct.byref(r))       # in the window's own pixels, as it reads the press
        at = ((r.bottom // 2) << 16) | (r.right // 2)
        return bool(self.u32.PostMessageW(hwnd, 0x0201, 0x0001, at) and self.u32.PostMessageW(hwnd, 0x0202, 0, at))   # WM_LBUTTONDOWN (MK_LBUTTON), WM_LBUTTONUP

    def dismiss(self, hwnd):
        """Tells a popup it has lost activation (WM_ACTIVATE, WA_INACTIVE): a wxPopupTransientWindow closes on that, as on
        a click outside it, without a pick."""
        return bool(self.u32.PostMessageW(hwnd, 0x0006, 0, 0))

    def visible(self, hwnd):
        return bool(self.u32.IsWindow(hwnd) and self.u32.IsWindowVisible(hwnd))

    def clock(self): return time.monotonic()
    def wait(self, seconds): time.sleep(seconds)


# ---------------------------------------------------------------- the command line

def look(desk=None):
    """What the guard reads in an open "Send print job" dialog, as lines, and nothing else: it clicks nothing. With a
    tray list open (opened by hand), what it reads there too. For trying the guard on a new Bambu Studio by eye."""
    import guard_ui
    desk, lines = desk or Desktop(), []
    version = fg.studio_version()
    lines.append(f"Bambu Studio {version or '(version not read)'}: " + (built_for(version) or 'a version the guard knows'))
    dialogs = guard_ui.send_dialogs()
    if not dialogs: return lines + ['The "Send print job" dialog is not open.']
    dialog, pid = next(iter(dialogs.items()))
    plate = fg.plate_at(fg.newest_gcode(pid) or '')
    fils = plate['filaments'] if plate else []
    lines.append(f'Dialog {dialog} of process {pid}; the newest slice: ' + (', '.join(f"filament {f['slot']} {f['colour']} {f['type']} ({f.get('nozzle') or 'either'} nozzle)" for f in fils) or 'none'))
    cells, why = read_cells(desk, dialog, fils)
    for w in reading_order([w for w in desk.children(dialog) if abs(w.w - CELL[0]) <= NEAR and (abs(w.h - CELL[1]) <= NEAR or w.h >= CELL_TALL - NEAR)]):
        lines.append(f'  box {w.hwnd} at ({w.x:.0f}, {w.y:.0f}), {w.w:.0f} x {w.h:.0f}: shows {average(desk.pixels(w.hwnd, CELL_BAND))}')
    lines.append(f"The boxes are filaments {', '.join(str(s) for s in cells)}." if cells else f'The boxes do not fit the newest slice: {why}.')
    for popup in tray_lists(desk, pid, dialog):
        lst = read_list(desk, popup, {}, False)
        lines.append(f'Tray list {popup} is open' + (f' ({lst.error})' if lst.error else '') + ':')
        for w in reading_order([w for w in desk.children(popup) if near(w, ITEM)]):
            lines.append(f"  tray {w.hwnd} at ({w.x:.0f}, {w.y:.0f}): shows {lst.colour.get(w.hwnd)}{', has the check mark' if lst.mark.get(w.hwnd) else ''}")
    return lines

def main(argv):
    """guard_send.py: what the guard reads in the open dialog (look). guard_send.py 1=C1 2=B2: sets those trays there,
    after checking the newest slice against the printer as the guard does."""
    if not argv:
        print('\n'.join(look())); return 0
    import guard_ui
    plan = [{'slot': int(a.split('=')[0]), 'tray': a.split('=')[1].strip().upper()} for a in argv]
    dialogs = guard_ui.send_dialogs()
    if not dialogs: print('The "Send print job" dialog is not open.'); return 1
    pid = next(iter(dialogs.values()))
    plate = fg.plate_at(fg.newest_gcode(pid) or '')
    if not plate: print('No sliced plate of that Bambu Studio was found.'); return 1
    res = fg.evaluate(plate, fg.load_config())
    if res['error']: print(f"The plate could not be checked: {res['error']}."); return 1
    result = fill(pid, plan, res)
    print(summary(result))
    return 0 if not result['failed'] else 1

if __name__ == '__main__':
    import sys
    sys.exit(main(sys.argv[1:]))
