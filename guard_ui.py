"""What the guard shows: the card inside Bambu Studio's window, and its icon in the notification area.

The card is a window of the guard that Bambu Studio's window owns: it is above that window and above nothing else,
moves, minimises and closes with it, follows its dark or light mode, and never takes the keyboard. After a slice it
sits in the bottom right corner of the preview, under the slicing result; when "Send print job" opens with a warning
standing, it sits beside that dialog. On Windows 11 it has round corners, a border in the theme's colour and the
system's shadow, and fades in.

The full card has tabs (Check, Before you print, Spools, Insights) and a row of buttons. Both are made from registries,
and the four tabs and the buttons of the guard are registered through the same calls as anything added to it, so that
another module adds a tab or a button without touching Card.show:

    register_tab(key, label, build, badge=None, order=50)
        build(parent, res, card): fills the frame `parent` with widgets, made with the drawing helpers below so that the
        tab looks like the card's own. It says "nothing to report" itself when its data is absent. An error in it is
        logged and the tab shows a line saying so.
        badge(res) -> (text, tone) or None: the small mark on the tab, a count or a symbol, in the tone's colour
        ('ok', 'warn', 'danger' or 'muted'). order: tabs are left to right by it (Check 10, Before you print 20, Spools 30,
        Insights 40). The same key again replaces the tab.
    register_button(key, label, action_name, show_when=None, tab=None)
        A button in the card's row. show_when(res) -> bool (always, when None); tab: only on the tab with this key (every
        tab, when None). It calls Guard.act(action_name, res, key of the tab showing). Buttons stand in the order they
        were registered, before "Check again". The one of key PRIMARY ("Apply recommended") is filled with the accent;
        the others are secondary.
    filament_guard.register_action(name, fn)
        fn(guard, res, arg) is what Guard.act does for that name (the guard's own names cannot be replaced).
    EXTENSIONS
        A list of module names, imported once, at the first full card; one that cannot be imported is logged and skipped. A
        module registers its tabs, buttons and actions when it is imported.

Drawing helpers, for a tab's build as for the card's own. Each draws in the frame it is given and returns its widget;
grid options (row=, column=, padx=, ...) put the widget in that frame's grid, and without them the caller places it.
Tones are 'ok', 'warn', 'danger' and 'muted'; colours are the tokens of card.t; a distance is card.px(n), n pixels at
100 % scaling (a multiple of SPACE: PAD and SIZE name them); text sizes are FONT's.

    card.section(parent, title, **grid)                    a section's heading
    card.pill(parent, text, tone, **grid)                  a word in a rounded pill tinted with its tone: a result, a level
    card.meter(parent, have, need, reserve, tone, **grid)  a spool against a need, in grams: the bar is the spool, the part
                                                           the need takes is in the tone's colour, what it needs beyond the
                                                           spool is paler, and a tick marks where the reserve starts. None
                                                           for what is not known: the bare track
    card.swatch(parent, colour, **grid)                    a filament's colour ('#RRGGBB') as a round swatch with a hairline
                                                           edge; anything else, a neutral one
    card.mark(parent, tone, size, kind, **grid)            the status mark: a drawn check, warning, cross or "i" (MARK_OF)
    card.bar(parent, share, tone, width, **grid)           a share from 0 to 1 as a rounded bar
    card.panel(parent, fill, **grid) -> Frame              a rounded panel ('raised', or a tone's tint 'ok_tint', ...) to
                                                           put widgets in, gridded in the Frame it returns
    card._label(parent, text, colour, size, bold, wrap, **grid) and card._button(parent, text, command, **grid)

Every widget a helper draws carries `drawn`, what it shows: ('pill', text, tone), ('meter', have, need, reserve, tone),
('swatch', colour), ('mark', kind, tone), ('bar', share, tone), ('tray', share, colour), ('button', kind),
('panel', fill), ('section', title).

Every colour, font, size, distance and duration of the card is a token below: THEMES (dark and light), SPACE, PAD,
SIZE, RADIUS, FONT, FAMILY and DURATION. tests/test_card_tabs.py checks that no hex colour, font family or pixel
figure stands in this file outside them, and that every pair in CONTRAST, a colour and what it stands on, meets WCAG AA
in both themes. The shapes are painted by guard_draw.py: Tk's canvas draws without anti-aliasing on Windows."""
import os, sys, time, ctypes, ctypes.wintypes as wt
import filament_guard as fg
import guard_draw as draw

# Colour tokens, for Bambu Studio's dark and light mode: its surfaces, its text colour and its green, the dark theme's
# accent; in the light theme the green is deepened, so that white text on it and the green on white meet AA.
#   surface: the card; raised: panels and secondary buttons; hover, pressed: a button under the mouse, pressed;
#   border: hairline edges; divider: the rule under the tabs; track: the empty part of a meter, a bar or a ring.
#   text, muted: text and secondary text; link.
#   accent (+ _hover, _pressed): the primary button, the tab indicator, a full ring; on_accent: text on it; focus: the
#   keyboard's ring, in the text's colour as Windows 11 draws it.
#   The tints of the tones are fills under words: the banner of a card, pills. muted_tint is apart from raised, so that a
#   pill shows on a panel.
#   ok, warn, danger, muted as tones: solid (marks, meters, words on the surface); _text: words on the tone's _tint
#   (pills, the banner); badge_text: text and glyphs on a solid tone.
#   meter_have: a spool beyond what the print takes; short: what a print needs beyond the spool; tick: the reserve tick.
#   tab_on: a tab under the mouse; tab_off: a tab; tab_rule: the indicator under the tab that shows.
THEMES = {
    'dark': {'surface': '#1E1E22', 'raised': '#2D2D31', 'hover': '#3A3A40', 'pressed': '#45454D', 'border': '#4C4C55', 'divider': '#34343A', 'track': '#3A3A40',
             'text': '#EFEFF0', 'muted': '#ADADB3', 'link': '#3DCB73',
             'accent': '#00AE42', 'accent_hover': '#22C25F', 'accent_pressed': '#009A3A', 'on_accent': '#08130C', 'focus': '#EFEFF0',
             'ok': '#00AE42', 'warn': '#F5A623', 'danger': '#F7666C',
             'ok_text': '#4BD884', 'warn_text': '#FFC266', 'danger_text': '#FF8A8F', 'muted_text': '#EFEFF0',
             'ok_tint': '#193527', 'warn_tint': '#403422', 'danger_tint': '#412A2E', 'muted_tint': '#3A3A40', 'badge_text': '#1E1E22',
             'meter_have': '#6E6E78', 'short': '#7C3A3E', 'tick': '#EFEFF0', 'tab_on': '#3A3A40', 'tab_off': '#1E1E22', 'tab_rule': '#00AE42'},
    'light': {'surface': '#FFFFFF', 'raised': '#F5F5F7', 'hover': '#EBEBEE', 'pressed': '#DCDCE0', 'border': '#C4C4CA', 'divider': '#E6E6EA', 'track': '#E3E3E8',
              'text': '#262E30', 'muted': '#61616A', 'link': '#00733A',
              'accent': '#007F38', 'accent_hover': '#007232', 'accent_pressed': '#00652C', 'on_accent': '#FFFFFF', 'focus': '#262E30',
              'ok': '#007F38', 'warn': '#B45309', 'danger': '#C62828',
              'ok_text': '#006B2F', 'warn_text': '#924006', 'danger_text': '#A51F1F', 'muted_text': '#262E30',
              'ok_tint': '#E6F2EB', 'warn_tint': '#F8EEE6', 'danger_tint': '#F9EAEA', 'muted_tint': '#EBEBEE', 'badge_text': '#FFFFFF',
              'meter_have': '#A9A9B2', 'short': '#EBB4B4', 'tick': '#262E30', 'tab_on': '#EBEBEE', 'tab_off': '#FFFFFF', 'tab_rule': '#007F38'},
}
TONE_NAMES = ('ok', 'warn', 'danger', 'muted')
TEXT, LARGE, MARK = 4.5, 3.0, 3.0      # WCAG AA: text, large text (FONT['title'] and up), and marks, bars and rings
# Each colour the card draws with, on what it is drawn on, and the contrast it must have there (checked in both themes).
CONTRAST = ([(fg_, bg, TEXT) for fg_ in ('text', 'muted') for bg in ('surface', 'raised', 'hover') + tuple(f'{tone}_tint' for tone in TONE_NAMES)]
            + [('text', 'pressed', TEXT), ('text', 'tab_on', TEXT)]
            + [(fg_, bg, TEXT) for fg_ in ('link', 'ok', 'warn', 'danger') for bg in ('surface', 'raised')]
            + [('on_accent', bg, TEXT) for bg in ('accent', 'accent_hover', 'accent_pressed')]
            + [(f'{tone}_text', f'{tone}_tint', TEXT) for tone in TONE_NAMES] + [('badge_text', tone, TEXT) for tone in TONE_NAMES]
            + [(tone, bg, MARK) for tone in TONE_NAMES for bg in ('surface', 'raised', 'track', f'{tone}_tint')]
            + [('accent', 'surface', MARK), ('accent', 'raised', MARK), ('accent', 'muted_tint', MARK), ('focus', 'surface', MARK), ('tab_rule', 'surface', MARK), ('tick', 'track', MARK),
               ('tick', 'surface', MARK)])
STATUS_LOOK = {'OK': ('Enough', 'ok'), 'TIGHT': ('Tight', 'warn'), 'SPLIT': ('Needs two spools', 'warn'), 'UNKNOWN': ('Unknown', 'muted'),
               'SHORT': ('Not enough', 'danger'), 'MISSING': ('Not loaded', 'danger'), 'COLOUR': ('Colour not loaded', 'danger')}
