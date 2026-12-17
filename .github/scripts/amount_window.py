"""Opens the guard's amount window on this screen and saves pictures of it: python .github/scripts/amount_window.py <folder>

For the release workflow: the window is tkinter on Windows, which the tests drive only through a stand-in, so this
is where it is seen. Prints each picture's size, and the picture itself as base64 between markers, for reading from
the job's log."""
import os, sys, base64, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import guard_ui
from PIL import ImageGrab

def within(widget):
    """A window's widgets, at any depth."""
    for child in widget.winfo_children(): yield child; yield from within(child)

WAIT = 10                                                               # seconds the screen is given to show what Tk has drawn
folder = sys.argv[1]; os.makedirs(folder, exist_ok=True)
root = guard_ui.make_root()
card = guard_ui.Card(root); card.spot = (300, 500)
SHOTS = (('amount-dark', 'dark', {'label': 'Ext', 'name': '', 'type': 'PETG', 'grams': 412.0, 'entered': 1.0}, False, None, 250),
         ('amount-refused-light', 'light', {'label': 'A2', 'name': 'Generic PLA', 'type': 'PLA', 'grams': None}, False, ('200', '250'), 250),
         ('weigh-dark', 'dark', {'label': 'C3', 'name': 'Bambu PLA Basic', 'type': 'PLA', 'grams': 110.0, 'reading': 110.0}, True, ('292', None), 212.5))
for name, mode, tray, weigh, typed, tare in SHOTS:
    card.t, card.empty_spool = guard_ui.THEMES[mode], tare
    before = set(root.winfo_children())
    card.ask_amount(None, tray, weigh)
    [d] = set(root.winfo_children()) - before
    if typed:
        entries = [w for w in d.winfo_children() if w.winfo_class() == 'Entry']
        for entry, text in zip(entries, typed):
            if text is not None: entry.delete(0, 'end'); entry.insert(0, text)
    for _ in range(5): root.update()
    save = next(b for b in within(d) if b.winfo_class() == 'Button' and b.cget('text') == 'Save')
    if name.endswith('refused-light'):                                  # Save, by the button's own command: a key event sent to a window without the focus goes nowhere
        save.invoke(); root.update()
        assert any('no more than the empty spool' in str(c.cget('text')) for c in d.winfo_children() if c.winfo_class() == 'Label'), 'the window did not say why it refused'
    # The picture is of the screen, which Windows composes a moment after Tk has drawn: a window just shown, or grown by the
    # line that says why Save refused, is for a few frames still what was there before (white, on the light shot). So the
    # shot is taken again until the buttons show their colours, up to WAIT seconds, and only then is a wrong one a failure.
    # The buttons are drawn in the theme's colours: looked for in the picture itself (the tests' stand-in for tkinter
    # cannot tell what Windows draws). Save is the primary, filled with the accent; "Forget this amount" is a secondary,
    # with a border of the theme's. Both stand inside the room their keyboard ring takes.
    path = os.path.join(folder, name + '.png')
    forget = next((b for b in within(d) if b.winfo_class() == 'Button' and b.cget('text') == 'Forget this amount'), None)
    room = guard_ui.TK_FOCUS_ROW + 1 + card.px(guard_ui.SIZE['focus']) + card.px(guard_ui.SIZE['focus_gap'])
    def wrong_in(picture, x, y):
        for button, dx, token in [(save, room + card.px(guard_ui.PAD['xs']), 'accent')] + ([(forget, room, 'border')] if forget is not None else []):
            pixel = picture.getpixel((button.winfo_rootx() + dx - (x - 12), button.winfo_rooty() + button.winfo_height() // 2 - (y - 40)))
            wanted = tuple(int(card.t[token][i:i + 2], 16) for i in (1, 3, 5))
            if max(abs(a - b) for a, b in zip(pixel, wanted)) > 8: return f"{name}: {button.cget('text')} shows {pixel} {dx} pixels in, not its {token} {wanted}"
    until = time.monotonic() + WAIT
    while True:
        d.update_idletasks(); root.update()
        x, y, w, h = d.winfo_rootx(), d.winfo_rooty(), d.winfo_width(), d.winfo_height()
        shot = ImageGrab.grab((x - 12, y - 40, x + w + 12, y + h + 12)); problem = wrong_in(shot.convert('RGB'), x, y)
        if not problem or time.monotonic() > until: break
        time.sleep(0.05)
    shot.save(path, optimize=True)
    assert not problem, problem
    print(f'{name}: {w} x {h} at {x}, {y}; widgets: ' + ' | '.join(str(c.cget('text')) for c in d.winfo_children() if c.winfo_class() == 'Label'))
    print(f'-----BEGIN {name}-----\n{base64.b64encode(open(path, "rb").read()).decode()}\n-----END {name}-----')
    d.destroy(); root.update()
