"""Run by the packaged guard's own python.exe: <unzipped folder>/python.exe .github/scripts/packaged_card.py <folder for the pictures>

For the release workflow: proves that the zip, unpacked, holds everything the guard imports (tkinter with its Tcl/Tk,
pystray, Pillow, paho-mqtt, and the guard's own modules), all of it from that folder and none from this computer's
Python, and that it opens the guard's own cards on this screen. --help, which the workflow ran before, imports none of
them. The cards: a note; the full card of a warning and the card of one line, each made from an answer written out
here; and a card that a window owns, which is how the card stands in Bambu Studio. Saves a picture of each and prints
what it found. Anything Tk or Windows refuses ends it with an error, and the job with it."""
import os, sys, time, ctypes, ctypes.wintypes as wt
sys.stdout.reconfigure(encoding='utf-8', errors='replace')              # the folder is named outside the runner's code page on purpose
home = os.path.dirname(os.path.abspath(sys.executable))
import tkinter, _tkinter, six, pystray, paho.mqtt.client as mqtt
from PIL import Image, ImageGrab
import filament_guard as fg, guard_ui, guard_ledger, guard_learn, guard_stats, guard_insights, guard_tag, guard_reader, guard_tagcard

for m in (tkinter, _tkinter, six, pystray, mqtt, Image, fg, guard_ui, guard_ledger, guard_learn, guard_stats, guard_insights, guard_tag, guard_reader, guard_tagcard):
    assert os.path.abspath(m.__file__).startswith(home), f'{m.__name__} came from {m.__file__}, not from {home}'
for name in ('Install.cmd', 'Uninstall.cmd', 'README.txt'):
    data = open(os.path.join(home, name), 'rb').read()
    assert b'\r\n' in data and b'\r\r' not in data, f'{name}: line ends'
for name in ('opentag3d_spec.json', 'README.md', 'LICENSE', 'SECURITY.md', 'CHANGELOG.md', 'docs'): assert os.path.exists(os.path.join(home, 'app', name)), f'app/{name} is not in the zip'   # the spec: else a built guard reads no spool tag
for name in ('LICENSE.txt', os.path.join('tcl', 'tk8.6', 'license.terms')): assert os.path.exists(os.path.join(home, name)), f'{name} is not in the zip'
held = sorted(d[:-len('.dist-info')] for d in os.listdir(os.path.join(home, 'Lib', 'site-packages')) if d.endswith('.dist-info'))
mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id='ci')            # the call printer_link makes

folder = sys.argv[1]; os.makedirs(folder, exist_ok=True)
root = guard_ui.make_root()
card = guard_ui.Card(root)
def settle():
    """Tk's events until the card has faded in: the picture is of the card whole, not of a step of its fade."""
    end = time.time() + (guard_ui.DURATION['fade'] + 250) / 1000
    while time.time() < end: root.update(); time.sleep(0.01)

card.note(f'Bambu Filament Guard {fg.VERSION}', [(True, f'Python {sys.version.split()[0]}, Tcl/Tk {root.tk.call("info", "patchlevel")}'), (True, ', '.join(held)), (None, home)], 'ok')
settle()
assert card.win.winfo_viewable(), 'the card is not on the screen'
x, y, w, h = card.win.winfo_rootx(), card.win.winfo_rooty(), card.win.winfo_width(), card.win.winfo_height()
path = os.path.join(folder, 'packaged-card.png')
ImageGrab.grab((x - 12, y - 12, x + w + 12, y + h + 12)).save(path, optimize=True)
print(f'{home}: the card is {w} x {h} at {x}, {y}; holds {", ".join(held)}; TCL_LIBRARY in the environment: {os.environ.get("TCL_LIBRARY")!r}; picture {path}')

# The cards an answer makes. The tests build them on a stand-in for tkinter, which takes every colour, font and option
# it is given; here Tk itself has to take them. What Tk refuses inside show() ends this script where it happens. What
# fails inside a callback is a line of the guard's log in use (make_root): here it is kept, and ends the script below.
failed = []; root.report_callback_exception = lambda kind, value, trace: failed.append(f'{kind.__name__}: {value}')

def within(widget):
    """A window's widgets, at any depth."""
    for child in widget.winfo_children(): yield child; yield from within(child)

def texts(parts, kind):
    return [str(p.cget('text')) for p in parts if p.winfo_class() == kind]

def drawn(parts, kind):
    """What the card's painted pictures of a kind show (guard_ui keeps it on each as `drawn`): ('swatch', colour) and so on."""
    return [p.drawn[1:] for p in parts if getattr(p, 'drawn', ('',))[0] == kind]

