"""Draws every window of the guard from fixture answers and saves a picture of each:
python .github/scripts/card_gallery.py <folder> [--docs] [--only name,name] [--modes dark,light] [--scales 100,150]

The card is tkinter on Windows, which the tests drive through a stand-in or read widget by widget: this is where it is
seen. Each card stands in the corner of a stand-in for Bambu Studio's window, owned by it as the real one is, so its
round corners, border and shadow show. The answers are made by filament_guard.evaluate from fixed printer reports
(nothing is asked of a printer), with the guard's state in a folder of its own, never the real one. A picture is
<name>-<mode>-<scale>.png: the full card on each tab and in each result, the one-line card, a note, the "Checking…"
line, the amount and weigh windows, and the buttons under the mouse and pressed. --docs also writes docs/card-enough.png,
card-warning.png and card-checking.png (dark, 100 %), the pictures the README and docs/using.md show."""
import os, sys, time, tempfile, ctypes, ctypes.wintypes as wt
HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, HERE)
import filament_guard as fg
STATE = tempfile.mkdtemp(prefix='guard-gallery-')                       # the guard's state, log and settings: never the owner's folder
fg.STATE_DIR, fg.CONFIG, fg.CONFIG_BEFORE = STATE, os.path.join(STATE, 'config.json'), os.path.join(STATE, 'before', 'config.json')
import guard_ui
from PIL import ImageGrab

BACKDROP = {'dark': '#36363A', 'light': '#E9E9EC'}                     # about Bambu Studio's 3D view behind the card
MARGIN = 20                                                              # around a card in its picture, at 100 %: its shadow shows

# ---------------------------------------------------------------- the answers

def tray(slot, typ, colour, grams, name='PLA Basic', fid='GFA00'):
    return {'id': str(slot), 'tray_type': typ, 'tray_color': colour + 'FF', 'tray_info_idx': fid, 'tray_sub_brands': name,
            'remain_g': grams, 'remain': round(grams / 10), 'tray_weight': '1000'}

def fil(slot, colour, grams, name='Bambu PLA Basic', typ='PLA', fid='GFA00'):
    return {'slot': slot, 'type': typ, 'fid': fid, 'colour': '#' + colour, 'name': name, 'grams': grams, 'nozzle': None}

BLUE, RED, GREEN, WHITE, GREY, BLACK, ORANGE = '0A2989', 'C12E1F', '00AE42', 'FFFFFF', '43403D', '161616', 'F08A24'

def answer(status, filaments, title, time_text='', error=None, **more):
    """fg.evaluate's answer for a plate of the H2D, with the printer reporting status (or raising error)."""
    def read(*a, **k):
        if error: raise fg.PrinterError(error)
        return status
    fg.bs_conf = lambda: {'access_code': {'SERIAL01': 'code'}}; fg.model_by_serial_prefix = lambda: {'SER': 'Bambu Lab H2D'}
    fg.printer_ip = lambda *a, **k: 'printer'; fg.read_status = read
    res = fg.evaluate({'printer_model': 'Bambu Lab H2D', 'time': time_text, 'layers': 27, 'filaments': filaments}, dict(fg.DEFAULTS, learn=False), title)
    res.update(pid=1, plate_no=1, **more)
    return res

