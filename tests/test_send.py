"""Apply recommended (guard_send): the trays of a plan set in Bambu Studio's "Send print job" dialog, against a fake of
that dialog and of the tray list a filament's box opens, made as Bambu Studio 02.09.02 makes them."""
import time

import pytest

import filament_guard as fg
import guard_send as gs

PID, DIALOG, SEND, POPUP = 4242, 100, 101, 300
WHITE, BLACK, RED = '#FFFFFF', '#101010', '#C12E1F'
TICK = {(10, 5), (11, 6), (12, 7), (13, 8), (14, 7), (15, 6), (16, 5), (17, 4), (18, 3), (13, 7), (14, 6), (15, 5)}   # the check mark's white tick, in its 20 x 20 box


class Studio:
    """The dialog and its tray list as the desktop shows them to the guard (SelectMachine.cpp, AmsMappingPopup.cpp,
    AmsMappingPopupUpdate.cpp): windows and their places in DIPs, the colours they draw, what a posted click does.

    filaments: [(slot, colour, type, nozzle)]. trays: {label: (colour, type)}. units: the AMS units in the list, by side
    ({'left': [...], 'right': ['A', 'B']}): a unit may hold no tray the guard knows of. sides: two filament groups and
    two halves of the list, as on an H2D without the Track Switch; one of each otherwise. mapping: {slot: tray}."""
    def __init__(self, filaments, trays, units, mapping, sides=False):
        self.filaments, self.trays, self.units, self.mapping, self.sides = filaments, trays, units, dict(mapping), sides
        self.open, self.opens, self.listed, self.current, self.gen, self.t = True, True, False, None, 0, 0.0
        self.misroute, self.ignore_picks, self.clicks, self.dismissed, self.forbidden = {}, False, [], [], []

    # -- the dialog's windows
    def cells(self):
        """{hwnd: (Win, slot)}: Bambu Studio's filament boxes, in slot order; on two sides, the left nozzle's in a group of their own."""
        out, groups = {}, ([[f for f in self.filaments if f[3] == 'left'], [f for f in self.filaments if f[3] != 'left']] if self.sides else [self.filaments])
        for g, (group, panel) in enumerate(zip(groups, (111, 112) if self.sides else (110,))):
            for i, f in enumerate(sorted(group)):
                out[200 + f[0]] = (gs.Win(200 + f[0], panel, 125 + g * 300 + (i % 4) * 74, 305 + (i // 4) * 62, 67, 52), f[0])
        return out

    def items(self):
        """{hwnd: (Win, label, side)} of the open tray list: a box per AMS, 4-tray units one under the other, then the
        AMS HT three to a row; new windows each time the list opens, as Bambu Studio makes them anew."""
        out, boxes = {}, []
        for side, panel, px in (('left', 310, 150), ('right', 320, 420)):
            units = self.units.get(side, [])
            four, one = [u for u in units if len(u) == 1], [u for u in units if len(u) > 1]
            for k, u in enumerate(four): boxes.append((side, panel, u, px, 400 + k * 70, 4))
            for k, u in enumerate(one): boxes.append((side, panel, u, px + (k % 3) * 60, 400 + len(four) * 70 + (k // 3) * 70, 1))
        for n, (side, panel, u, x, y, size) in enumerate(boxes):
            box = 1000 * self.gen + 400 + n
            out[box] = (gs.Win(box, panel, x, y, 6 + size * 54, 62), None, side)
            for s in range(size):
                h = 1000 * self.gen + 500 + n * 4 + s
                out[h] = (gs.Win(h, box, x + 6 + s * 54, y + 1, 48, 60), f'{u}{s + 1}' if size == 4 else u, side)
        out[390] = (gs.Win(390, 320, 426, 700, 48, 60), 'Ext', 'right')         # the external spool: a tray of the side's own, in no box
        return out

    def children(self, hwnd):
        if hwnd == DIALOG:
            panels = [gs.Win(111, DIALOG, 120, 300, 300, 140), gs.Win(112, DIALOG, 420, 300, 300, 140)] if self.sides else [gs.Win(110, DIALOG, 120, 300, 600, 140)]
            wins = panels + [w for w, _ in self.cells().values()] + [gs.Win(SEND, DIALOG, 600, 700, 120, 32), gs.Win(102, DIALOG, 120, 260, 67, 20)]
        elif hwnd == POPUP and self.listed:
            wins = [gs.Win(301, POPUP, 130, 360, 600, 30), gs.Win(302, POPUP, 130, 390, 600, 400), gs.Win(310, 302, 150, 400, 250, 380),
                    gs.Win(320, 302, 420, 400, 250, 380), gs.Win(321, 320, 420, 380, 80, 20)] + [w for w, _, _ in self.items().values()]
        else: wins = []
        return wins[::-1]                                                   # not in the order they were made: the guard must not need it

    def popups(self, pid, owner):
        return [POPUP] if self.listed and pid == PID and owner == DIALOG else []

    def send_dialog(self, pid):
        return DIALOG if self.open and pid == PID else None

    # -- what they draw
    def filament(self, slot):
        return next(f for f in self.filaments if f[0] == slot)

    def offered(self, label, side):
        """Whether the list offers a tray for the filament it was opened for: loaded, of its type, and on its nozzle's side."""
        fil = self.filament(self.current)
        if label not in self.trays or self.trays[label][1] != fil[2]: return False
        return not self.sides or side == ('left' if fil[3] == 'left' else 'right')

    def colour_at(self, hwnd, x, y):
        cells, items = self.cells(), (self.items() if self.listed else {})
        if hwnd in cells: return self.filament(cells[hwnd][1])[1] if y < 21 else '#EEEEEE'
        if hwnd in items and items[hwnd][1]:
            _, label, side = items[hwnd]
            colour = self.trays[label][0] if self.offered(label, side) else '#EEEEEE'
            bx, by = x - 24, y - 10
            if self.mapping.get(self.current) == label and 0 <= bx < 20 and 0 <= by < 20:
                if (bx, by) in TICK: return WHITE
                if bx > by: return '#1F1F1F'
            return colour
        return WHITE

    def pixels(self, hwnd, box):
        x, y, w, h = box
        return [[tuple(int(self.colour_at(hwnd, x + j, y + i)[k:k + 2], 16) for k in (1, 3, 5)) for j in range(w)] for i in range(h)]

    # -- what a click does
    def click(self, hwnd):
        self.clicks.append(hwnd)
        cells, items = self.cells(), (self.items() if self.listed else {})
        if hwnd in cells:
            if self.opens and not self.listed: self.current, self.gen, self.listed = cells[hwnd][1], self.gen + 1, True
        elif hwnd in items and items[hwnd][1]:
            _, label, side = items[hwnd]
            if self.offered(label, side):
                if not self.ignore_picks: self.mapping[self.current] = self.misroute.pop(label, label)
                self.listed = False
        else: self.forbidden.append(hwnd)
        return True

    def dismiss(self, hwnd):
        if hwnd == POPUP: self.listed = False; self.dismissed.append(hwnd)
        else: self.forbidden.append(hwnd)
        return True

    def visible(self, hwnd): return self.listed if hwnd == POPUP else True
    def clock(self): return self.t
    def wait(self, seconds): self.t += seconds


FILAMENTS = [(1, WHITE, 'PLA', 'right'), (2, BLACK, 'PETG', 'right')]
TRAYS = {'A1': (WHITE, 'PLA'), 'A2': (BLACK, 'PETG'), 'B1': (WHITE, 'PLA'), 'B2': (WHITE, 'PLA'), 'C1': (WHITE, 'PLA'), 'C3': (BLACK, 'PETG'), 'HT-A': (RED, 'PLA')}

def answer(filaments=FILAMENTS, trays=TRAYS, nozzles=None, complete=True):
    """The answer the plan came from, as evaluate() gives it: the plate, and the printer's trays (res['spools'])."""
    spools = [{'label': l, 'colour': c, 'type': t, 'nozzle': (nozzles or {}).get(l.rstrip('1234'))} for l, (c, t) in trays.items()]
    res = {'plate': {'printer_model': 'Bambu Lab H2D', 'filaments': [{'slot': s, 'colour': c, 'type': t, 'nozzle': n, 'grams': 20.0} for s, c, t, n in filaments]},
           'rows': [{'trays': [t for t in spools if t['type'] == f[2]]} for f in filaments]}
    if complete: res['spools'] = spools
    return res

@pytest.fixture
def studio(monkeypatch):
    monkeypatch.setattr(fg, 'studio_version', lambda: '02.09.02.62')
    return Studio(FILAMENTS, TRAYS, {'right': ['A', 'B', 'C', 'HT-A']}, {1: 'B2', 2: 'A2'})

def only_its_own(studio):
    """What the guard pressed: filament boxes and trays of the list, and nothing else of the dialog (Send least of all)."""
    assert studio.forbidden == [] and SEND not in studio.clicks


def test_each_tray_is_set_and_read_back_from_the_check_mark(studio):
    # C1 is as white as B2, and C3 as black as A2: the box's colours cannot tell them apart, the check mark can.
    result = gs.fill(PID, [{'slot': 1, 'tray': 'C1'}, {'slot': 2, 'tray': 'C3'}], answer(), desk=studio)
    assert result == {'filled': [{'slot': 1, 'tray': 'C1'}, {'slot': 2, 'tray': 'C3'}], 'failed': [], 'reason': ''}
    assert studio.mapping == {1: 'C1', 2: 'C3'} and not studio.listed
    assert gs.summary(result) == 'Set C1 for filament 1; set C3 for filament 2.'
    only_its_own(studio)

def test_a_tray_the_list_does_not_offer_is_left_to_pick_by_hand(studio):
    # A1 holds PLA: for the PETG of filament 2 Bambu Studio greys it out. Filament 1 is still set; filament 2 stays on A2.
    result = gs.fill(PID, [{'slot': 1, 'tray': 'C1'}, {'slot': 2, 'tray': 'A1'}], answer(), desk=studio)
    assert result['filled'] == [{'slot': 1, 'tray': 'C1'}] and result['reason'] == ''
    assert [(e['slot'], e['tray']) for e in result['failed']] == [(2, 'A1')] and 'greyed out' in result['failed'][0]['why']
    assert studio.mapping == {1: 'C1', 2: 'A2'} and not studio.listed
    assert gs.summary(result).startswith('Set C1 for filament 1; pick A1 for filament 2 yourself (A1 is greyed out in the tray list')
    only_its_own(studio)

def test_nothing_is_done_when_the_dialog_is_not_open(studio):
    studio.open = False
    result = gs.fill(PID, [{'slot': 1, 'tray': 'C1'}], answer(), desk=studio)
    assert result == {'filled': [], 'failed': [{'slot': 1, 'tray': 'C1', 'why': 'the "Send print job" dialog is not open'}], 'reason': 'the "Send print job" dialog is not open'}
    assert studio.clicks == [] and studio.mapping == {1: 'B2', 2: 'A2'}
    assert gs.summary(result) == 'Nothing was set: the "Send print job" dialog is not open. Pick C1 for filament 1 yourself.'

@pytest.mark.parametrize('version', ['02.10.00.50', '01.09.07.52', '03.09.00.10', '', 'unknown'])
def test_a_bambu_studio_it_was_not_built_for_is_refused(studio, monkeypatch, version):
    monkeypatch.setattr(fg, 'studio_version', lambda: version)
    result = gs.fill(PID, [{'slot': 1, 'tray': 'C1'}], answer(), desk=studio)
    assert result['filled'] == [] and result['reason'] and result['failed'][0]['why'] == result['reason']
    assert studio.clicks == [] and studio.mapping == {1: 'B2', 2: 'A2'}

@pytest.mark.parametrize('version', ['02.09.02.62', '02.09.02.65', '2.9.0.1'])
def test_the_versions_it_was_built_for(version):
    assert gs.built_for(version) == ''

def test_a_pick_that_set_another_tray_is_put_back(studio):
    studio.misroute = {'C1': 'B1'}                  # the read-back sees B1 where C1 was picked
    result = gs.fill(PID, [{'slot': 1, 'tray': 'C1'}], answer(), desk=studio)
    assert result['filled'] == [] and result['failed'][0]['why'] == 'Bambu Studio set B1 instead, and the guard put it back on B2'
    assert studio.mapping == {1: 'B2', 2: 'A2'} and not studio.listed
    only_its_own(studio)

def test_a_pick_that_did_not_take_is_reported(studio):
    studio.ignore_picks = True
    result = gs.fill(PID, [{'slot': 1, 'tray': 'C1'}], answer(), desk=studio)
    assert result['failed'][0]['why'] == 'the pick did not take: filament 1 is still on B2'
    assert studio.mapping == {1: 'B2', 2: 'A2'} and not studio.listed

def test_a_tray_already_set_needs_no_pick(studio):
    result = gs.fill(PID, [{'slot': 1, 'tray': 'B2'}], answer(), desk=studio)
    assert result['filled'] == [{'slot': 1, 'tray': 'B2'}]
    assert studio.clicks == [201] and studio.dismissed == [POPUP]       # the box opened the list, which closed again unpicked

def test_another_plate_in_the_dialog_is_not_touched(studio):
    res = answer(filaments=[(1, RED, 'PLA', 'right'), (2, BLACK, 'PETG', 'right')])
    result = gs.fill(PID, [{'slot': 1, 'tray': 'HT-A'}], res, desk=studio)
    assert 'another plate' in result['reason'] and studio.clicks == []

def test_without_the_answer_the_dialog_is_not_touched(studio):
    result = gs.fill(PID, [{'slot': 1, 'tray': 'C1'}], None, desk=studio)
    assert result['reason'] and result['failed'][0]['tray'] == 'C1' and studio.clicks == []

def test_a_tray_list_that_does_not_open(studio):
    studio.opens = False
    result = gs.fill(PID, [{'slot': 1, 'tray': 'C1'}], answer(), desk=studio)
    assert 'did not open' in result['failed'][0]['why'] and studio.mapping == {1: 'B2', 2: 'A2'}

def test_an_ams_holding_no_tray_the_guard_knows_is_told_apart_by_the_colours(monkeypatch):
    # The list shows A, B, C and the AMS HT; the guard knows no tray of B (all empty). C's white C1 fits the third box only.
    monkeypatch.setattr(fg, 'studio_version', lambda: '02.09.02.65')
    trays = {k: v for k, v in TRAYS.items() if not k.startswith('B')}
    studio = Studio(FILAMENTS, trays, {'right': ['A', 'B', 'C', 'HT-A']}, {1: 'A1', 2: 'A2'})
    result = gs.fill(PID, [{'slot': 1, 'tray': 'C1'}], answer(trays=trays), desk=studio)
    assert result['filled'] == [{'slot': 1, 'tray': 'C1'}] and studio.mapping[1] == 'C1'
    # With only the rows' trays (not every tray the printer has), the grey box B could be A or C as well: none of their
    # trays gets a name, so the guard cannot see the tray filament 1 is on, and picks nothing.
    studio = Studio(FILAMENTS, trays, {'right': ['A', 'B', 'C', 'HT-A']}, {1: 'A1', 2: 'A2'})
    partly = answer(trays=trays, complete=False)
    result = gs.fill(PID, [{'slot': 1, 'tray': 'C1'}], partly, desk=studio)
    assert 'cannot see which tray filament 1 is on' in result['failed'][0]['why'] and studio.mapping[1] == 'A1' and not studio.listed
    only_its_own(studio)
    studio.click(201)
    named = set(gs.read_list(studio, POPUP, *gs.trays_known(partly)).names.values())
    assert not named & {'A1', 'C1'} and 'HT-A' in named
    named = set(gs.read_list(studio, POPUP, *gs.trays_known(answer(trays=trays))).names.values())
    assert {'A1', 'C1', 'HT-A'} <= named

def test_two_nozzles_without_the_switch(monkeypatch):
    # H2D: filament 1 prints with the left nozzle, fed by AMS A; filament 2 with the right, fed by B. Each box of the
    # dialog stands in its nozzle's group; in the list, only the trays on the filament's side are offered.
    monkeypatch.setattr(fg, 'studio_version', lambda: '02.09.02.65')
    fils, trays = [(1, WHITE, 'PLA', 'left'), (2, WHITE, 'PLA', 'right')], {'A1': (WHITE, 'PLA'), 'A3': (WHITE, 'PLA'), 'B1': (WHITE, 'PLA'), 'B4': (WHITE, 'PLA')}
    studio = Studio(fils, trays, {'left': ['A'], 'right': ['B']}, {1: 'A1', 2: 'B1'}, sides=True)
    res = answer(fils, trays, nozzles={'A': 'left', 'B': 'right'})
    result = gs.fill(PID, [{'slot': 1, 'tray': 'A3'}, {'slot': 2, 'tray': 'B4'}], res, desk=studio)
    assert result['filled'] == [{'slot': 1, 'tray': 'A3'}, {'slot': 2, 'tray': 'B4'}] and studio.mapping == {1: 'A3', 2: 'B4'}
    result = gs.fill(PID, [{'slot': 1, 'tray': 'B4'}], res, desk=studio)          # the right nozzle's spool, for the left nozzle's filament
    assert 'greyed out' in result['failed'][0]['why'] and studio.mapping == {1: 'A3', 2: 'B4'}
    only_its_own(studio)

def test_an_external_spool_and_an_unknown_tray_are_left_to_pick(studio):
    result = gs.fill(PID, [{'slot': 1, 'tray': 'Ext'}, {'slot': 2, 'tray': 'D4'}, {'slot': 1, 'tray': 'C1'}], answer(), desk=studio)
    assert [(e['slot'], e['tray']) for e in result['failed']] == [(1, 'Ext'), (2, 'D4')] and result['filled'] == []   # the first tray named for a filament counts
    assert studio.clicks == [] and studio.mapping == {1: 'B2', 2: 'A2'}

def test_the_check_mark_is_seen_on_a_tray_of_any_colour():
    for colour in (WHITE, BLACK, '#1F1F1F', '#00AE42', RED):
        rgb = tuple(int(colour[k:k + 2], 16) for k in (1, 3, 5))
        plain = [[rgb] * 20 for _ in range(20)]
        marked = [[(255, 255, 255) if (j, i) in TICK else (31, 31, 31) if j > i else rgb for j in range(20)] for i in range(20)]
        assert not gs.has_mark(plain, colour) and gs.has_mark(marked, colour), colour


# ---------------------------------------------------------------- the real desktop, on windows of the test's own

@pytest.mark.windows
@pytest.mark.desktop
def test_the_desktop_finds_reads_and_presses_a_window_and_no_other():
    """Desktop against plain Windows windows the test makes: a parent, a red child in it, and a popup the parent owns.
    The windows note the messages they get: a press is posted to the one window asked, and to no other."""
    import ctypes, ctypes.wintypes as wt, os
    u, g, k = ctypes.WinDLL('user32'), ctypes.WinDLL('gdi32'), ctypes.WinDLL('kernel32')
    LRESULT = ctypes.c_ssize_t
    PROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
    u.DefWindowProcW.restype, u.DefWindowProcW.argtypes = LRESULT, (wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
    u.CreateWindowExW.restype = wt.HWND
    u.CreateWindowExW.argtypes = (wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID)
    u.DestroyWindow.argtypes, u.PeekMessageW.argtypes = (wt.HWND,), (ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT, wt.UINT)
    u.DispatchMessageW.argtypes, u.UnregisterClassW.argtypes = (ctypes.POINTER(wt.MSG),), (wt.LPCWSTR, wt.HINSTANCE)
    g.CreateSolidBrush.restype, k.GetModuleHandleW.restype = wt.HBRUSH, wt.HMODULE

    class WNDCLASS(ctypes.Structure):
        _fields_ = [('style', wt.UINT), ('lpfnWndProc', PROC), ('cbClsExtra', ctypes.c_int), ('cbWndExtra', ctypes.c_int), ('hInstance', wt.HINSTANCE),
                    ('hIcon', wt.HICON), ('hCursor', wt.HANDLE), ('hbrBackground', wt.HBRUSH), ('lpszMenuName', wt.LPCWSTR), ('lpszClassName', wt.LPCWSTR)]
    got = []
    @PROC
    def proc(h, msg, wp, lp):
        if msg in (0x0006, 0x0201, 0x0202): got.append((h, msg, wp))
        return u.DefWindowProcW(h, msg, wp, lp)
    inst, names = k.GetModuleHandleW(None), ('GuardSendTestWhite', 'GuardSendTestRed')
    for name, colour in zip(names, (0xFFFFFF, 0x1F2EC1)):                # COLORREF is 0x00BBGGRR: the second is RED
        assert u.RegisterClassW(ctypes.byref(WNDCLASS(0, proc, 0, 0, inst, None, None, g.CreateSolidBrush(colour), None, name)))
    def pump():
        m = wt.MSG()
        for _ in range(20):
            while u.PeekMessageW(ctypes.byref(m), None, 0, 0, 1): u.DispatchMessageW(ctypes.byref(m))
            time.sleep(0.02)
    top = u.CreateWindowExW(0x08 | 0x80, names[0], 'parent', 0x80000000 | 0x10000000, 60, 60, 240, 180, None, None, inst, None)     # topmost tool window; WS_POPUP | WS_VISIBLE
    child = u.CreateWindowExW(0, names[1], 'child', 0x40000000 | 0x10000000, 20, 20, 150, 100, top, None, inst, None)                 # WS_CHILD | WS_VISIBLE
    owned = u.CreateWindowExW(0x08 | 0x80, names[0], 'popup', 0x80000000 | 0x10000000, 320, 60, 60, 40, top, None, inst, None)       # owned by top
    try:
        pump(); got.clear()                                                  # the activations of their making
        desk = gs.Desktop()
        found = [w for w in desk.children(top) if w.hwnd == child]
        assert found and found[0].parent == top and abs(found[0].w / found[0].h - 1.5) < 0.05
        # The screen shows a new window a few frames after it is made (black until then, under load): read until it is red, for up to 5 s
        seen, until = None, time.monotonic() + 5
        while time.monotonic() < until:
            seen = gs.average(desk.pixels(child, (10, 10, 20, 20)))
            if fg.colour_distance(seen, RED) <= gs.SAME: break
            pump()
        assert fg.colour_distance(seen, RED) <= gs.SAME, seen
        assert desk.popups(os.getpid(), top) == [owned] and desk.popups(os.getpid() + 1, top) == []
        assert desk.visible(child) and desk.click(child) and desk.dismiss(owned)
        pump()
        # Activations of the windows by other programs (a window opening on the desktop) are not the guard's: only the
        # messages it sends are counted. The mouse's go to the child alone, and the one WM_ACTIVATE the test windows get
        # from the guard is the owned popup's.
        mouse = [(h, msg, wp) for h, msg, wp in got if msg in (0x0201, 0x0202)]
        assert mouse == [(child, 0x0201, 1), (child, 0x0202, 0)]            # MK_LBUTTON on the press
        assert (owned, 0x0006, 0) in got                                    # WA_INACTIVE
    finally:
        for h in (owned, child, top): u.DestroyWindow(h)
        for name in names: u.UnregisterClassW(name, inst)
    assert not desk.visible(child) and not desk.click(child)              # a window that is gone gets nothing