def place(window):
    """Where a window's inside is on the screen, and its size: (x, y, width, height)."""
    return window.winfo_rootx(), window.winfo_rooty(), window.winfo_width(), window.winfo_height()

def seen(name, least, around=None):
    """The card that is open, once Tk has drawn it: on this screen, all of it, no smaller than it asks to be nor than
    `least`. Saves its picture (of `around`, another window, when given) and returns the card's widgets."""
    settle()
    win = card.win
    assert win is not None and win.winfo_exists() and win.winfo_viewable(), f'{name}: the card is not on the screen'
    (x, y, w, h), wide, high = place(win), root.winfo_screenwidth(), root.winfo_screenheight()
    px, py, pw, ph = place(around or win); shot = os.path.join(folder, name + '.png')
    ImageGrab.grab((px - 12, py - 12, px + pw + 12, py + ph + 12)).save(shot, optimize=True)
    print(f'{name}: {w} x {h} at {x}, {y}, asked for {win.winfo_reqwidth()} x {win.winfo_reqheight()}, on a screen of {wide} x {high}; picture {shot}')
    assert w >= max(least[0], win.winfo_reqwidth()) and h >= max(least[1], win.winfo_reqheight()), f'{name}: {w} x {h} is smaller than the card needs'
    assert x >= 0 and y >= 0 and x + w <= wide and y + h <= high, f'{name}: {w} x {h} at {x}, {y} is not all on the screen of {wide} x {high}'
    return list(within(win))

C3 = {'label': 'C3', 'name': 'Bambu PLA Basic', 'type': 'PLA', 'colour': '#0A2989', 'grams': 80.0, 'reading': 110.0}      # a spool the printer measures
EXT = {'label': 'Ext', 'name': '', 'type': 'PETG', 'colour': '#C12E1F', 'grams': 400.0, 'entered': 1.0}                   # and one whose amount was entered by hand
def row(slot, tray, need, status, note=''):
    return {'slot': slot, 'name': tray['name'], 'type': tray['type'], 'colour': tray['colour'], 'nozzle': '', 'need': need, 'best': tray['grams'], 'total': tray['grams'],
            'status': status, 'note': note, 'trays': [tray]}
def answer(worst, rows, **more):
    """An answer as filament_guard.evaluate gives it, with what the card reads of one."""
    return dict({'title': 'Bracket', 'times': 1, 'plate_no': 1, 'model': 'Bambu Lab H2D', 'time': '1h 9m 0s', 'error': None, 'worst': worst, 'rows': rows,
                 'printer': {'model': 'Bambu Lab H2D', 'name': 'Bambu Lab H2D', 'state': 'IDLE'}}, **more)
SHORT = answer('SHORT', [row(1, C3, 86.3, 'SHORT', 'short by 6 g; C3 reads 110 g, counted as 80 g: weighed on 1 Jan, its spool held 30 g less than it read'),
                         row(2, EXT, 51.7, 'OK')], weigh=C3)
FULL = dict(C3, grams=500.0, reading=500.0)
FINE = answer('OK', [row(1, FULL, 86.3, 'OK'), row(2, EXT, 51.7, 'OK')])

told = []; card.act = lambda name, res, arg=None: told.append(name)
guard_ui.theme = lambda: guard_ui.THEMES['dark']
card.show(SHORT)                                                         # the full card of a warning: the table, a swatch for each row, every button it can have
parts = seen('packaged-card-warning', (400, 200))
labels, buttons = texts(parts, 'Label'), texts(parts, 'Button')
print('packaged-card-warning holds: ' + ascii(labels) + ' and the buttons ' + ascii(buttons))
assert 'Not enough filament for this print' in labels and 'Not enough' in labels and 'Enough' in labels and '86.3 g' in labels, 'the warning card lacks its headline or its rows'
assert buttons == ['\u2715', 'Check', 'Before you print', 'Spools', 'Insights', 'Nozzles', 'Tag',   # the tabs (Nozzles: guard_nozzle, Tag: guard_tagcard), then the bar
                   'Copy', 'Check all plates', 'Check again', 'Ignore for this plate', 'Amount in Ext\u2026', 'Weigh C3\u2026'], 'the warning card lacks a button'
swatches, meters = [c.upper() for (c,) in drawn(parts, 'swatch')], drawn(parts, 'meter')
assert swatches == ['#0A2989', '#C12E1F'], f'the rows have the swatches {swatches}'
assert [m[:2] for m in meters] == [(80.0, 86.3), (400.0, 51.7)], f'the rows have the meters {meters}'
assert ('cross', 'danger') in drawn(parts, 'mark'), 'the warning card lacks its mark'
assert told == ['asked'], f'the card that offers a weigh-in told the guard {told}'