def warning():
    """The README's warning: plate 1 of "Batch plate", five filaments, blue and red not enough, green tight, white and grey
    enough, with a print running on the printer."""
    status = {'gcode_state': 'IDLE', 'ams': {'ams': [{'id': '1', 'tray': [tray(0, 'PLA', GREY, 160, 'PLA Metal', 'GFA02'), tray(1, 'PLA', RED, 29), tray(3, 'PLA', GREEN, 56)]},
                                                      {'id': '2', 'tray': [tray(1, 'PLA', WHITE, 528), tray(2, 'PLA', BLUE, 20)]}]}}
    res = answer(status, [fil(1, BLUE, 85.3), fil(2, RED, 51.7), fil(3, GREEN, 49.1), fil(4, WHITE, 9.7), fil(5, GREY, 3.7, 'Bambu PLA Metal', fid='GFA02')],
                 'Batch plate', '11h 17m 32s')
    running = ('Short by 66 g; C3 reads 105 g, of which the running print still needs 85 g', 'Short by 22 g; B2 reads 81 g, of which the running print still needs 52 g',
               "7 g to spare, and the AMS's figure can be 30 g out; B4 reads 105 g, of which the running print still needs 49 g",
               'C2 reads 538 g, of which the running print still needs 10 g', 'B1 reads 164 g, of which the running print still needs 4 g')
    for row, note, nozzle in zip(res['rows'], running, ('right', 'left', 'left', 'right', 'left')): row['note'], row['nozzle'] = note, nozzle
    res['printer'].update(state='RUNNING', job='Batch plate_plate 1', layer=1, layers=27, counted=True, groups=[['C2', 'B4']])
    res['preflight'] = [{'kind': 'humidity', 'level': 'info', 'title': 'C3 is damp', 'detail': 'Humidity 4 of 5: dry it at 55 °C for 8 h before a long print.', 'tray': 'C3',
                         'link': 'https://wiki.bambulab.com/en/general/filament-drying-recommendations'},
                        {'kind': 'nozzle', 'level': 'danger', 'title': 'Wrong nozzle', 'detail': 'PLA-CF needs a hardened steel nozzle; the left one is stainless steel.', 'tray': None, 'link': None},
                        {'kind': 'plate', 'level': 'warn', 'title': 'Another build plate', 'detail': 'The slice is for the Textured PEI Plate; the printer reports the Smooth PEI Plate.', 'tray': None, 'link': None}]
    extra = {'B1': (2, None, 40), 'B2': (2, None, 6), 'B4': (2, None, 18), 'C2': (4, {'temp': 55, 'hours': 8}, 92), 'C3': (4, {'temp': 55, 'hours': 8}, 2)}
    for x in res['spools']:
        humidity, drying, days = extra.get(x['label'], (None, None, None))
        x.update(humidity=humidity, drying=drying, days_left=days)
    res['spools'][-1]['switch'] = res['spools'][-2]['switch'] = True
    res['insights'] = {'purge': {'share': 0.18, 'grams': 21.0, 'pairs': [[1, 2, 7.5], [2, 3, 5.1]]},
                       'restock': [{'label': 'C3', 'name': 'PLA Basic', 'colour': '#' + BLUE, 'grams': 20.0, 'per_week': 60.0, 'days_left': 2.0, 'note': 'Order now: it runs out within the week.'},
                                   {'label': 'B2', 'name': 'PLA Basic', 'colour': '#' + RED, 'grams': 29.0, 'per_week': 35.0, 'days_left': 6.0},
                                   {'label': 'C2', 'name': 'PLA Basic', 'colour': '#' + WHITE, 'grams': 528.0, 'per_week': 40.0, 'days_left': 92.0}],
                       'facts': [{'title': 'Nozzle wear', 'detail': '800 h on the left nozzle: look at it before the next long print.', 'level': 'warn'},
                                 {'title': 'Firmware 01.04.20.00', 'detail': 'The newest for the H2D.', 'level': 'info'}],
                       'swaps': {'count': 4, 'inlets': 'B'}}
    return res

def enough(n=3):
    status = {'gcode_state': 'IDLE', 'ams': {'ams': [{'id': '1', 'tray': [tray(0, 'PLA', GREY, 640, 'PLA Metal', 'GFA02'), tray(1, 'PLA', RED, 410)]},
                                                      {'id': '2', 'tray': [tray(1, 'PLA', WHITE, 388), tray(2, 'PLA', BLUE, 528), tray(3, 'PETG', BLACK, 702, 'PETG HF', 'GFG02')]}]}}
    fils = [fil(1, BLUE, 85.3), fil(2, WHITE, 30.2), fil(3, RED, 12.4), fil(4, GREY, 3.7, 'Bambu PLA Metal', fid='GFA02'), fil(5, BLACK, 41.0, 'Bambu PETG HF', 'PETG', 'GFG02')][:n]
    return answer(status, fils, 'Benchy', '1h 9m')