MARK_OF = {'ok': 'check', 'warn': 'warning', 'danger': 'cross', 'muted': 'info'}     # the mark of each tone: its shape says it without the colour
# Distances, in pixels at 100 % scaling (Card.px scales them): a 4-pixel grid.
SPACE = 4
PAD = {'xxs': SPACE // 2, 'xs': SPACE, 'sm': 2 * SPACE, 'md': 3 * SPACE, 'lg': 4 * SPACE, 'xl': 5 * SPACE, 'xxl': 6 * SPACE}
SIZE = {'hairline': 1, 'control': 7 * SPACE, 'tab': 8 * SPACE, 'close': 6 * SPACE, 'focus': PAD['xxs'], 'focus_gap': 1, 'indicator': 3,
        'mark': 7 * SPACE, 'mark_line': 4 * SPACE, 'brand': 3 * SPACE, 'swatch': 4 * SPACE, 'pill': 5 * SPACE, 'badge': 9 * PAD['xxs'],
        'meter': 22 * SPACE, 'meter_bar': 3 * PAD['xxs'], 'meter_tick': 4 * SPACE, 'tick': PAD['xxs'], 'bar': 40 * SPACE, 'bar_h': 3 * PAD['xxs'],
        'tray': 11 * SPACE, 'tray_ring': SPACE, 'tray_gap': PAD['xxs'], 'tray_item': 35 * SPACE, 'spin_w': 3, 'lift': 12 * SPACE,
        'alone_right': 12 * SPACE, 'alone_top': 18 * SPACE}
RADIUS = {'control': SPACE, 'panel': 2 * SPACE}
# Text: sizes in points (Tk scales them), and the families, the first of each that is installed: Windows 11's Segoe UI
# Variable, in its optical sizes, else Segoe UI.
FONT = {'small': 9, 'body': 10, 'heading': 12, 'title': 14}
FAMILY = {'text': ('Segoe UI Variable Text', 'Segoe UI'), 'text_strong': ('Segoe UI Variable Text Semibold', 'Segoe UI Semibold'),
          'small': ('Segoe UI Variable Small', 'Segoe UI'), 'small_strong': ('Segoe UI Variable Small Semibol', 'Segoe UI Semibold'),
          'display': ('Segoe UI Variable Display Semib', 'Segoe UI Semibold')}       # GDI's names, cut at 31 characters
DURATION = {'fade': 160, 'frame': 16, 'spin': 60}       # milliseconds: the fade in, one step of it, one step of the turning ring
SPIN_STEPS = 12                                         # pictures in one turn of the ring of "Checking…"
WRAP = 620                              # where the card's long lines wrap, in pixels at 100 %
WRAP_LINE = 520                         # the one-line card's line
WRAP_DIALOG = 420                       # the amount window's
FIELD_CHARS = 10                        # the amount window's fields, in characters
SPOT = (200, 200)                       # where the amount window goes when no card has been placed
PER_ROW = 5                             # buttons in a row of the card's bar before it starts another
PRIMARY = 'apply'                       # the key of the card's one primary button
RESTOCK_SOON = 7                        # days left of a spool from which the Insights tab calls its restock a warning
RESTOCK_SCALE = 30                      # the days a full restock bar stands for
SPOOL_G = 1000.0                        # a spool's full weight where the printer does not report it, for the ring of the Spools tab
AMS_TRAYS = 4                           # the trays of an AMS unit, shown on the Spools tab, empty or not
IMAGES = 600                            # pictures a card keeps before a new card starts afresh
TONES = {'danger': 'danger', 'warn': 'warn', 'info': 'muted', 'ok': 'ok', 'muted': 'muted'}     # a level of a finding as a tone
LEVELS = ('danger', 'warn', 'info')     # the levels of a finding, worst first
CARD_RIGHT, CARD_BOTTOM = 90, 56        # the card's distance from the right and bottom edge of Bambu Studio's window (pixels at 100 %):
                                        # in line with the "Slicing Result" panel above it, clear of the two layer sliders
ICON = {'size': 64, 'rim': 3, 'hole': 13, 'hub': 24, 'line': 4}     # the notification area's icon, in its own pixels
# Tk on Windows draws a dotted rectangle in a button's text colour one pixel inside it (a screen pixel, at any scale)
# while the button has the keyboard. The focus ring is laid out around that row: on it where the ring is of the text's
# colour (the row then cannot be told from the ring), outside it where the text is of the card's colour (the primary).
TK_FOCUS_ROW = 1
ROUND = getattr(sys, 'getwindowsversion', lambda: None)() is not None and sys.getwindowsversion().build >= 22000   # Windows 11: round corners and a border of its own
u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32


def theme():
    """Bambu Studio's own colour mode (Preferences > Dark Mode); Windows' where that cannot be read."""
    try: return THEMES['dark' if str(fg.bs_conf().get('app', {}).get('dark_color_mode')) == '1' else 'light']
    except (OSError, ValueError): pass
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r'Software\Microsoft\Windows\CurrentVersion\Themes\Personalize') as k:
            return THEMES['light' if winreg.QueryValueEx(k, 'AppsUseLightTheme')[0] else 'dark']
    except OSError: return THEMES['light']

def when_text(res):
    """'at 14:32' for an answer whose check (res['at']) is more than a minute old, with the day ('on 23 Nov at 14:32')
    when that was not today; '' for one as it comes. A card made from an old answer says when the printer reported its
    spools, not "now": hours-old amounts once read as what the printer "reports now"."""
    at = res.get('at')
    if not at or time.time() - at < 60: return ''
    when = time.localtime(at)
    return time.strftime('at %H:%M' if when[:3] == time.localtime()[:3] else 'on %d %b at %H:%M', when)

def counted_now(res, tray):
    """The grams the guard counts for a tray now: its entry in the ledger (state.json, 'spools': guard_ledger), read when
    asked. None when there is none, it is out of date, or it cannot be read. The row of a card holds what was counted
    when the card was made: the amount window started from that, and Save wrote it back over every print counted since."""
    try: entry = fg.load_state().get('spools', {}).get(res['printer']['serial'], {}).get(tray['label']) if res else None
    except (OSError, TypeError, KeyError, AttributeError): return None
    grams = entry.get('grams') if isinstance(entry, dict) and not entry.get('stale') else None
    return grams if isinstance(grams, (int, float)) and not isinstance(grams, bool) else None

def last_counted(res, tray):
    """What the guard counted last for a tray whose entry in the ledger is out of date, and what made it so
    (guard_ledger.lapse keeps both): (grams, why), why '' where none was kept. None when the tray has no such entry or
    it cannot be read. The amount window of such a tray opened empty, and that figure was nowhere to be seen."""
    try: entry = fg.load_state().get('spools', {}).get(res['printer']['serial'], {}).get(tray['label']) if res else None
    except (OSError, TypeError, KeyError, AttributeError): return None
    grams = entry.get('grams') if isinstance(entry, dict) and entry.get('stale') else None
    if isinstance(grams, bool) or not isinstance(grams, (int, float)) or not 0 <= grams < float('inf'): return None
    return grams, entry['why'] if isinstance(entry.get('why'), str) else ''

def swatch(colour, t):
    """The colour of the swatch before a row: the filament's own when it is '#RRGGBB', else the theme's neutral one. The
    G-code's text was passed on as it came, and one Tk refuses (five digits, a name it does not know) raised inside
    show(), after the window was made: that warning never showed."""
    return colour if isinstance(colour, str) and len(colour) == 7 and colour[0] == '#' and all(c in '0123456789abcdefABCDEF' for c in colour[1:]) else t['raised']

def amounts_text(res):
    """Whose the amounts under "Has" are, for the rows shown, as the footnote's clause ('; the amounts are ...', or '' when
    no row has one): "the AMS's estimate" stood under amounts entered by hand too, and for a printer without an AMS."""
    known = {t['label']: t for r in res['rows'] for t in r['trays'] if t['grams'] is not None}
    tagged = [label for label, t in known.items() if t.get('entered') and t.get('source') == 'tag']
    typed = [label for label, t in known.items() if t.get('entered') and label not in tagged]; read = [label for label in known if label not in typed + tagged]
    whose = "the printer's" if any(label.startswith('Ext') for label in read) else "the AMS's"
    own = ', '.join(f"{' and '.join(labels)}: {how}" for labels, how in ((typed, 'entered by hand'), (tagged, "read from the spool's tag")) if labels)
    if read: return f'; the amounts are {whose} estimate' + (f', but for {own}, less the prints since' if own else '')
    if typed and tagged: return f'; the amounts are not the printer\'s ({own}), less the prints since'
    return "; the amounts are the ones read from the spools' tags, less the prints since" if tagged else '; the amounts are the ones entered by hand, less the prints since' if typed else ''

def tone_of(res):
    return 'muted' if res['error'] else {0: 'ok', 1: 'muted', 2: 'warn', 3: 'warn', 4: 'danger'}[fg.SEVERITY[res['worst']]]

def number(x):
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else None

def have_of(row):
    """The grams a row's meter holds: the spools its 'use' names together (two for "needs two spools"), else its fullest."""
    grams = {t['label']: number(t.get('grams')) for t in row.get('trays') or [] if number(t.get('grams')) is not None}
    used = (row.get('use') or {}).get('trays') or []
    if len(used) > 1 and all(label in grams for label in used): return sum(grams[label] for label in used)
    return number(row.get('best'))

_fonts = set()
def installed_fonts(widget):
    """The font families Tk can use here, read once."""
    if not _fonts: _fonts.update(widget.tk.splitlist(widget.tk.call('font', 'families')))
    return _fonts


# ---------------------------------------------------------------- Bambu Studio's windows

def top_windows():
    """[(handle, process id, class, title)] of the visible top-level windows."""
    out = []
    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def each(h, _):
        if u32.IsWindowVisible(h):
            title, cls, pid = ctypes.create_unicode_buffer(400), ctypes.create_unicode_buffer(80), wt.DWORD()
            u32.GetWindowTextW(h, title, 400); u32.GetClassNameW(h, cls, 80); u32.GetWindowThreadProcessId(h, ctypes.byref(pid))
            out.append((h, pid.value, cls.value, title.value))
        return True
    u32.EnumWindows(each, 0)
    return out

def studio_windows(windows=None):
    """{process id: handle of the main window} of the Bambu Studio copies that are running."""
    return {pid: h for h, pid, cls, title in (windows or top_windows()) if cls.startswith('wxWindow') and title.endswith('BambuStudio')}

def studio_window(pid=None):
    """The handle of Bambu Studio's main window (of the copy with this process id, when it has one), or None."""
    found = studio_windows()
    return found.get(pid) or next(iter(found.values()), None)

def visible(hwnd):
    return bool(hwnd) and bool(u32.IsWindow(wt.HWND(hwnd))) and bool(u32.IsWindowVisible(wt.HWND(hwnd)))

def process_path(pid):
    k32.OpenProcess.restype = wt.HANDLE; k32.CloseHandle.argtypes = (wt.HANDLE,)
    k32.QueryFullProcessImageNameW.argtypes = (wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD))
    h = k32.OpenProcess(0x1000, False, pid)                                  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h: return ''
    buf, n = ctypes.create_unicode_buffer(1024), wt.DWORD(1024)
    ok = k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)); k32.CloseHandle(h)
    return buf.value if ok else ''

_send_titles = {}
def send_titles(pid):
    """The title of Bambu Studio's "Send print job" dialog: in English, and in the language Bambu Studio is set to,
    read from its own translation file, so the dialog is found in every language."""
    if pid not in _send_titles:
        titles = {'Send print job'}
        try:
            import gettext
            lang = str(fg.bs_conf().get('app', {}).get('language', ''))
            folder = os.path.join(os.path.dirname(process_path(pid)), 'resources', 'i18n')
            for name in dict.fromkeys((lang, lang.lower(), lang.replace('_', '-'), lang[:2])):
                mo = os.path.join(folder, name, 'BambuStudio.mo')
                if name and os.path.exists(mo):
                    with open(mo, 'rb') as f: titles.add(gettext.GNUTranslations(f).gettext('Send print job'))
                    break
        except (OSError, ValueError): pass
        _send_titles[pid] = titles
    return _send_titles[pid]

def send_dialogs():
    """{handle: process id} of the "Send print job" dialogs of Bambu Studio that are open now."""
    windows = top_windows(); studios = studio_windows(windows)
    return {h: pid for h, pid, cls, title in windows if pid in studios and cls == '#32770' and title in send_titles(pid)}

class MONITORINFO(ctypes.Structure):                    # defined once: made inside work_area, each call left a class and its pointer type behind for good
    _fields_ = [('cbSize', wt.DWORD), ('rcMonitor', wt.RECT), ('rcWork', wt.RECT), ('dwFlags', wt.DWORD)]

def work_area(hwnd):
    """The usable rectangle of the screen a window is on."""
    u32.MonitorFromWindow.restype = wt.HANDLE; u32.MonitorFromWindow.argtypes = (wt.HWND, wt.DWORD)
    u32.GetMonitorInfoW.argtypes = (wt.HANDLE, ctypes.POINTER(MONITORINFO))
    mi = MONITORINFO(); mi.cbSize = ctypes.sizeof(MONITORINFO)
    u32.GetMonitorInfoW(u32.MonitorFromWindow(wt.HWND(hwnd), 2), ctypes.byref(mi))       # MONITOR_DEFAULTTONEAREST
    return mi.rcWork

DWMWA_USE_IMMERSIVE_DARK_MODE, DWMWA_WINDOW_CORNER_PREFERENCE, DWMWA_BORDER_COLOR, DWMWA_CAPTION_COLOR, DWMWA_TEXT_COLOR, DWMWCP_ROUND = 20, 33, 34, 35, 36, 2