guard_ui.theme = lambda: guard_ui.THEMES['light']
card.show(FINE, brief=600)                                               # the card of one line. It closes itself after `brief` seconds: here, long after this script has ended
parts = seen('packaged-card-line', (200, 40))
labels, buttons = texts(parts, 'Label'), texts(parts, 'Button')
print('packaged-card-line holds: ' + ascii(labels) + ' and the buttons ' + ascii(buttons))
assert labels[-2:] == ['Enough filament for this print', '2 filaments against the spools on the Bambu Lab H2D'] and buttons == ['\u2715', 'Details'], 'the one-line card lacks a part'

# A card that a window owns, as Bambu Studio's window owns it in use. A plain window of Tk's stands in for that one, so
# that _attach and follow() meet Windows itself: the card is above its owner and in its corner, goes where the owner
# goes, and goes when it goes.
u32 = ctypes.windll.user32
u32.GetWindow.restype, u32.GetWindow.argtypes = wt.HWND, (wt.HWND, ctypes.c_uint)
def under(hwnd):
    """The handles of the windows below a window on the screen, the nearest first."""
    for _ in range(10000):                                               # GetWindow can go round for ever while windows come and go
        hwnd = u32.GetWindow(wt.HWND(hwnd), 2)                           # GW_HWNDNEXT
        if not hwnd: return
        yield hwnd

studio = tkinter.Toplevel(root); studio.title('A window that owns the card')
k = studio.winfo_fpixels('1i') / 96.0                                  # 640 x 420 at 100 %, and as large on a scaled screen, as Bambu Studio's window is:
studio.geometry(f'{round(640 * k)}x{round(420 * k)}+60+60')             # at 125 % a window of 640 pixels left the card, scaled, no room in its corner
for _ in range(5): root.update()
owner = int(studio.wm_frame(), 16)
guard_ui.studio_window = lambda pid=None: owner                          # where the card asks for Bambu Studio's window
card.show(FINE, brief=600)
parts = seen('packaged-card-owned', (200, 40), around=studio)
hwnd, scale = int(card.win.wm_frame(), 16), card.win.winfo_fpixels('1i') / 96.0
def in_its_corner(when):
    (x, y, w, h), (sx, sy, sw, sh) = place(card.win), place(studio)
    right, bottom = sx + sw - (x + w), sy + sh - (y + h)
    print(f'packaged-card-owned, {when}: the card {w} x {h} at {x}, {y}; its owner {sw} x {sh} at {sx}, {sy}; {right} and {bottom} from its right and bottom edge at a scaling of {scale:g}')
    assert card.owner == owner and u32.GetWindow(wt.HWND(hwnd), 4) == owner, f'{when}: the window does not own the card'           # GW_OWNER
    assert owner in under(hwnd), f'{when}: the card is not above the window that owns it'
    assert card.win.winfo_viewable() and x >= sx and y >= sy, f'{when}: the card is not inside the window that owns it'
    assert abs(right - int(guard_ui.CARD_RIGHT * scale)) <= 2 and abs(bottom - int(guard_ui.CARD_BOTTOM * scale)) <= 2, f'{when}: the card is not in the corner of the window that owns it'
    return x, y
in_its_corner('as it opened')
studio.lift(); studio.focus_force()                                      # the owner brought forward: an owned window stays above it
for _ in range(5): root.update()
before = in_its_corner('with its owner brought forward')
studio.geometry('+180+120')                                              # the owner moved: the guard looks every 0.4 s (follow), here once
for _ in range(5): root.update()
card.follow()
for _ in range(5): root.update()
after = in_its_corner('with its owner moved')
assert abs(after[0] - before[0] - 120) <= 2 and abs(after[1] - before[1] - 60) <= 2, f'the card went from {before} to {after} when its owner moved by 120, 60'
studio.destroy()                                                         # the owner closed: the card goes with it
for _ in range(5): root.update()
print(f"packaged-card-owned, with its owner closed: Windows {'still has' if u32.IsWindow(wt.HWND(hwnd)) else 'has taken'} the card's window, and Tk {'still has' if card.is_open() else 'has taken'} it")
card.follow()
for _ in range(5): root.update()
assert not card.is_open() and not u32.IsWindow(wt.HWND(hwnd)), 'the card stayed when the window that owned it closed'
assert not failed, f'a callback failed: {failed}'
print('the warning card, the one-line card and the owned card are as they should be')