def tight():
    status = {'gcode_state': 'IDLE', 'ams': {'ams': [{'id': '1', 'tray': [tray(3, 'PLA', GREEN, 56), tray(1, 'PLA', RED, 410)]}]}}
    return answer(status, [fil(1, GREEN, 49.1), fil(2, RED, 12.4)], 'Planter', '3h 2m')

def two_spools():
    status = {'gcode_state': 'IDLE', 'ams': {'ams': [{'id': '0', 'tray': [tray(0, 'PLA', ORANGE, 180), tray(2, 'PLA', ORANGE, 210), tray(1, 'PLA', WHITE, 640)]}]}}
    return answer(status, [fil(1, ORANGE, 310.0), fil(2, WHITE, 22.5)], 'Pumpkin lamp', '7h 40m')

def unknown():
    status = {'gcode_state': 'IDLE', 'ams': {'ams': [{'id': '0', 'tray': [dict(tray(0, 'PETG', BLACK, 0, 'PETG HF', 'GFG02'), remain_g=-1, remain=-1, tray_weight='0'),
                                                                     tray(1, 'PLA', WHITE, 640)]}]}}
    return answer(status, [fil(1, BLACK, 64.0, 'Bambu PETG HF', 'PETG', 'GFG02'), fil(2, WHITE, 22.5)], 'Bracket', '2h 5m')

def failed():
    return answer(None, [fil(1, BLUE, 85.3)], 'Benchy', '1h 9m', error='the Bambu Lab H2D did not report its status', at=time.time() - 7200)

# ---------------------------------------------------------------- the screen

u32, dwm = ctypes.windll.user32, ctypes.windll.dwmapi

def nozzles():
    """A nozzle comparison (guard_nozzle) of a one-filament plate on an X1 Carbon, as the shoe rack of issue 17 came out."""
    def row(nozzle, layer, seconds, grams, now=False, as_saved=False, spools='OK'):
        base_s, base_g = 23533, 366.5
        change = None if now else seconds - base_s
        return {'nozzle': nozzle, 'now': now, 'as_saved': as_saved, 'layer_height': layer, 'seconds': seconds, 'grams': {'1': grams}, 'total': grams,
                'time_change': change, 'time_pct': None if now else round(100 * change / base_s, 1), 'grams_change': None if now else round(grams - base_g, 1),
                'grams_pct': None if now else round(100 * (grams - base_g) / base_g, 1), 'spools': spools, 'error': None}
    return {'project': 'Shoe rack.3mf', 'title': 'Shoe rack', 'plate': 1, 'printer': 'Bambu Lab X1 Carbon', 'current': '0.4', 'saved_at': time.time() - 600,
            'changed': ['enable_support', 'sparse_infill_density', 'sparse_infill_pattern'], 'left_out': [], 'error': None, 'spools': None,
            'rows': [row('0.2', 0.1, 150073, 340.4), row('0.4', 0.2, 23533, 366.5, now=True), row('0.6', 0.3, 23977, 461.2, spools='TIGHT'),
                     row('0.8', 0.4, 24487, 559.0, spools='SHORT'), row('0.4', 0.24, 21377, 365.6, as_saved=True)]}

def a_tag():
    """A spool's own tag as the Tag tab (guard_tagcard) shows it: of the green PLA in B4, which the printer reads otherwise."""
    import guard_reader, guard_tag, guard_tagcard
    data = guard_tag.build_tag({'material': 'PLA', 'color_1': GREEN, 'color_name': 'Green', 'manufacturer': 'Polar Filament', 'weight': 1000},
                               guard_tag.GuardRecord(remaining_g=142.5, remaining_at='2026-12-16T19:00:00Z', delivered_g=258.0, claimed_g=400.0, prints=3, dry_cycles=2, dried_on='2026-12-10',
                                                     cost=24.99, currency='USD', opened_on='2026-11-05'), require=False)
    head = bytes.fromhex('04A7B8932C21B9042F480000E1103E00')
    return guard_tagcard.look(guard_reader.Dump('04A7B82C21B904', 'NTAG215', head + data.ljust(504, b'\0') + bytes(16)))