def dwm(hwnd, attribute, value):
    """Sets one of Windows' desktop window manager's attributes of a window. Windows 10 knows no round corners or border
    colour: the call fails there, quietly, and the window keeps its square look."""
    try:
        v = ctypes.c_int(value)
        return ctypes.windll.dwmapi.DwmSetWindowAttribute(wt.HWND(hwnd), attribute, ctypes.byref(v), ctypes.sizeof(v)) == 0
    except (AttributeError, OSError): return False

def colorref(colour):
    r, g, b = draw.channels(colour)
    return r | g << 8 | b << 16


# ---------------------------------------------------------------- tabs and buttons: what the card is made from (see the top of this file)

TABS, BUTTONS, EXTENSIONS, _loaded = {}, {}, [], set()
EXTENSIONS.append('guard_nozzle')                 # the Nozzles tab: print time and filament of each nozzle size (issue 17)
EXTENSIONS.append('guard_tagcard')                # the Tag tab: a spool's own OpenTag3D tag (issue 30)

def register_tab(key, label, build, badge=None, order=50):
    """A tab of the full card: build(parent, res, card) fills its frame, badge(res) -> (text, tone) or None marks it."""
    TABS[key] = {'label': label, 'build': build, 'badge': badge, 'order': order}

def register_button(key, label, action_name, show_when=None, tab=None):
    """A button of the card's row: pressed, it calls Guard.act(action_name, res, key of the tab showing)."""
    BUTTONS[key] = {'label': label, 'action': action_name, 'show_when': show_when, 'tab': tab}

def load_extensions():
    """Imports the modules of EXTENSIONS that were not yet, once each: a module that cannot be imported is logged, and the card goes on without it."""
    import importlib
    for name in list(EXTENSIONS):
        if name in _loaded: continue
        _loaded.add(name)
        try: importlib.import_module(name)
        except Exception as e: fg.log(f'the card extension {name} could not be loaded ({e.__class__.__name__}: {e})')

def tabs_of():
    return sorted(TABS.items(), key=lambda kv: kv[1]['order'])

def wanted(button, res):
    """Whether a registered button shows for this answer; one whose test fails does not, and the card goes on."""
    try: return button['show_when'] is None or bool(button['show_when'](res))
    except Exception as e: fg.log(f"a card button's test failed ({e.__class__.__name__}: {e})"); return False

def badge_of(tab, res):
    """(text, tone) of a tab's mark, or None: a badge that fails is no badge."""
    try: mark = tab['badge'](res) if tab['badge'] else None
    except Exception as e: fg.log(f"a tab's badge failed ({e.__class__.__name__}: {e})"); return None
    return (str(mark[0]), TONES.get(mark[1], 'muted')) if mark and mark[0] not in (None, '') else None

def more_text(res):
    """The footnote's words on plates not checked at "Send print job", and on an answer made earlier."""
    n = res.get('unchecked') or 0                                        # at "Send print job", of a project with more plates than are checked there
    more = (f" {n} older plate{'s' if n != 1 else ''} of the project {'were' if n != 1 else 'was'} not checked: "
            f'at "Send print job" only the {fg.SEND_MOST} sliced last are.' if n else '')
    if when_text(res): more += ' "Check again" asks the printer now.'
    return more


# ---------------------------------------------------------------- the card

# How each kind of button looks, by THEMES token: fill at rest, under the mouse, pressed (None: what it stands on); its
# text; its edge. A quiet button (a tab, the ✕) shows its fill only under the mouse, and its text turns to 'text' there.
BUTTON = {'primary': ('accent', 'accent_hover', 'accent_pressed', 'on_accent', None),
          'secondary': ('raised', 'hover', 'pressed', 'text', 'border'),
          'tab': (None, 'tab_on', 'pressed', 'muted', None),
          'tab_on': (None, 'tab_on', 'pressed', 'text', None),
          'close': (None, 'hover', 'pressed', 'muted', None)}
QUIET = ('tab', 'close')