def frame_of(w):
    """The window's visible rectangle on the screen, its frame included (the amount window has a title bar)."""
    r = wt.RECT()
    if dwm.DwmGetWindowAttribute(wt.HWND(int(w.wm_frame(), 16)), 9, ctypes.byref(r), ctypes.sizeof(r)) != 0:   # DWMWA_EXTENDED_FRAME_BOUNDS
        u32.GetWindowRect(wt.HWND(int(w.wm_frame(), 16)), ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom

def settle(root, ms=None):
    """Lets the card fade in and lay itself out."""
    end = time.time() + (guard_ui.DURATION['fade'] + 250 if ms is None else ms) / 1000
    while time.time() < end: root.update(); time.sleep(0.01)

def main():
    args = sys.argv[1:]
    folder = args[0]; os.makedirs(folder, exist_ok=True)
    opt = lambda name, default: args[args.index(name) + 1].split(',') if name in args else default
    only, modes, scales = opt('--only', None), opt('--modes', ['dark', 'light']), [int(s) for s in opt('--scales', ['100', '150'])]
    docs = '--docs' in args
    root = guard_ui.make_root()
    import tkinter as tk
    answers = {'warning': warning(), 'enough': enough(), 'enough5': enough(5), 'tight': tight(), 'split': two_spools(), 'unknown': unknown(), 'failed': failed()}
    for name in ('warning', 'enough', 'tight', 'split', 'unknown'):
        print(name, [r['status'] for r in answers[name]['rows']], answers[name]['worst'])
    saved = []
    for scale in scales:
        root.tk.call('tk', 'scaling', scale / 100 * 96 / 72)              # Tk's points and the card's pixels, as on a screen at this scale
        for mode in modes:
            t = guard_ui.THEMES[mode]; guard_ui.theme = lambda t=t: t
            k = scale / 100
            back = tk.Toplevel(root, bg=BACKDROP[mode]); back.overrideredirect(True)
            width, height = min(int(1500 * k), root.winfo_screenwidth() - 80), min(int(1100 * k), root.winfo_screenheight() - 80)   # a runner's screen is small
            back.geometry(f'{width}x{height}+40+40'); back.update()
            owner = int(back.wm_frame(), 16)
            guard_ui.studio_window = lambda pid=None: owner
            card = guard_ui.Card(root, act=lambda name, res, arg=None: None); card.empty_spool = 250

            def shot(name, window=None, framed=False):
                if only and name not in only: return
                settle(root)
                w = window or card.win
                if framed: x0, y0, x1, y1 = frame_of(w)
                else: x0, y0, x1, y1 = w.winfo_rootx(), w.winfo_rooty(), w.winfo_rootx() + w.winfo_width(), w.winfo_rooty() + w.winfo_height()
                m = int(MARGIN * k)
                path = os.path.join(folder, f'{name}-{mode}-{scale}.png')
                ImageGrab.grab((x0 - m, y0 - m, x1 + m, y1 + m)).save(path, optimize=True)
                saved.append(path); print(path, x1 - x0, 'x', y1 - y0)
                return path

            card.tab = 'check'
            card.show(answers['warning']); shot('warning')
            for key in ('preflight', 'spools', 'insights'): card.select(key); shot(f'warning-{key}')
            card.select('check'); card.tell('Copied: the table is on the clipboard.'); shot('warning-told')
            answers['warning']['nozzles'] = {'running': True}; card.select('nozzles'); shot('warning-nozzles-running')   # the Nozzles tab (guard_nozzle)
            answers['warning']['nozzles'] = nozzles(); card.select('nozzles'); shot('warning-nozzles')
            del answers['warning']['nozzles']
            import guard_tagcard
            card.select('tag'); shot('warning-tag-none')                       # the Tag tab: nothing read, then a tag of B4's spool, then a wait for one
            guard_tagcard.SEEN['scan'] = a_tag(); card.select('tag'); shot('warning-tag')
            guard_tagcard.SEEN['busy'] = guard_tagcard.LAY; card.select('tag'); shot('warning-tag-waiting')
            guard_tagcard.SEEN.update(scan=None, busy=None); card.tab = 'check'
            card.show(answers['enough']); shot('enough')
            card.show(answers['enough5'], brief=8); shot('enough-line')
            card.show(answers['tight']); shot('tight')
            card.show(answers['split']); shot('split')
            card.show(answers['unknown']); shot('unknown')
            card.show(answers['failed']); shot('failed')
            card.note('Self-test: the guard works', [(True, 'Bambu Studio 02.04.00.70 is installed, and its G-code is read.'), (True, 'The Bambu Lab H2D answered on the LAN in 0.4 s.'),
                                                       (None, f'The log is {os.path.join(fg.STATE_DIR, "guard.log")}.')], 'ok'); shot('note')
            card.note('The self-test found a problem', [(True, 'Bambu Studio 02.04.00.70 is installed.'), (False, 'The Bambu Lab H2D did not answer: is LAN only mode on?')], 'danger',
                      buttons=[('Try again', lambda: None), ('Open the log', lambda: None)]); shot('note-problem')
            card.line('Checking the spools on the Bambu Lab H2D…'); shot('checking')
            card.line(f'Bambu Filament Guard {fg.VERSION} is watching for sliced plates', 'ok'); shot('started')
            # The buttons as the mouse and the keyboard find them: Apply under the mouse, Copy pressed, Check again done with.
            card.show(answers['warning'])
            if not only or 'states' in only:
                settle(root)
                buttons = {b.cget('text'): b for b in guard_ui_widgets(card.win) if b.winfo_class() == 'Button'}
                buttons['Apply recommended'].event_generate('<Enter>'); buttons['Copy'].event_generate('<Enter>'); buttons['Copy'].event_generate('<ButtonPress-1>')
                buttons['Copy'].look.update(down=True); card._restyle(buttons['Copy']); card._off(buttons['Check again'], 'Checking…')
                buttons['Spools'].event_generate('<Enter>')
                shot('states')
            card.spot = (card.win.winfo_rootx(), card.win.winfo_rooty())
            card.ask_amount(answers['warning'], {'label': 'Ext', 'name': '', 'type': 'PETG', 'grams': 412.0, 'entered': 1.0}); shot('amount', card.asking, framed=True)
            if card.asking is not None and (not only or 'amount-focus' in only):
                save = next(b for b in guard_ui_widgets(card.asking) if b.winfo_class() == 'Button' and b.cget('text') == 'Save')
                save.focus_force(); settle(root, 150); shot('amount-focus', card.asking, framed=True)
            card.ask_amount(answers['warning'], {'label': 'C3', 'name': 'Bambu PLA Basic', 'type': 'PLA', 'grams': 110.0, 'reading': 110.0}, weigh=True); shot('weigh', card.asking, framed=True)
            card.close(); back.destroy(); root.update()
            if docs and mode == 'dark' and scale == 100:
                docs_pictures(root, tk)
    print(f'{len(saved)} pictures in {folder}')

def guard_ui_widgets(w):
    yield w
    for child in w.winfo_children(): yield from guard_ui_widgets(child)

def docs_pictures(root, tk):
    """docs/card-warning.png, card-enough.png and card-checking.png: dark, at 100 %, as the README describes them."""
    t = guard_ui.THEMES['dark']; guard_ui.theme = lambda: t
    back = tk.Toplevel(root, bg=BACKDROP['dark']); back.overrideredirect(True)
    back.geometry(f'{min(1500, root.winfo_screenwidth() - 80)}x{min(1100, root.winfo_screenheight() - 80)}+40+40'); back.update()
    owner = int(back.wm_frame(), 16); guard_ui.studio_window = lambda pid=None: owner
    card = guard_ui.Card(root, act=lambda name, res, arg=None: None); card.tab = 'check'
    for name, make in (('card-warning', lambda: card.show(warning())), ('card-enough', lambda: card.show(enough(5), brief=8)),
                       ('card-checking', lambda: card.line('Checking the spools on the Bambu Lab H2D…'))):
        make(); settle(root)
        w, m = card.win, MARGIN
        x0, y0 = w.winfo_rootx(), w.winfo_rooty()
        path = os.path.join(HERE, 'docs', name + '.png')
        ImageGrab.grab((x0 - m, y0 - m, x0 + w.winfo_width() + m, y0 + w.winfo_height() + m)).convert('RGB').save(path, optimize=True)
        print(path)
    card.close(); back.destroy(); root.update()

if __name__ == '__main__':
    main()