class Card:
    """One card at a time; each newer answer replaces it. act(name, res, arg) is told what its buttons ask for:
    'recheck', 'ignore', 'details', 'amount' with arg (tray, grams or None), 'weigh' with arg (tray, grams, told), 'asked'
    with the tray a weigh-in is offered for, and 'spool' with the empty spool's weight typed in the amount window.
    told(why) is what a weigh-in's window waits for, open: called on the Tk thread once the printer was asked, with ''
    when the weigh-in is kept and else with why it is not; False from it means that the window has gone meanwhile.
    empty_spool is the weight that window starts with. alone: the card of a guard that is not the watcher."""
    def __init__(self, root, act=None, on_close=None):
        self.root, self.win, self.act, self.on_close = root, None, act or (lambda *a: None), on_close
        self.owner, self.beside, self.spot, self.held = None, None, None, False
        self.empty_spool, self.alone = fg.DEFAULTS['empty_spool_g'], False
        self.asking, self.asked = None, None                                 # the amount window that is open, if one is, and what it asks (tray, weigh): one at a time, and it goes with its card
        self.one_line = False                                                # the card open is one line, which a new line may replace
        self.closes_after = 0                                                # seconds the open card stays once it is on screen; 0 = until closed
        self.tab, self.res = 'check', None                                   # the tab last used (kept for the session), and the answer the full card shows
        self.strip = self.body = self.actions = self.told = None             # the parts of the full card that change with its tab
        self.k, self.fonts, self.images = 1.0, set(), {}                     # the screen's scale (1.0 at 100 %), the font families there, the pictures drawn
        self.t = THEMES['light']                                             # the theme of the card open (read anew for each card)

    def is_open(self):
        return bool(self.win and self.win.winfo_exists())

    def _unask(self):
        """Closes the amount window with the card it came from: it belonged to nothing, and stayed topmost over every
        program after the card and Bambu Studio had gone."""
        if self.asking is not None and self.asking.winfo_exists(): self.asking.destroy()
        self.asking = None

    def close(self):
        self._unask()
        if self.is_open(): self.win.destroy()
        self.win = None
        if self.on_close: self.on_close()

    def follow(self):
        """Keeps the card in its place while the window it belongs to moves or resizes; closes it with that window."""
        if not self.is_open() or not self.owner: return
        owner = wt.HWND(self.owner)
        if not visible(self.owner): self.close(); return
        if u32.IsIconic(owner): return
        if self.held: self.held = False; self._attach(); return
        scale = self.win.winfo_fpixels('1i') / 96.0
        w, h = self.win.winfo_reqwidth(), self.win.winfo_reqheight()
        if self.beside:                                                      # beside the dialog: right of it, left of it when the screen ends there
            r, area, gap = wt.RECT(), work_area(self.owner), int(PAD['md'] * scale)
            u32.GetWindowRect(owner, ctypes.byref(r))
            x = r.right + gap if r.right + gap + w <= area.right else r.left - gap - w
            spot = (max(area.left, x), max(area.top, min(r.top, area.bottom - h)))
        else:                                                                # in the bottom right corner of the main window, and on the screen that window is on:
            r, p, area = wt.RECT(), wt.POINT(), work_area(self.owner)        # put by the corner alone, a card larger than the window had its header, ✕ and headline off the screen
            u32.GetClientRect(owner, ctypes.byref(r)); p.x, p.y = r.right, r.bottom; u32.ClientToScreen(owner, ctypes.byref(p))
            x, y = p.x - int(CARD_RIGHT * scale) - w, p.y - int(CARD_BOTTOM * scale) - h
            spot = (max(area.left, min(x, area.right - w)), max(area.top, min(y, area.bottom - h)))
        if spot != self.spot: self.spot = spot; self.win.geometry(f'+{spot[0]}+{spot[1]}')

    # -- measures, fonts and pictures
    def px(self, n):
        """n pixels at 100 % scaling, in this screen's pixels."""
        return int(round(n * self.k))

    def _screen(self, w):
        """Reads the scale and the fonts of the screen a window of the card is on."""
        self.k = w.winfo_fpixels('1i') / 96.0
        self.fonts = installed_fonts(w)

    def _font(self, size=FONT['body'], bold=False, underline=False):
        """A font of FAMILY for a size of FONT: the display face from the title's size up, the small one at the small
        size; bold is semibold."""
        role = 'display' if size >= FONT['title'] else ('small' if size <= FONT['small'] else 'text') + ('_strong' if bold else '')
        family = next((f for f in FAMILY[role] if f in self.fonts), FAMILY[role][-1])
        return (family, size) + (('underline',) if underline else ())

    def _measure(self, widget, font, text):
        return int(widget.tk.call('font', 'measure', font, text))

    def _linespace(self, widget, font):
        return int(widget.tk.call('font', 'metrics', font, '-linespace'))

    def _bg(self, widget):
        """The colour a widget is filled with, as '#RRGGBB' (what a picture drawn on it is blended into)."""
        colour = str(widget['bg'])
        if len(colour) == 7 and colour[0] == '#': return colour
        levels = widget.winfo_rgb(colour) if colour else None
        return draw.hexc(*(v / 257 for v in levels)) if levels else self.t['surface']

    def _image(self, key, make, master):
        """The picture make() paints (guard_draw), as a Tk image, drawn once for the card and kept."""
        img = self.images.get(key)
        if img is None:
            import tkinter as tk
            w, h, fills, patches = make()
            img = self.images[key] = tk.PhotoImage(master=master, width=w, height=h)
            for colour, x0, y0, x1, y1 in fills: img.put(colour, to=(x0, y0, x1, y1))
            for rows, x, y in patches: img.put(rows, to=(x, y))
        return img

    def _picture(self, parent, image, drawn, **grid):
        import tkinter as tk
        l = tk.Label(parent, image=image, text='', bg=self._bg(parent), bd=0, padx=0, pady=0, highlightthickness=0)
        l.drawn = drawn
        if grid: l.grid(**grid)
        return l

    # -- drawing helpers (see the top of this file)
    def _label(self, parent, text, colour='text', size=FONT['body'], bold=False, wrap=0, **grid):
        import tkinter as tk
        l = tk.Label(parent, text=text, bg=parent['bg'], fg=self.t[colour], font=self._font(size, bold), justify='left', anchor='w', wraplength=self.px(wrap),
                     bd=0, padx=0, pady=0, highlightthickness=0)
        grid.setdefault('sticky', 'w'); l.grid(**grid); return l

    def section(self, parent, title, **grid):
        """A section's heading."""
        l = self._label(parent, title, 'text', FONT['body'], True, **grid)
        l.drawn = ('section', title)
        return l

    def pill(self, parent, text, tone='muted', **grid):
        """A word in a rounded pill of its tone's tint, in the tone's text colour: a result, a level."""
        import tkinter as tk
        t, tone, bg = self.t, TONES.get(tone, 'muted'), self._bg(parent)
        font = self._font(FONT['small'], True)
        w, h, fill = self._measure(parent, font, text) + 2 * self.px(PAD['sm']), self.px(SIZE['pill']), t[tone + '_tint']
        l = tk.Label(parent, text=text, font=font, fg=t[tone + '_text'], bg=bg, bd=0, padx=0, pady=0, highlightthickness=0, compound='center',
                     image=self._image(('pill', w, h, fill, bg), lambda: draw.rounded(w, h, h, fill, bg), parent))
        l.drawn, l.fill = ('pill', text, tone), fill
        if grid: l.grid(**grid)
        return l

    def badge(self, parent, text, tone, **grid):
        """A tab's mark: a count or a symbol in a small pill filled with its tone."""
        import tkinter as tk
        t, tone, bg = self.t, TONES.get(tone, 'muted'), self._bg(parent)
        font, h = self._font(FONT['small'], True), self.px(SIZE['badge'])
        w = max(h, self._measure(parent, font, text) + 2 * self.px(PAD['xs']))
        l = tk.Label(parent, text=text, font=font, fg=t['badge_text'], bg=t[tone], bd=0, padx=0, pady=0, highlightthickness=0, compound='center',
                     image=self._image(('badge', w, h, t[tone], bg), lambda: draw.rounded(w, h, h, t[tone], bg), parent))
        l.drawn, l.fill = ('badge', text, tone), t[tone]
        if grid: l.grid(**grid)
        return l

    def mark(self, parent, tone='muted', size=SIZE['mark'], kind=None, **grid):
        """The status mark of a tone (MARK_OF), or of kind: 'check', 'warning', 'cross', 'info' or 'dash'."""
        t, tone = self.t, TONES.get(tone, 'muted')
        kind, s, bg = kind or MARK_OF[tone], self.px(size), self._bg(parent)
        img = self._image(('mark', s, kind, t[tone], t['badge_text'], bg), lambda: draw.mark(s, kind, t[tone], t['badge_text'], bg), parent)
        return self._picture(parent, img, ('mark', kind, tone), **grid)

    def spinner(self, parent, **grid):
        """The turning ring of a check under way: the accent's arc on a ring of the border's colour (the banner it stands
        on is of the track's)."""
        t, s, bg = self.t, self.px(SIZE['mark']), self._bg(parent)
        width = max(1, self.px(SIZE['spin_w']))
        frames = [self._image(('spin', s, i, t['accent'], t['border'], bg), lambda i=i: draw.spinner(s, i, SPIN_STEPS, t['accent'], t['border'], bg, width), parent)
                  for i in range(SPIN_STEPS)]
        l = self._picture(parent, frames[0], ('mark', 'spinner', 'muted'), **grid)
        def turn(i):
            if not l.winfo_exists(): return
            l.configure(image=frames[i % SPIN_STEPS]); (self.root or l).after(DURATION['spin'], lambda: turn(i + 1))
        (self.root or l).after(DURATION['spin'], lambda: turn(1))
        return l

    def swatch(self, parent, colour, **grid):
        """A filament's colour as a round swatch with a hairline edge."""
        t, s, bg = self.t, self.px(SIZE['swatch']), self._bg(parent)
        c = swatch(colour, t)
        img = self._image(('swatch', s, c, t['border'], bg), lambda: draw.disc(s, c, bg, t['border']), parent)
        return self._picture(parent, img, ('swatch', c), **grid)

    def tray(self, parent, share, colour, tone='ok', **grid):
        """A tray as the AMS shows it: the spool's colour inside a ring as full as the spool (share 0 to 1; None: unknown)."""
        t, s, bg = self.t, self.px(SIZE['tray']), self._bg(parent)
        c, ring = swatch(colour, t), t['accent'] if tone == 'ok' else t[TONES.get(tone, 'muted')]
        share = None if number(share) is None else max(0.0, min(1.0, share))
        img = self._image(('tray', s, share, c, ring, bg), lambda: draw.ring(s, share, ring, t['track'], c, bg, self.px(SIZE['tray_ring']), self.px(SIZE['tray_gap']), t['border']), parent)
        return self._picture(parent, img, ('tray', share, c), **grid)

    def meter(self, parent, have, need, reserve=None, tone='ok', **grid):
        """A spool against a need, in grams (see the top of this file)."""
        t, tone, bg = self.t, TONES.get(tone, 'muted'), self._bg(parent)
        have, need, reserve = number(have), number(need), number(reserve)
        w, h, bar_h, tick = self.px(SIZE['meter']), self.px(SIZE['meter_tick']), self.px(SIZE['meter_bar']), max(1, self.px(SIZE['tick']))
        top = max([x for x in (have, need) if x is not None] or [0.0])
        img = self._image(('meter', w, h, have, need, reserve, tone, bg),
                          lambda: draw.meter(w, h, bar_h, have, need, reserve, top, t['track'], t['meter_have'], t[tone], t['short'], t['tick'], bg, tick), parent)
        return self._picture(parent, img, ('meter', have, need, reserve, tone), **grid)

    def bar(self, parent, share, tone='ok', width=SIZE['bar'], **grid):
        """A share from 0 to 1 as a rounded bar."""
        t, tone, bg = self.t, TONES.get(tone, 'muted'), self._bg(parent)
        share, w, h = number(share), self.px(width), self.px(SIZE['bar_h'])
        img = self._image(('bar', w, h, share, tone, bg), lambda: draw.bar(w, h, share or 0.0, t[tone], t['track'], bg), parent)
        return self._picture(parent, img, ('bar', share, tone), **grid)

    def panel(self, parent, fill='raised', pad=PAD['md'], **grid):
        """A rounded panel of the token fill: returns the frame to put its widgets in. Its rounded back is drawn for the
        size it ends up, each time that changes."""
        import tkinter as tk
        t, bg = self.t, self._bg(parent)
        outer = tk.Frame(parent, bg=bg, bd=0, highlightthickness=0)
        back = tk.Label(outer, text='', bg=bg, bd=0, padx=0, pady=0, highlightthickness=0)
        back.place(x=0, y=0, relwidth=1, relheight=1)
        inner = tk.Frame(outer, bg=t[fill], bd=0, highlightthickness=0)
        inner.grid(row=0, column=0, sticky='nsew', padx=self.px(pad), pady=self.px(pad))
        outer.columnconfigure(0, weight=1); outer.rowconfigure(0, weight=1)
        r, colour = self.px(RADIUS['panel']), t[fill]
        def drawn(event):
            w, h = event.width, event.height
            if w > 1 and h > 1: back.configure(image=self._image(('panel', w, h, r, colour, bg), lambda: draw.rounded(w, h, r, colour, bg), outer))
        outer.bind('<Configure>', drawn)
        back.lower()
        outer.drawn = inner.drawn = back.drawn = ('panel', fill)
        if grid: outer.grid(**grid)
        return inner

    def _button(self, parent, text, command, focus=False, kind='secondary', **grid):
        """A button of a kind of BUTTON, drawn for its state: at rest, under the mouse, pressed, done with ("Checking…"),
        and with the keyboard's ring. focus: a button of a window that takes the keyboard (the amount window), reached by
        Tab and pressed by Return; the card's own never take the focus."""
        import tkinter as tk
        bg = self._bg(parent)
        b = tk.Button(parent, text=text, command=command, bg=bg, activebackground=bg, relief='flat', overrelief='flat', bd=0, padx=0, pady=0, highlightthickness=0,
                      compound='center', takefocus=1 if focus else 0, font=self._font(FONT['body'], kind in ('primary', 'tab_on')))
        b.look = {'kind': kind, 'bg': bg, 'focusable': focus, 'hover': False, 'down': False, 'focus': False, 'off': False}
        b.drawn = ('button', kind)
        for event, (key, on) in (('<Enter>', ('hover', True)), ('<Leave>', ('hover', False)), ('<ButtonPress-1>', ('down', True)),
                                 ('<ButtonRelease-1>', ('down', False)), ('<FocusIn>', ('focus', True)), ('<FocusOut>', ('focus', False))):
            b.bind(event, lambda e, key=key, on=on: (b.look.__setitem__(key, on), self._restyle(b)))
        if focus: b.bind('<Return>', lambda event: command())
        self._restyle(b)
        if grid: b.grid(**grid)
        return b

    def _restyle(self, b, text=None):
        t, look = self.t, b.look
        if text is not None: b.configure(text=text)
        kind = look['kind']
        fill, hover, down, fg_, edge = BUTTON[kind]
        if look['off']: fill, fg_ = 'raised', 'muted'
        elif look['hover'] and look['down']: fill, fg_ = down, 'text' if kind in QUIET else fg_
        elif look['hover']: fill, fg_ = hover, 'text' if kind in QUIET else fg_
        colour, line = t[fill] if fill else look['bg'], t[edge] if edge else None
        ring_w = self.px(SIZE['focus'])
        room = TK_FOCUS_ROW + 1 + ring_w + self.px(SIZE['focus_gap']) if look['focusable'] else 0
        margin = TK_FOCUS_ROW if t[fg_] == t['focus'] else TK_FOCUS_ROW + 1     # Tk's dotted row: inside the ring, or outside it (see TK_FOCUS_ROW)
        side = self.px(SIZE['close'] if kind == 'close' else SIZE['tab'] if kind in ('tab', 'tab_on') else SIZE['control'])
        h = side + 2 * room
        w = h if kind == 'close' else self._measure(b, b['font'], b['text']) + 2 * self.px(PAD['sm'] if kind in ('tab', 'tab_on') else PAD['md']) + 2 * room
        ring, r = t['focus'] if look['focus'] and look['focusable'] else None, self.px(RADIUS['control'])
        img = self._image(('button', w, h, r, colour, line, look['bg'], ring, room, margin),
                          lambda: draw.rounded(w, h, r, colour, look['bg'], edge=line, edge_w=self.px(SIZE['hairline']), ring=ring, ring_w=ring_w, inset=room, margin=margin), b)
        b.configure(image=img, fg=t[fg_], activeforeground=t[fg_], disabledforeground=t['muted'])
        b.fill, b.edge = colour, line                                       # what it is drawn with, for the tests

    def _off(self, b, text):
        """A button done with: it says what is under way, in the muted look, and does nothing more."""
        b.look['off'] = True; self._restyle(b, text); b.configure(command=lambda: None)     # not state='disabled': Tk greys a picture out with a stipple

    def _on(self, b, text, command):
        """A button done with, at work again: the weigh-in's Save once the guard has its answer from the printer."""
        b.look['off'] = False; self._restyle(b, text); b.configure(command=command)

    def _place(self):
        """Puts the finished card on the screen: inside the window that owns it, without activating it."""
        w = self.win; w.update_idletasks()
        if not self.owner:
            w.geometry(f"+{w.winfo_screenwidth() - w.winfo_reqwidth() - self.px(SIZE['alone_right'])}+{self.px(SIZE['alone_top'])}")
            w.attributes('-alpha', 0.0); w.deiconify(); w.update_idletasks(); self._native(w); self._shown(); return
        if u32.IsIconic(wt.HWND(self.owner)): self.held = True; return     # minimised, and the card can wait (hold): shown when the window is back
        self._attach()

    def _attach(self):
        w = self.win
        self.follow(); w.attributes('-alpha', 0.0); w.deiconify(); w.update_idletasks()
        hwnd = wt.HWND(int(w.wm_frame(), 16))
        setlong, getlong = u32.SetWindowLongPtrW, u32.GetWindowLongPtrW
        setlong.argtypes, setlong.restype, getlong.argtypes, getlong.restype = (wt.HWND, ctypes.c_int, ctypes.c_void_p), ctypes.c_void_p, (wt.HWND, ctypes.c_int), ctypes.c_void_p
        setlong(hwnd, -8, self.owner)                                                    # GWLP_HWNDPARENT: Bambu Studio's window owns the card
        setlong(hwnd, -20, (getlong(hwnd, -20) or 0) | 0x08000000 | 0x00000080)          # GWL_EXSTYLE: never activated, no taskbar button
        u32.SetWindowPos(hwnd, wt.HWND(0), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)         # to the top of its owner's windows: no move, no size, no activation
        self._native(w)
        self._shown()

    def _native(self, w, fade=True):
        """Windows 11's look for a window of the guard, once it is on the screen: round corners, a border of the theme's,
        and the title bar of a window that has one in the theme's mode. fade: it comes in from transparent, by Tk's
        alpha, which keeps the window as it is (its owner, its styles). Windows 10 keeps the square look."""
        hwnd = int(w.wm_frame(), 16)
        dwm(hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, DWMWCP_ROUND); dwm(hwnd, DWMWA_BORDER_COLOR, colorref(self.t['border']))
        dwm(hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE, int(self.t is THEMES['dark']))
        dwm(hwnd, DWMWA_CAPTION_COLOR, colorref(self.t['surface'])); dwm(hwnd, DWMWA_TEXT_COLOR, colorref(self.t['text']))   # a title bar of the card's colours, not the accent's
        if fade: self._fade(w, 1)

    def _fade(self, w, step):
        if not w.winfo_exists(): return
        steps = max(1, DURATION['fade'] // DURATION['frame'])
        w.attributes('-alpha', min(1.0, step / steps))
        if step < steps: (self.root or w).after(DURATION['frame'], lambda: self._fade(w, step + 1))

    def _shown(self):
        """The card is on screen. One that closes itself counts its seconds from now: from when it was made, a card held
        while Bambu Studio was minimised could go before anyone saw it."""
        seconds, self.closes_after, w = self.closes_after, 0, self.win
        if seconds: w.after(int(seconds * 1000), lambda: self.close() if self.win is w else None)

    # -- the cards
    def _open(self, pid=None, beside=None, hold=False):
        import tkinter as tk
        self._unask()
        if self.is_open(): self.win.destroy()
        if len(self.images) > IMAGES: self.images.clear()                   # the old card is gone: what it drew is not needed
        self.res, self.strip, self.body, self.actions, self.told = None, None, None, None, None
        t = self.t = theme()
        self.beside = beside if visible(beside) else None
        self.owner, self.spot, self.held, self.closes_after = self.beside or studio_window(pid), None, False, 0
        if self.owner and u32.IsIconic(wt.HWND(self.owner)) and not hold: self.owner = None      # Bambu Studio is minimised and this card was asked for: a window of its own
        w = self.win = tk.Toplevel(self.root, bg=t['surface'], highlightthickness=0, highlightbackground=t['border'])
        self._screen(w)
        w.configure(padx=self.px(PAD['lg']), pady=self.px(PAD['md']), highlightthickness=0 if ROUND else self.px(SIZE['hairline']))
        w.withdraw(); w.title('Bambu Filament Guard'); w.protocol('WM_DELETE_WINDOW', self.close)
        if self.owner: w.overrideredirect(True)
        else: w.attributes('-topmost', True); w.resizable(False, False)
        w.columnconfigure(0, weight=1)
        head = tk.Frame(w, bg=t['surface']); head.grid(row=0, column=0, sticky='ew'); head.columnconfigure(1, weight=1)
        s, ring = self.px(SIZE['brand']), max(1, self.px(SIZE['spin_w']))
        self._picture(head, self._image(('brand', s, ring, t['accent'], t['surface']), lambda: draw.ring(s, 1.0, t['accent'], t['track'], t['surface'], t['surface'], ring, 0, t['surface']), head),
                      ('brand',), row=0, column=0, padx=(0, self.px(PAD['sm'])))
        self._label(head, 'Filament check', 'muted', FONT['small'], True, row=0, column=1)
        self._button(head, '✕', self.close, kind='close', row=0, column=2, sticky='e')
        return w

    def _banner(self, tone, headline, sub=None, busy=False, wrap=WRAP - SIZE['mark'] - 2 * PAD['md']):
        """The top of a card: the status mark (or the turning ring of a check under way), the headline and the line under
        it (wrapped at wrap), on a panel tinted with the tone. Returns the panel's frame: column 2 is free for a button."""
        box = self.panel(self.win, f"{TONES.get(tone, 'muted')}_tint", row=1, column=0, sticky='ew', pady=(self.px(PAD['sm']), 0))
        box.columnconfigure(1, weight=1)
        title = self._font(FONT['title'], True)
        lift = max(0, (self._linespace(box, title) - self.px(SIZE['mark'])) // 2) if sub else 0
        (self.spinner(box, row=0, column=0, rowspan=2 if sub else 1, sticky='n' if sub else '', padx=(0, self.px(PAD['md'])), pady=(lift, 0)) if busy else
         self.mark(box, tone, row=0, column=0, rowspan=2 if sub else 1, sticky='n' if sub else '', padx=(0, self.px(PAD['md'])), pady=(lift, 0)))
        self._label(box, headline, 'text', FONT['title'], True, wrap=WRAP - SIZE['mark'] - 2 * PAD['md'], row=0, column=1)
        if sub: self._label(box, sub, 'muted', FONT['small'], wrap=wrap, row=1, column=1, pady=(self.px(PAD['xxs']), 0))
        return box

    def show(self, res, brief=0, beside=None, hold=False):
        """brief: seconds after which a card of one line closes itself; 0 = the full card, which stays until closed.
        beside: the handle of a dialog to stand next to, instead of the corner of the main window.
        hold: while Bambu Studio is minimised, wait unshown until it is back (the answer to a slice nobody asked to see now)."""
        w = self._open(res.get('pid'), beside, hold)
        self.one_line = bool(brief)
        self.res, self.strip, self.body, self.actions, self.told = res, None, None, None, None
        tone, then, more = tone_of(res), when_text(res), more_text(res)
        if brief:
            p = res['printer']
            busy = ((', less what the print running there still needs' + fg.known_text(p) if p.get('counted') else ', which is printing a job the guard could not count')
                    + fg.beyond_text(p)) if p['state'] in fg.BUSY else ''
            text = 'Ignored for this plate' if res.get('ignored') else f"{len(res['rows'])} filament{'s' if len(res['rows']) != 1 else ''} against the spools on the {p.get('name') or p['model']}" + busy
            if p.get('unlearned'): text += '; what was learned could not be used'
            box = self._banner(tone, fg.headline(res), text, wrap=WRAP_LINE)  # with a print running the line is some 190 characters: unwrapped, wider than a small window
            self._button(box, 'Details', lambda: self.act('details', res), row=0, column=2, rowspan=2, padx=(self.px(PAD['lg']), 0))
            self.closes_after = brief
            return self._place()
        if res['error']:
            self._banner(tone, fg.headline(res))
            self._label(w, res['error'][:1].upper() + res['error'][1:] + '.', wrap=WRAP, row=2, column=0, pady=(self.px(PAD['md']), 0))
            if more: self._label(w, ((f'Checked {then}.' if then else '') + more).strip(), 'muted', FONT['small'], wrap=WRAP, row=4, column=0, pady=(self.px(PAD['sm']), 0))
        else:
            sub = ' · '.join(x for x in (res['title'] + (f" × {res['times']}" if res['times'] != 1 else ''), fg.plate_words(res),
                                         res['model'], f"prints in {res['time']}" if res['time'] and res['times'] == 1 else '') if x)
            self._banner(tone, fg.headline(res), sub)                       # the line under the headline wraps: the title is as long as its file's name
            load_extensions()
            self._tabs()
        self._buttons()
        self._place()
        # Offered: not again for a week (this tray) or a day (any). Noted only once the card is placed: the card is made
        # unseen, and a note that failed before this (the state file held elsewhere) left a warning that never showed.
        if not res['error'] and res.get('weigh'): self.act('asked', res, res['weigh'])

    # -- the tabs, the buttons and what the card says under them
    def _fresh(self, name, row, **grid):
        """A new frame in the card's row, in the place of the one before."""
        import tkinter as tk
        old = getattr(self, name)
        if old is not None: old.destroy()
        frame = tk.Frame(self.win, bg=self.t['surface']); grid.setdefault('sticky', 'w'); frame.grid(row=row, column=0, **grid)
        setattr(self, name, frame); return frame

    def _tabs(self):
        """The tab strip, and under it the body of the tab that shows: the remembered one, or the first when it is gone."""
        import tkinter as tk
        t, res = self.t, self.res
        tabs = tabs_of()
        if self.tab not in TABS: self.tab = tabs[0][0] if tabs else None
        strip = self._fresh('strip', 3, sticky='ew', pady=(self.px(PAD['md']), 0))
        for i, (key, tab) in enumerate(tabs):
            on = key == self.tab
            cell = tk.Frame(strip, bg=t['surface']); cell.grid(row=0, column=i, sticky='s', padx=(0, self.px(PAD['xs'])))
            b = self._button(cell, tab['label'], lambda key=key: self.select(key), kind='tab_on' if on else 'tab', row=0, column=0)
            mark = badge_of(tab, res)
            if mark:
                badge = self.badge(cell, mark[0], mark[1], row=0, column=1, padx=(0, self.px(PAD['xs'])))
                badge.bind('<Button-1>', lambda event, key=key: self.select(key))
            h = self.px(SIZE['indicator'])
            if on:
                w = self._measure(b, b['font'], tab['label'])
                self._picture(cell, self._image(('indicator', w, h, t['tab_rule'], t['surface']), lambda: draw.rounded(w, h, h, t['tab_rule'], t['surface']), cell),
                              ('indicator', key), row=1, column=0)
            else: tk.Frame(cell, bg=t['surface'], height=h).grid(row=1, column=0)
        strip.columnconfigure(len(tabs), weight=1)
        tk.Frame(strip, bg=t['divider'], height=self.px(SIZE['hairline'])).grid(row=1, column=0, columnspan=len(tabs) + 1, sticky='ew')
        body = self._fresh('body', 4, sticky='ew', pady=(self.px(PAD['md']), 0))
        try: TABS[self.tab]['build'](body, res, self)
        except Exception as e:                                               # one tab that cannot be drawn must not cost the card its other tabs
            fg.log(f"the tab {self.tab} could not be drawn ({e.__class__.__name__}: {e})")
            self._label(body, 'This tab could not be drawn.', 'danger', FONT['small'], row=0, column=0)

    def _buttons(self):
        """The row of buttons: the registered ones of this tab, Check again, and the amounts and weigh-ins this answer offers."""
        res = self.res if self.res is not None else {}
        bar = self._fresh('actions', 6, pady=(self.px(PAD['lg']), 0))
        count = [0]
        def add(text, command, kind='secondary'):
            i = count[0]; count[0] += 1
            return self._button(bar, text, command, kind=kind, row=i // PER_ROW, column=i % PER_ROW, padx=(0, self.px(PAD['sm'])),
                                pady=(self.px(PAD['sm']) if i >= PER_ROW else 0, 0))
        for key, button in BUTTONS.items():
            if button['tab'] in (None, self.tab) and wanted(button, res):
                add(button['label'], lambda button=button: self.act(button['action'], res, self.tab), 'primary' if key == PRIMARY else 'secondary')
        again = add('Check again', None)
        again.configure(command=lambda: (self._off(again, 'Checking…'), self.act('recheck', res)))
        if not res['error']:
            if res.get('ignored') or (fg.SEVERITY[res['worst']] >= 2 and fg.ignore_key(res)):     # no key: a project never saved, checked from no G-code the guard knows
                add('Stop ignoring' if res.get('ignored') else 'Ignore for this plate', lambda: self.act('ignore', res))
            seen = set()
            for r in res['rows']:
                for tray in r['trays']:
                    if tray['label'] in seen or not (tray['grams'] is None or tray.get('entered')): continue
                    seen.add(tray['label'])
                    add(f"Amount in {tray['label']}…", lambda tray=tray: self.ask_amount(res, tray))
            if res.get('weigh'):
                tray = res['weigh']
                add(f"Weigh {tray['label']}…", lambda: self.ask_amount(res, tray, weigh=True))

    def select(self, key):
        """Shows another tab of the full card, and remembers it: the next card opens on it."""
        if key not in TABS or self.res is None or not self.is_open(): return
        if self.told is not None: self.told.destroy()          # a told line belongs to the tab it was said on
        self.tab, self.told = key, None
        self._tabs(); self._buttons(); self._fit()
        self.act('tab', self.res, key)

    def tell(self, text, tone='muted'):
        """A line under the tab, above the buttons: what a button did ('Copied.'). '' takes it away. It goes with the next tab or card."""
        if not self.is_open() or self.res is None: return
        if self.told is not None: self.told.destroy()
        self.told = self._label(self.win, text, tone, FONT['small'], wrap=WRAP, row=5, column=0, pady=(self.px(PAD['sm']), 0)) if text else None
        self._fit()

    def _fit(self):
        """The card keeps its place when its size changes with a tab: bottom right of its window, as every card."""
        self.win.update_idletasks()
        if self.owner: self.follow()
        else: self.win.geometry(f"+{self.win.winfo_screenwidth() - self.win.winfo_reqwidth() - self.px(SIZE['alone_right'])}+{self.px(SIZE['alone_top'])}")

    def open_link(self, url):
        if isinstance(url, str) and url.startswith(('https://', 'http://')):
            import webbrowser; webbrowser.open(url)

    def note(self, headline, lines, tone='muted', pid=None, beside=None, buttons=()):
        """A card that says something other than a result: the self-test, the welcome after installing. beside: as for show.
        buttons: [(text, what it does)] under the lines, for a card that asks before something is done."""
        import tkinter as tk
        w = self._open(pid, beside); self.one_line = False
        self._banner(tone, headline)
        if lines:
            body = tk.Frame(w, bg=self.t['surface']); body.grid(row=2, column=0, sticky='w', pady=(self.px(PAD['md']), 0))
            for i, (mark, text) in enumerate(lines):
                self.mark(body, {True: 'ok', False: 'danger', None: 'muted'}[mark], SIZE['mark_line'], {True: 'check', False: 'cross', None: 'dash'}[mark],
                          row=i, column=0, sticky='n', padx=(0, self.px(PAD['sm'])), pady=(self.px(PAD['xxs']) if i else 0, 0))
                self._label(body, text, {True: 'text', False: 'danger', None: 'muted'}[mark], FONT['small'], wrap=WRAP - SIZE['mark_line'] - PAD['sm'],
                            row=i, column=1, pady=(self.px(PAD['xxs']) if i else 0, 0))
        if buttons:
            bar = tk.Frame(w, bg=self.t['surface']); bar.grid(row=3, column=0, sticky='w', pady=(self.px(PAD['lg']), 0))
            for col, (text, then) in enumerate(buttons): self._button(bar, text, then, row=0, column=col, padx=(0, self.px(PAD['sm'])))
        self._place()

    def line(self, text, tone='muted', seconds=0, pid=None, hold=False):
        """A card of one line that is not a result: a check under way, the guard's start. seconds: it closes itself
        after them; 0 = it stays until something replaces or closes it. A line that ends in "…" is work under way: its
        mark is the turning ring. Returns its window."""
        w = self._open(pid, None, hold); self.one_line = True
        self._banner(tone, text, busy=text.endswith('…'))
        self.closes_after = seconds
        self._place()
        return w

    def ask_amount(self, res, tray, weigh=False):
        """Asks for the grams left on a spool the printer cannot measure, or (weigh) on one it measures, to set its reading
        against: what the scale shows and what the empty spool weighs, the filament being the difference. An ordinary
        small window: it has to take the keyboard."""
        import tkinter as tk
        if self.asking is not None and self.asking.winfo_exists() and self.asked == (tray['label'], weigh):     # every click on the button opened another
            self.asking.deiconify(); self.asking.lift(); self.asking.focus_force(); return                      # minimised, it is restored first: lifted alone, it stayed in the taskbar
        self._unask(); self.asked = (tray['label'], weigh)                  # another tray's button: its window in the open one's place
        t = self.t; d = self.asking = tk.Toplevel(self.root, bg=t['surface'])
        self._screen(d)
        d.configure(padx=self.px(PAD['xl']), pady=self.px(PAD['lg']))
        d.title('Bambu Filament Guard'); d.attributes('-topmost', True); d.resizable(False, False)
        self._label(d, f"Filament {'on the spool' if weigh else 'left'} in {tray['label']} ({tray['name'] or tray['type']})", size=FONT['heading'], bold=True, row=0, column=0, columnspan=3)
        self._label(d, 'Put the spool on a scale. The filament is what the scale shows less the empty spool (a Bambu spool: about 250 g; 0 if you weighed the filament alone). '
                       + (f"The printer reads {tray['reading']:.0f} g; from now on the guard counts this spool with no more than it held, and a spool weighed near empty "
                          'teaches it what the tray reads at empty. Before Save the spool must be back in its tray and read by the printer: Save asks the printer what the tray reads then.' if weigh else
                          'The guard counts down from this with every print it sees start; a print it cannot count makes the amount unknown again.'
                          + (' The guard is not running: the amount is kept, and counted down only while the guard runs.' if self.alone and not fg.guard_runs() else '')),
                    'muted', FONT['small'], wrap=WRAP_DIALOG, row=1, column=0, columnspan=3, pady=(self.px(PAD['xs']), self.px(PAD['lg'])))
        last = self.empty_spool                                             # the last weight above 0; a config.json that holds anything else starts as a new one does
        if isinstance(last, bool) or not isinstance(last, (int, float)) or not 0 < last <= 5000: last = fg.DEFAULTS['empty_spool_g']
        now = None if weigh else counted_now(res, tray)
        dated = None if weigh or now is not None else last_counted(res, tray)
        if dated:                                                           # said, and not put in the scale's field: the amount is what the user types, and the guard assumes nothing
            self._label(d, f'Last counted: {dated[0]:.0f} g, out of date' + (f': {dated[1]}' if dated[1] else '') + '. If this is the same spool and nothing was printed from it since, it still holds that.',
                        'muted', FONT['small'], wrap=WRAP_DIALOG, row=2, column=0, columnspan=3, pady=(0, self.px(PAD['lg'])))
        scale, spool = tk.StringVar(value='' if now is None else f'{now + last:.0f}'), tk.StringVar(value=f'{last:g}')
        opened = (scale.get(), spool.get())                                 # with a figure of the guard's own in it: saved as it opened, it is no amount anyone entered
        own = lambda: bool(opened[0]) and scale.get() == opened[0]          # nor while the scale's field is as it opened: nothing was weighed, whatever the empty spool's field holds by then
        def field(row, text, var):
            self._label(d, text, size=FONT['body'], row=row, column=0, padx=(0, self.px(PAD['lg'])), pady=(0, self.px(PAD['sm'])))
            e = tk.Entry(d, textvariable=var, width=FIELD_CHARS, bg=t['raised'], fg=t['text'], insertbackground=t['text'], relief='flat', font=self._font(FONT['heading']),
                         highlightthickness=self.px(SIZE['hairline']), highlightbackground=t['border'], highlightcolor=t['accent'],
                         selectbackground=t['accent'], selectforeground=t['on_accent'])
            e.grid(row=row, column=1, sticky='w', ipady=self.px(PAD['xs']), ipadx=self.px(PAD['sm']), pady=(0, self.px(PAD['sm']))); return e
        entry, empty = field(3, 'On the scale, in grams', scale), field(4, 'Empty spool, in grams', spool)
        result = self._label(d, '', size=FONT['body'], bold=True, wrap=WRAP_DIALOG, row=5, column=0, columnspan=3, pady=(self.px(PAD['xs']), 0))
        wrong = self._label(d, '', 'danger', FONT['small'], wrap=WRAP_DIALOG, row=6, column=0, columnspan=3, pady=(self.px(PAD['xxs']), 0))
        def say(label, text):                                               # a line with nothing to say takes no room: the window had two empty lines above Save
            label.configure(text=text)
            if text: label.grid()
            else: label.grid_remove()
        say(result, ''); say(wrong, '')
        doubted = []                                                        # a weigh-in far from the reading has had its line shown: Save again saves it
        def tare(): return fg.typed_grams(spool.get()) if spool.get().strip() else 0
        def show(*_):
            grams, _why = fg.filament_on(scale.get(), spool.get())
            if own() and spool.get() != opened[1]:                          # the empty spool's weight alone changed: what Save will do with it
                say(result, f'{now:.0f} g of filament as counted: ' + (f'only the empty spool, {tare():g} g, is kept' if 0 < (tare() or 0) <= 5000 else 'no amount is entered'))
            else: say(result, '' if grams is None else f'{grams:.0f} g of filament' + ('' if tare() else ': nothing taken off for the spool'))
            say(wrong, ''); del doubted[:]                                  # a number changed: asked anew
        scale.trace_add('write', show); spool.trace_add('write', show); show()
        def unsaved(e): return f'Not saved: {e if isinstance(e, fg.StateBusy) else e.__class__.__name__}. Save again in a moment.'
        def done(grams):                                                    # stored first, closed after: closed first, the window took the weight typed with it when the state file was held elsewhere
            try: self.act('amount', res, (tray, grams))
            except OSError as e: say(wrong, unsaved(e)); return False
            d.destroy(); return True
        # A weigh-in is kept or refused by the guard once it has asked the printer, and until then its window stays open:
        # closed at Save, it had gone, with the weight typed, before the guard refused a spool that was still on the scale.
        waits = []                                                          # the weigh-in the guard is asking the printer about: Save does nothing meanwhile
        def answered(why, spool_g):                                         # from the guard: kept ('') or why not. False when the window has gone all the same (Escape, its card closed)
            if not d.winfo_exists(): return False
            del waits[:]; self._on(save, 'Save', accept)
            if why: say(wrong, why); return True
            d.destroy()
            if spool_g: self.act('spool', res, spool_g)
            return True
        def accept(*_):
            if waits: return                                                # Return in a field, or on the button, does not ask whether the button can be pressed
            if own():                                                       # nothing entered, and the plate checked again: the card is older than the figure this window showed.
                spool_g = tare() if spool.get() != opened[1] else 0         # The empty spool's weight changed beside it is kept for the next window, and no more: 250 changed to
                if spool_g is None or not 0 <= spool_g <= 5000: say(wrong, fg.filament_on(scale.get(), spool.get())[1]); return   # 212 g was entered as 38 g more filament, weighed now
                d.destroy()
                if spool_g: self.act('spool', res, spool_g)
                self.act('recheck', res); return
            grams, why = fg.filament_on(scale.get(), spool.get())
            if grams is None: say(wrong, why); return
            doubt = fg.weigh_doubt(grams, tray['reading']) if weigh else ''
            if doubt and not doubted: doubted.append(grams); say(wrong, doubt); return
            spool_g = tare()
            if not weigh:
                if done(grams) and spool_g: self.act('spool', res, spool_g) # after the amount, which it must not cost: the next window starts with this spool's weight (not with 0)
                return
            if d.focus_get() is save: entry.focus_set()                     # a button redrawn with the keyboard's focus gets Tk's dotted box, in the muted text's colour
            waits.append(grams); self._off(save, 'Asking the printer…'); say(wrong, '')
            try: self.act('weigh', res, (tray, grams, lambda why='': answered(why, spool_g)))
            except OSError as e: answered(unsaved(e), 0)
        bar = tk.Frame(d, bg=t['surface']); bar.grid(row=7, column=0, columnspan=3, sticky='w', pady=(self.px(PAD['md']), 0))
        save = self._button(bar, 'Save', accept, focus=True, kind='primary', row=0, column=0)
        if not weigh and (tray.get('entered') or tray.get('stale')): self._button(bar, 'Forget this amount', lambda: done(None), focus=True, row=0, column=1, padx=(self.px(PAD['xs']), 0))
        for e in (entry, empty): e.bind('<Return>', accept)
        d.bind('<Escape>', lambda e: d.destroy())
        d.update_idletasks()
        # Above the card's corner, on the screen the card is on: held to x and y of 0 or more, it opened a screen away
        # from the card with Bambu Studio left of or above the primary screen. The gap is scaled like the card's distances.
        (x, y), w, h = self.spot or SPOT, d.winfo_reqwidth(), d.winfo_reqheight()
        y -= h + self.px(SIZE['lift'])
        area = work_area(self.owner or int((self.win if self.is_open() else d).wm_frame(), 16))
        if area.right - area.left >= w and area.bottom - area.top >= h: x, y = min(max(area.left, x), area.right - w), min(max(area.top, y), area.bottom - h)
        d.geometry(f'+{x}+{y}')
        self._native(d, fade=False)
        d.focus_force(); entry.focus_set(); entry.select_range(0, 'end')


# ---------------------------------------------------------------- the card's own tabs, made through register_tab like any other

def nothing(parent, card):
    card._label(parent, 'Nothing to report.', 'muted', FONT['small'], row=0, column=0)

def build_check(parent, res, card):
    """Today's table, with a meter of each filament against its spool, the trays to use in "Send print job" in a column
    of its own, and the footnote on whose spools these are."""
    import tkinter as tk
    t, px = card.t, card.px
    use = any(r.get('use') for r in res['rows'])
    table = tk.Frame(parent, bg=t['surface']); table.grid(row=0, column=0, sticky='w')
    heads = ('', 'Filament', 'Needs', 'Spool', 'Has', '', 'Result') + (('Use',) if use else ())
    right, gap = (2, 4), px(PAD['lg'])                                    # the columns of figures stand right
    for col, head_text in enumerate(heads):
        card._label(table, head_text, 'muted', FONT['small'], row=0, column=col, sticky='e' if col in right else 'w', padx=(0, gap if col else px(PAD['sm'])))
    tk.Frame(table, bg=t['divider'], height=px(SIZE['hairline'])).grid(row=1, column=0, columnspan=len(heads), sticky='ew', pady=(px(PAD['xs']), 0))
    for i, r in enumerate(res['rows']):
        row = 2 + 2 * i
        card.swatch(table, r['colour'], row=row, column=0, padx=(0, px(PAD['sm'])), pady=(px(PAD['sm']), 0))
        name = f"{r['slot']}  {r['name'] or r['type']}" + (f"  ({r['nozzle']} nozzle)" if r['nozzle'] else '')
        word, tone = STATUS_LOOK[r['status']]
        uses = r.get('use') or {}
        for col, text in ((1, name), (2, fg.need_text(r)), (3, fg.tray_text(r)), (4, fg.has_text(r))):
            card._label(table, text, 'text', FONT['body'], row=row, column=col, sticky='e' if col in right else 'w', padx=(0, gap), pady=(px(PAD['sm']), 0))
        card.meter(table, have_of(r), r.get('need'), r.get('reserve'), tone, row=row, column=5, padx=(0, gap), pady=(px(PAD['sm']), 0))
        card.pill(table, word, tone, row=row, column=6, sticky='w', padx=(0, gap if use else 0), pady=(px(PAD['sm']), 0))
        if use: card._label(table, ' + '.join(uses.get('trays') or []) or '-', 'ok' if uses.get('trays') else 'muted', FONT['body'], bool(uses.get('trays')),
                            row=row, column=7, pady=(px(PAD['sm']), 0))
        note = ' · '.join(x for x in ((r['note'][:1].upper() + r['note'][1:]) if r['note'] else '', uses.get('why') or '') if x)
        if note: card._label(table, note, 'muted', FONT['small'], wrap=WRAP - SIZE['swatch'] - PAD['sm'], row=row + 1, column=1, columnspan=len(heads) - 1, pady=(px(PAD['xxs']), 0))
    p, job = res['printer'], fg.job_text(res['printer'])
    then = when_text(res)
    told, runs, needs, hold = (f'reported them {then}', 'then', 'needed', 'held') if then else ('reports them', 'now', 'needs', 'hold')
    if p['state'] in fg.BUSY and p.get('counted'):
        spools = f"Spools as the {p.get('name') or p['model']} {told}, less what the print running there{' then' if then else ''}{job} still {needs}{fg.known_text(p)}{amounts_text(res)}."
    else:
        spools = f"Spools as the {p.get('name') or p['model']} {told}{'' if then else ' now'}{amounts_text(res)}." + (
            f" It {'was' if then else 'is'} printing {runs}{job}: that job {'was' if then else 'is'} still drawing from these spools, and the guard could not count what it still {needs}."
            if p['state'] in fg.BUSY else '')
    for clause in fg.beyond_text(p).split('; it needs ')[1:]:              # the guard's own words (backup groups, auto refill off), one sentence each
        spools += f" The print running {runs} {needs} {clause.replace(' hold', ' ' + hold) if then else clause}."
    for key in ('reserve', 'unlearned'):
        if p.get(key): spools += f" {p[key][:1].upper()}{p[key][1:]}."
    switch = fg.switch_text(res)
    if switch: spools += f" {switch[:1].upper()}{switch[1:]}."
    if res.get('weigh'):
        spools += f" Weighing the spool in {res['weigh']['label']} would settle it: the guard then counts that spool by what it held."
    ignored = (f' Ignored for this plate of the project: it shows as one line for {fg.IGNORE_DAYS} days from then, unless a result changes or a filament '
               f'falls more than {fg.IGNORE_GROWTH:g} g further short.') if res.get('ignored') else ''
    card._label(parent, spools + ignored + more_text(res), 'muted', FONT['small'], wrap=WRAP, row=1, column=0, pady=(px(PAD['md']), 0))

def badge_check(res):
    n = sum(1 for r in res['rows'] if r['status'] != 'OK')
    return (str(n), tone_of(res)) if n else ('✓', 'ok')

def findings(res):
    """The pre-flight findings, worst first, each with a level that is one of LEVELS."""
    items = [dict(x, level=x['level'] if x.get('level') in LEVELS else 'info') for x in res.get('preflight') or [] if isinstance(x, dict)]
    return sorted(items, key=lambda x: LEVELS.index(x['level']))

def build_preflight(parent, res, card):
    """Each finding as a small panel: its level's mark, the title, the detail and the wiki link."""
    items = findings(res)
    if not items: return nothing(parent, card)
    px, inside = card.px, WRAP - 2 * PAD['md'] - SIZE['mark_line'] - PAD['md']
    parent.columnconfigure(0, weight=1)
    for i, x in enumerate(items):
        box = card.panel(parent, row=i, column=0, sticky='ew', pady=(px(PAD['sm']) if i else 0, 0))
        box.columnconfigure(1, weight=1)
        card.mark(box, TONES[x['level']], SIZE['mark_line'], row=0, column=0, rowspan=3, sticky='n', padx=(0, px(PAD['md'])), pady=(px(PAD['xxs']), 0))
        title = x.get('title') or x.get('kind') or ''
        card._label(box, title + (f"  ({x['tray']})" if x.get('tray') else ''), 'text', FONT['body'], True, wrap=inside, row=0, column=1)
        if x.get('detail'): card._label(box, x['detail'], 'muted', FONT['small'], wrap=inside, row=1, column=1, pady=(px(PAD['xxs']), 0))
        if x.get('link'):
            link = card._label(box, x['link'], 'link', FONT['small'], wrap=inside, row=2, column=1, pady=(px(PAD['xxs']), 0))
            link.configure(cursor='hand2', font=card._font(FONT['small'], underline=True)); link.bind('<Button-1>', lambda event, url=x['link']: card.open_link(url))

def badge_preflight(res):
    items = findings(res)
    return (str(len(items)), TONES[items[0]['level']]) if items else None

def unit_name(unit):
    return f'AMS {unit}' if len(unit) == 1 else 'External spool' if unit.startswith('Ext') else f'AMS {unit}' if unit else 'Spools'

def nozzle_text(x):
    return 'either (track switch)' if x.get('switch') and not x.get('nozzle') else f"{x['nozzle']} nozzle" if x.get('nozzle') else ''

def humidity_text(x):
    humidity, drying = x.get('humidity'), x.get('drying') or {}
    dry = f" (dry {drying['temp']:g} °C, {drying['hours']:g} h)" if number(drying.get('temp')) and number(drying.get('hours')) else ''
    return '' if humidity in (None, '') else str(humidity) + dry

def build_spools(parent, res, card):
    """The trays as the AMS shows them: a panel for each unit, with its humidity and the nozzle it feeds (or "either
    (track switch)"), and each tray as a ring as full as its spool around the spool's colour, with what it holds and the
    days it lasts; an AMS has its four trays, the empty ones as bare rings. The printer's backup groups under them."""
    import tkinter as tk
    trays = [x for x in res.get('spools') or [] if isinstance(x, dict)]
    if not trays: return nothing(parent, card)
    t, px = card.t, card.px
    units = {}
    for x in trays: units.setdefault(str(x.get('label', '')).rstrip('0123456789'), []).append(x)
    parent.columnconfigure(0, weight=1)
    for row, (unit, items) in enumerate(units.items()):
        box = card.panel(parent, row=row, column=0, sticky='ew', pady=(px(PAD['sm']) if row else 0, 0))
        head = tk.Frame(box, bg=box['bg']); head.grid(row=0, column=0, sticky='w', pady=(0, px(PAD['md'])))
        card._label(head, unit_name(unit), 'text', FONT['body'], True, row=0, column=0)
        nozzles, humid = {nozzle_text(x) for x in items}, {humidity_text(x) for x in items} - {''}
        col = 1
        if len(nozzles) == 1 and '' not in nozzles: card.pill(head, nozzles.pop(), 'muted', row=0, column=col, padx=(px(PAD['sm']), 0)); col += 1
        if len(humid) == 1:
            card._label(head, 'Humidity', 'muted', FONT['small'], row=0, column=col, padx=(px(PAD['md']), px(PAD['xs']))); card._label(head, humid.pop(), 'text', FONT['small'], row=0, column=col + 1)
        row_of = tk.Frame(box, bg=box['bg']); row_of.grid(row=1, column=0, sticky='w')
        by_label = {x.get('label'): x for x in items}
        slots = [f'{unit}{n}' for n in range(1, AMS_TRAYS + 1)] if len(unit) == 1 and unit.isalpha() else []   # an AMS (A to D): its trays 1 to 4
        slots += [label for label in by_label if label not in slots]
        for j, label in enumerate(slots):
            row_of.columnconfigure(j, minsize=px(SIZE['tray_item']))
            item = tk.Frame(row_of, bg=box['bg']); item.grid(row=0, column=j, sticky='nw')
            x = by_label.get(label)
            if x is None:                                                   # an empty tray: the bare ring, as the AMS shows it
                card.tray(item, None, None, row=0, column=0, rowspan=2, sticky='n', padx=(0, px(PAD['sm'])))
                card._label(item, label, 'muted', FONT['body'], True, row=0, column=1); card._label(item, 'Empty', 'muted', FONT['small'], row=1, column=1)
                continue
            grams, days, full = number(x.get('grams')), number(x.get('days_left')), number(x.get('weight')) or SPOOL_G
            soon = days is not None and days <= RESTOCK_SOON
            card.tray(item, None if grams is None else grams / full, x.get('colour'), 'warn' if soon else 'ok', row=0, column=0, rowspan=5, sticky='n', padx=(0, px(PAD['sm'])))
            card._label(item, x.get('label', ''), 'text', FONT['body'], True, row=0, column=1)
            lines = [(x.get('name') or x.get('type') or '', 'muted'), (f'{grams:.0f} g' if grams is not None else '?', 'text')]
            if days is not None: lines.append((f'{days:.0f} days', 'warn' if soon else 'muted'))
            if len(nozzles) > 1 and nozzle_text(x): lines.append((nozzle_text(x), 'muted'))
            if len(humid) > 1 and humidity_text(x): lines.append((humidity_text(x), 'muted'))
            for k, (text, colour) in enumerate(lines, start=1): card._label(item, text, colour, FONT['small'], wrap=SIZE['tray_item'] - SIZE['tray'] - PAD['md'], row=k, column=1)
    labels = {x.get('label') for x in trays}
    groups = [g for g in (res.get('printer') or {}).get('groups') or [] if len(g) > 1 and labels & set(g)]
    if groups:
        foot = tk.Frame(parent, bg=t['surface']); foot.grid(row=len(units), column=0, sticky='w', pady=(px(PAD['md']), 0))
        card._label(foot, 'Backup groups', 'muted', FONT['small'], row=0, column=0, padx=(0, px(PAD['sm'])))
        for k, g in enumerate(groups): card.pill(foot, ' + '.join(g), 'muted', row=0, column=k + 1, padx=(0, px(PAD['xs'])))

def badge_spools(res):
    trays = [x for x in res.get('spools') or [] if isinstance(x, dict)]
    return (str(len(trays)), 'muted') if trays else None

def pair_text(p):
    """One pair of the purge (guard_insights.purge), in words."""
    return f"Filament {p['from']} → {p['to']}: {p['grams']:.{0 if p['grams'] >= 10 else 1}f} g"

def inlets_text(inlets):
    """The swaps of each inlet of the track switch (guard_insights.swaps), in words. The printer counts the inlets from 0."""
    return ', '.join(f"{x['count']} through inlet {int(n) + 1 if str(n).isdigit() else n} ({', '.join(x['trays'])})" for n, x in inlets.items())

def build_insights(parent, res, card):
    """The purge as a bar of the plate, the restock list as bars of the days left (a warning from RESTOCK_SOON), the
    printer's facts with their level's mark, and the nozzle swaps through a track switch."""
    import tkinter as tk
    ins = res.get('insights') or {}
    purge, restock, facts, swaps = ins.get('purge'), ins.get('restock') or [], ins.get('facts') or [], ins.get('swaps')
    if not (purge or restock or facts or swaps): return nothing(parent, card)
    t, px, row = card.t, card.px, [0]
    def place(widget_of, **how):
        widget_of(row=row[0], column=0, **how); row[0] += 1
    def head(text): place(lambda **grid: card.section(parent, text, **grid), pady=(px(PAD['lg']) if row[0] else 0, px(PAD['xs'])))
    def line(text, colour='text', bold=False, size=FONT['body'], **how):
        place(lambda **grid: card._label(parent, text, colour, size, bold, wrap=WRAP, **grid), **how)
    def lined(build, gap=PAD['xxs']):
        frame = tk.Frame(parent, bg=t['surface']); place(lambda **grid: frame.grid(sticky='w', **grid), pady=(px(gap), 0)); build(frame)
    if isinstance(purge, dict) and (number(purge.get('share')) is not None or number(purge.get('grams')) is not None):
        head('Purge')
        share, grams = number(purge.get('share')), number(purge.get('grams'))
        text = (f'{share * 100 if share <= 1 else share:.0f} % of this plate is purged' if share is not None else 'Purged') + (f' ({grams:.0f} g)' if grams is not None else '')
        def purge_row(frame):
            if share is not None: card.bar(frame, share if share <= 1 else share / 100, 'muted', row=0, column=0, padx=(0, px(PAD['md'])))
            card._label(frame, text, 'text', FONT['body'], row=0, column=1)
        lined(purge_row)
        for p in (purge.get('pairs') or [])[:5]: line(pair_text(p), 'muted', size=FONT['small'], pady=(px(PAD['xxs']), 0))
    rows = [x for x in restock if isinstance(x, dict)]
    if rows:
        head('Restock')
        for x in rows:
            left, week, days = number(x.get('grams')), number(x.get('per_week')), number(x.get('days_left'))
            soon = days is not None and days <= RESTOCK_SOON
            text = ' · '.join(s for s in (f"{x.get('label', '')}  {x.get('name') or x.get('type') or ''}".strip(), f'{left:.0f} g left' if left is not None else '',
                                          f'{week:.0f} g a week' if week is not None else '', f'{days:.0f} days left' if days is not None else 'not enough history') if s)
            def restock_row(frame, x=x, text=text, days=days, soon=soon):
                card.swatch(frame, x.get('colour'), row=0, column=0, padx=(0, px(PAD['sm'])))
                card._label(frame, text, 'warn' if soon else 'text', FONT['body'], row=0, column=1, columnspan=2)
                if days is not None: card.bar(frame, days / RESTOCK_SCALE, 'warn' if soon else 'ok', row=1, column=1, sticky='w', pady=(px(PAD['xs']), 0))
                if x.get('note'): card._label(frame, x['note'], 'muted', FONT['small'], row=2 if days is not None else 1, column=1, pady=(px(PAD['xxs']), 0))
            lined(restock_row, PAD['xs'])
    facts = [x for x in facts if isinstance(x, dict)]
    if facts:
        head('Printer')
        for x in facts:
            def fact_row(frame, x=x):
                level = x.get('level') if x.get('level') in LEVELS else 'info'
                card.mark(frame, TONES[level], SIZE['mark_line'], row=0, column=0, rowspan=2, sticky='n', padx=(0, px(PAD['sm'])))
                card._label(frame, x.get('title', ''), 'text', FONT['body'], True, row=0, column=1)
                if x.get('detail'): card._label(frame, x['detail'], 'muted', FONT['small'], wrap=WRAP - SIZE['mark_line'] - PAD['sm'], row=1, column=1)
            lined(fact_row, PAD['xs'])
    if isinstance(swaps, dict) and number(swaps.get('count')) is not None:
        head('Track switch')
        line(f"{swaps['count']:.0f} nozzle swap{'s' if swaps['count'] != 1 else ''} through the switch" + (f": {inlets_text(swaps['inlets'])}" if swaps.get('inlets') else ''))

def badge_insights(res):
    ins = res.get('insights') or {}
    facts = [x for x in ins.get('facts') or [] if isinstance(x, dict)]
    soon = any(number(x.get('days_left')) is not None and x['days_left'] <= RESTOCK_SOON for x in ins.get('restock') or [] if isinstance(x, dict))
    n = len(facts) + len([x for x in ins.get('restock') or [] if isinstance(x, dict)])
    if not n: return None
    worst = min((LEVELS.index(x['level']) for x in facts if x.get('level') in LEVELS), default=2)
    return str(n), 'warn' if soon and worst > 1 else TONES[LEVELS[worst]]

register_tab('check', 'Check', build_check, badge_check, order=10)
register_tab('preflight', 'Before you print', build_preflight, badge_preflight, order=20)
register_tab('spools', 'Spools', build_spools, badge_spools, order=30)
register_tab('insights', 'Insights', build_insights, badge_insights, order=40)
register_button('apply', 'Apply recommended', 'apply', lambda res: not res['error'] and bool(res.get('plan')))
register_button('copy', 'Copy', 'copy', lambda res: not res['error'])
register_button('all_plates', 'Check all plates', 'all_plates', lambda res: not res['error'])


def make_root():
    # The packaged guard has its own Tcl/Tk beside it. TCL_LIBRARY or TK_LIBRARY, set by another program for its own Tcl,
    # sends ours to a library that is not its own: the first window never comes, and under pythonw nothing says why. A
    # run from source keeps them: there the Python and its Tcl are the user's, who may have set them for it.
    if fg.packaged():
        for name in ('TCL_LIBRARY', 'TK_LIBRARY'): os.environ.pop(name, None)
    import tkinter as tk
    try: ctypes.windll.shcore.SetProcessDpiAwareness(1)        # sharp text on a scaled screen
    except (AttributeError, OSError): pass
    root = tk.Tk(); root.withdraw()
    root.report_callback_exception = lambda kind, value, trace: fg.log(f'error in the card: {kind.__name__}: {value}')   # pythonw has no console to show it on
    return root


# ---------------------------------------------------------------- the icon in the notification area

def icon_image(tone):
    """A spool seen from the side, in the colour of the last result."""
    from PIL import Image, ImageDraw
    t, n = THEMES['dark'], ICON['size']; im = Image.new('RGBA', (n, n), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    def ring(inset): return (ICON[inset], ICON[inset], n - ICON[inset], n - ICON[inset])
    d.ellipse(ring('rim'), fill=t[tone]); d.ellipse(ring('hole'), outline=t['surface'], width=ICON['line']); d.ellipse(ring('hub'), fill=t['surface'])
    return im

class Tray:
    """The guard's icon, shown while Bambu Studio runs: the last result as its colour and tooltip, and the settings as
    its menu. The menu runs on a thread of its own, so every choice is handed to the guard's `todo` queue."""
    def __init__(self, guard):
        self.guard, self.icon, self.shown = guard, None, None
        try: import pystray
        except ImportError:
            fg.log('no icon in the notification area: ' + fg.missing('pystray')); return
        Item, Menu, g = pystray.MenuItem, pystray.Menu, guard
        def do(fn): return lambda icon, item: g.todo.put(fn)
        def option(text, key, on, off): return Item(text, do(lambda: g.set_option(key, off if g.cfg[key] == on else on)), checked=lambda item: g.cfg[key] == on)
        def warns(text, status): return Item(text, do(lambda: g.toggle_warning(status)), checked=lambda item: status in g.popup_on())
        menu = Menu(
            Item(f'Bambu Filament Guard {fg.VERSION}', None, enabled=False),
            Item(lambda item: g.last_text().replace('&', '&&'), None, enabled=False),      # a menu reads one "&" as "underline the next letter"
            Menu.SEPARATOR,
            Item('Check last plate again', do(g.check_last), default=True),
            Item('Check newest slice now', do(g.check_newest)),
            Item('Settings', Menu(
                option('One line when there is enough', 'ok_seconds', fg.DEFAULTS['ok_seconds'], 0),
                warns('Warn when a colour is not loaded', 'COLOUR'),
                warns("Warn when a spool's amount is unknown", 'UNKNOWN'),
                option('Check again at "Send print job"', 'at_send', True, False),
                option('Learn from prints, tray by tray', 'learn', True, False),
                option('Measure the reserve from past prints (experimental)', 'measured_reserve', True, False),
                Item('Reserve', Menu(*[Item(f'{p} % of the full spool', do(lambda p=p: g.set_option('spool_reserve_pct', p)),
                                            checked=lambda item, p=p: g.cfg['spool_reserve_pct'] == p, radio=True) for p in (2, 3, 5)])),
                Item('Start automatically', do(g.toggle_autostart), checked=lambda item: fg.starts_here()),   # this copy's own shortcut: one that starts another copy is no tick here
                option('Install updates automatically', 'auto_update', True, False),
                Item('Forget what was learned…', do(g.forget_learned)))),      # asks first, and here: beside Quit, one slip of the mouse emptied the history
            Item('Pause checks', do(g.toggle_pause), checked=lambda item: g.paused),
            Menu.SEPARATOR,
            Item('Self-test', do(g.run_selftest)),
            Item('Open log', do(g.open_log)),
            Item('Quit', do(g.quit)))
        self.icon = pystray.Icon(fg.APP, icon_image('muted'), 'Bambu Filament Guard', menu)
        self.icon.run_detached()

    def set(self, tone, text):
        if self.icon: self.icon.icon = icon_image(tone); self.icon.title = text[:120]

    def refresh(self):
        if self.icon: self.icon.update_menu()

    def visible(self, on):
        if self.icon and on != self.shown: self.shown = on; self.icon.visible = on

    def stop(self):
        if self.icon: self.icon.stop()
