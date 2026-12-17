"""What the guard shows: the card inside Bambu Studio's window, and its icon in the notification area.

The card is a window of the guard that Bambu Studio's window owns: it is above that window and above nothing else,
moves, minimises and closes with it, follows its dark or light mode, and never takes the keyboard. After a slice it
sits in the bottom right corner of the preview, under the slicing result; when "Send print job" opens with a warning
standing, it sits beside that dialog."""
import os, time, ctypes, ctypes.wintypes as wt
import filament_guard as fg

# Colour tokens: every colour of the card and the icon is named here once, for Bambu Studio's dark and light mode, and used by name.
THEMES = {
    'dark': {'surface': '#1E1E22', 'raised': '#2D2D31', 'text': '#EFEFF0', 'muted': '#A8A8AD', 'border': '#4C4C55', 'ok': '#00AE42', 'warn': '#F5A623', 'danger': '#F2545B'},
    'light': {'surface': '#FFFFFF', 'raised': '#F3F3F5', 'text': '#262E30', 'muted': '#6B6B70', 'border': '#CECECE', 'ok': '#00893A', 'warn': '#B45309', 'danger': '#C62828'},
}
STATUS_LOOK = {'OK': ('Enough', 'ok'), 'TIGHT': ('Tight', 'warn'), 'SPLIT': ('Needs two spools', 'warn'), 'UNKNOWN': ('Unknown', 'muted'),
               'SHORT': ('Not enough', 'danger'), 'MISSING': ('Not loaded', 'danger'), 'COLOUR': ('Colour not loaded', 'danger')}
SPACE = 6                               # the spacing unit of the card, in pixels at 100 % scaling
CARD_RIGHT, CARD_BOTTOM = 90, 56        # the card's distance from the right and bottom edge of Bambu Studio's window (pixels at 100 %):
                                        # in line with the "Slicing Result" panel above it, clear of the two layer sliders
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
    """The colour of the square before a row: the filament's own when it is '#RRGGBB', else the theme's neutral one. The
    G-code's text was passed on as it came, and one Tk refuses (five digits, a name it does not know) raised inside
    show(), after the window was made: that warning never showed."""
    return colour if isinstance(colour, str) and len(colour) == 7 and colour[0] == '#' and all(c in '0123456789abcdefABCDEF' for c in colour[1:]) else t['raised']

def amounts_text(res):
    """Whose the amounts under "Has" are, for the rows shown, as the footnote's clause ('; the amounts are ...', or '' when
    no row has one): "the AMS's estimate" stood under amounts entered by hand too, and for a printer without an AMS."""
    known = {t['label']: t for r in res['rows'] for t in r['trays'] if t['grams'] is not None}
    typed = [label for label, t in known.items() if t.get('entered')]; read = [label for label in known if label not in typed]
    whose = "the printer's" if any(label.startswith('Ext') for label in read) else "the AMS's"
    if read: return f'; the amounts are {whose} estimate' + (f", but for {' and '.join(typed)}: entered by hand, less the prints since" if typed else '')
    return '; the amounts are the ones entered by hand, less the prints since' if typed else ''

def tone_of(res):
    return 'muted' if res['error'] else {0: 'ok', 1: 'muted', 2: 'warn', 3: 'warn', 4: 'danger'}[fg.SEVERITY[res['worst']]]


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


# ---------------------------------------------------------------- the card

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
            r, area, gap = wt.RECT(), work_area(self.owner), int(2 * SPACE * scale)
            u32.GetWindowRect(owner, ctypes.byref(r))
            x = r.right + gap if r.right + gap + w <= area.right else r.left - gap - w
            spot = (max(area.left, x), max(area.top, min(r.top, area.bottom - h)))
        else:                                                                # in the bottom right corner of the main window, and on the screen that window is on:
            r, p, area = wt.RECT(), wt.POINT(), work_area(self.owner)        # put by the corner alone, a card larger than the window had its header, ✕ and headline off the screen
            u32.GetClientRect(owner, ctypes.byref(r)); p.x, p.y = r.right, r.bottom; u32.ClientToScreen(owner, ctypes.byref(p))
            x, y = p.x - int(CARD_RIGHT * scale) - w, p.y - int(CARD_BOTTOM * scale) - h
            spot = (max(area.left, min(x, area.right - w)), max(area.top, min(y, area.bottom - h)))
        if spot != self.spot: self.spot = spot; self.win.geometry(f'+{spot[0]}+{spot[1]}')

    # -- building blocks
    def _open(self, pid=None, beside=None, hold=False):
        import tkinter as tk
        self._unask()
        if self.is_open(): self.win.destroy()
        t = self.t = theme()
        self.beside = beside if visible(beside) else None
        self.owner, self.spot, self.held, self.closes_after = self.beside or studio_window(pid), None, False, 0
        if self.owner and u32.IsIconic(wt.HWND(self.owner)) and not hold: self.owner = None      # Bambu Studio is minimised and this card was asked for: a window of its own
        w = self.win = tk.Toplevel(self.root, bg=t['surface'], padx=3 * SPACE, pady=2 * SPACE, highlightthickness=1, highlightbackground=t['border'])
        w.withdraw(); w.title('Bambu Filament Guard'); w.protocol('WM_DELETE_WINDOW', self.close)
        if self.owner: w.overrideredirect(True)
        else: w.attributes('-topmost', True); w.resizable(False, False)
        head = tk.Frame(w, bg=t['surface']); head.grid(row=0, column=0, sticky='ew'); head.columnconfigure(0, weight=1)
        self._label(head, 'Filament check', 'muted', 9, True, row=0, column=0)
        tk.Button(head, text='✕', command=self.close, bg=t['surface'], fg=t['muted'], activebackground=t['raised'], activeforeground=t['text'], relief='flat', bd=0,
                  font=('Segoe UI', 9), padx=SPACE, pady=0, takefocus=0).grid(row=0, column=1, sticky='e')
        return w

    def _label(self, parent, text, colour='text', size=10, bold=False, wrap=0, **grid):
        import tkinter as tk
        l = tk.Label(parent, text=text, bg=parent['bg'], fg=self.t[colour], font=('Segoe UI', size, 'bold' if bold else 'normal'), justify='left', anchor='w', wraplength=wrap)
        l.grid(sticky='w', **grid); return l

    def _button(self, parent, text, command, focus=False, **grid):
        """focus: a button of a window that takes the keyboard (the amount window), reached by Tab and pressed by Return;
        the card's own never take the focus."""
        import tkinter as tk
        t = self.t
        # A border: 'raised' on 'surface' is 1.11 to 1 in the light theme, plain text to the eye. It is a frame of the
        # border's colour one pixel around the button: Windows draws no highlight ring on a flat button (seen in the
        # release workflow's pictures, where an Entry has its ring and a button had none).
        edge = tk.Frame(parent, bg=t['border'])
        b = tk.Button(edge, text=text, command=command, bg=t['raised'], fg=t['text'], activebackground=t['border'], activeforeground=t['text'],
                      disabledforeground=t['muted'], relief='flat', bd=0, font=('Segoe UI', 9), padx=2 * SPACE, pady=SPACE // 2, takefocus=1 if focus else 0, highlightthickness=0)
        b.pack(padx=1, pady=1)
        if focus:                                                           # the keyboard's place shows on the edge, as on the fields
            b.bind('<Return>', lambda event: command())
            b.bind('<FocusIn>', lambda event: edge.configure(bg=t['ok'])); b.bind('<FocusOut>', lambda event: edge.configure(bg=t['border']))
        edge.grid(**grid); return b

    def _place(self):
        """Puts the finished card on the screen: inside the window that owns it, without activating it."""
        w = self.win; w.update_idletasks()
        if not self.owner:
            w.geometry(f'+{w.winfo_screenwidth() - w.winfo_reqwidth() - 48}+72'); w.deiconify(); self._shown(); return
        if u32.IsIconic(wt.HWND(self.owner)): self.held = True; return     # minimised, and the card can wait (hold): shown when the window is back
        self._attach()

    def _attach(self):
        w = self.win
        self.follow(); w.deiconify(); w.update_idletasks()
        hwnd = wt.HWND(int(w.wm_frame(), 16))
        setlong, getlong = u32.SetWindowLongPtrW, u32.GetWindowLongPtrW
        setlong.argtypes, setlong.restype, getlong.argtypes, getlong.restype = (wt.HWND, ctypes.c_int, ctypes.c_void_p), ctypes.c_void_p, (wt.HWND, ctypes.c_int), ctypes.c_void_p
        setlong(hwnd, -8, self.owner)                                                    # GWLP_HWNDPARENT: Bambu Studio's window owns the card
        setlong(hwnd, -20, (getlong(hwnd, -20) or 0) | 0x08000000 | 0x00000080)          # GWL_EXSTYLE: never activated, no taskbar button
        u32.SetWindowPos(hwnd, wt.HWND(0), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)         # to the top of its owner's windows: no move, no size, no activation
        self._shown()

    def _shown(self):
        """The card is on screen. One that closes itself counts its seconds from now: from when it was made, a card held
        while Bambu Studio was minimised could go before anyone saw it."""
        seconds, self.closes_after, w = self.closes_after, 0, self.win
        if seconds: w.after(int(seconds * 1000), lambda: self.close() if self.win is w else None)

    # -- the cards
    def show(self, res, brief=0, beside=None, hold=False):
        """brief: seconds after which a card of one line closes itself; 0 = the full card, which stays until closed.
        beside: the handle of a dialog to stand next to, instead of the corner of the main window.
        hold: while Bambu Studio is minimised, wait unshown until it is back (the answer to a slice nobody asked to see now)."""
        import tkinter as tk
        w, t = self._open(res.get('pid'), beside, hold), self.t
        self.one_line = bool(brief)
        self._label(w, fg.headline(res), tone_of(res), 12, True, row=1, column=0)
        n = res.get('unchecked') or 0                                        # at "Send print job", of a project with more plates than are checked there
        more = (f" {n} older plate{'s' if n != 1 else ''} of the project {'were' if n != 1 else 'was'} not checked: "
                f'at "Send print job" only the {fg.SEND_MOST} sliced last are.' if n else '')
        then = when_text(res)
        if then: more += ' "Check again" asks the printer now.'
        if brief:
            line = tk.Frame(w, bg=t['surface']); line.grid(row=2, column=0, sticky='ew'); line.columnconfigure(0, weight=1)
            p = res['printer']
            busy = ((', less what the print running there still needs' + fg.known_text(p) if p.get('counted') else ', which is printing a job the guard could not count')
                    + fg.beyond_text(p)) if p['state'] in fg.BUSY else ''
            text = 'Ignored for this plate' if res.get('ignored') else f"{len(res['rows'])} filament{'s' if len(res['rows']) != 1 else ''} against the spools on the {p.get('name') or p['model']}" + busy
            if p.get('unlearned'): text += '; what was learned could not be used'
            self._label(line, text, 'muted', 9, wrap=520, row=0, column=0)   # with a print running it is some 190 characters: unwrapped, wider than a small window
            self._button(line, 'Details', lambda: self.act('details', res), row=0, column=1, padx=(3 * SPACE, 0))
            self.closes_after = brief
            return self._place()
        if res['error']:
            self._label(w, res['error'][:1].upper() + res['error'][1:] + '.', wrap=560, row=2, column=0)
            if more: self._label(w, ((f'Checked {then}.' if then else '') + more).strip(), 'muted', 9, wrap=560, row=4, column=0, pady=(2 * SPACE, 0))
        else:
            sub = ' · '.join(x for x in (res['title'] + (f" × {res['times']}" if res['times'] != 1 else ''), f"plate {res['plate_no']}" if res.get('plate_no') else '',
                                         res['model'], f"prints in {res['time']}" if res['time'] and res['times'] == 1 else '') if x)
            self._label(w, sub, 'muted', 9, wrap=620, row=2, column=0, pady=(0, 2 * SPACE))      # the title is as long as its file's name: unwrapped, it made the card that wide
            table = tk.Frame(w, bg=t['surface']); table.grid(row=3, column=0, sticky='w')
            for col, head_text in enumerate(('', 'Filament', 'Needs', 'Spool', 'Has', 'Result')):
                self._label(table, head_text, 'muted', 9, row=0, column=col, padx=(0, 3 * SPACE), pady=(0, SPACE))
            for i, r in enumerate(res['rows'], start=1):
                tk.Frame(table, bg=swatch(r['colour'], t), width=18, height=18, highlightthickness=1, highlightbackground=t['border']).grid(row=2 * i, column=0, padx=(0, 2 * SPACE), pady=SPACE // 2)
                name = f"{r['slot']}  {r['name'] or r['type']}" + (f"  ({r['nozzle']} nozzle)" if r['nozzle'] else '')
                word, colour = STATUS_LOOK[r['status']]
                for col, (text, c, bold) in enumerate(((name, 'text', False), (fg.need_text(r), 'text', False), (fg.tray_text(r), 'text', False),
                                                       (fg.has_text(r), 'text', False), (word, colour, True)), start=1):
                    self._label(table, text, c, 10, bold, row=2 * i, column=col, padx=(0, 3 * SPACE))
                if r['note']: self._label(table, r['note'][:1].upper() + r['note'][1:], 'muted', 9, wrap=600, row=2 * i + 1, column=1, columnspan=5, pady=(0, SPACE // 2))
            p, job = res['printer'], fg.job_text(res['printer'])
            told, runs, needs, hold = (f'reported them {then}', 'then', 'needed', 'held') if then else ('reports them', 'now', 'needs', 'hold')
            if p['state'] in fg.BUSY and p.get('counted'):
                spools = f"Spools as the {p.get('name') or p['model']} {told}, less what the print running there{' then' if then else ''}{job} still {needs}{fg.known_text(p)}{amounts_text(res)}."
            else:
                spools = f"Spools as the {p.get('name') or p['model']} {told}{'' if then else ' now'}{amounts_text(res)}." + (
                    f" It {'was' if then else 'is'} printing {runs}{job}: that job {'was' if then else 'is'} still drawing from these spools, and the guard could not count what it still {needs}."
                    if p['state'] in fg.BUSY else '')
            spools += ''.join(f" The print running {runs} {needs} {g:.0f} g more of {label}'s filament than the loaded spools {hold}." for label, g in (p.get('beyond') or {}).items())
            for key in ('reserve', 'unlearned'):
                if p.get(key): spools += f" {p[key][:1].upper()}{p[key][1:]}."
            switch = fg.switch_text(res)
            if switch: spools += f" {switch[:1].upper()}{switch[1:]}."
            if res.get('weigh'):
                spools += f" Weighing the spool in {res['weigh']['label']} would settle it: the guard then counts that spool by what it held."
            ignored = (f' Ignored for this plate of the project: it shows as one line for {fg.IGNORE_DAYS} days from then, unless a result changes or a filament '
                       f'falls more than {fg.IGNORE_GROWTH:g} g further short.') if res.get('ignored') else ''
            self._label(w, spools + ignored + more, 'muted', 9, wrap=620, row=4, column=0, pady=(2 * SPACE, 0))
        bar = tk.Frame(w, bg=t['surface']); bar.grid(row=5, column=0, sticky='w', pady=(2 * SPACE, 0))
        again = self._button(bar, 'Check again', None, row=0, column=0, padx=(0, SPACE))
        again.configure(command=lambda: (again.configure(text='Checking…', state='disabled'), self.act('recheck', res)))
        col = 1
        if not res['error']:
            if res.get('ignored') or (fg.SEVERITY[res['worst']] >= 2 and fg.ignore_key(res)):     # no key: a project never saved, checked from no G-code the guard knows
                self._button(bar, 'Stop ignoring' if res.get('ignored') else 'Ignore for this plate', lambda: self.act('ignore', res), row=0, column=col, padx=(0, SPACE)); col += 1
            seen = set()
            for r in res['rows']:
                for tray in r['trays']:
                    if tray['label'] in seen or not (tray['grams'] is None or tray.get('entered')): continue
                    seen.add(tray['label'])
                    self._button(bar, f"Amount in {tray['label']}…", lambda tray=tray: self.ask_amount(res, tray), row=0, column=col, padx=(0, SPACE)); col += 1
            if res.get('weigh') and not res['error']:
                tray = res['weigh']
                self._button(bar, f"Weigh {tray['label']}…", lambda: self.ask_amount(res, tray, weigh=True), row=0, column=col, padx=(0, SPACE)); col += 1
        self._place()
        # Offered: not again for a week (this tray) or a day (any). Noted only once the card is placed: the card is made
        # unseen, and a note that failed before this (the state file held elsewhere) left a warning that never showed.
        if not res['error'] and res.get('weigh'): self.act('asked', res, res['weigh'])

    def note(self, headline, lines, tone='muted', pid=None, beside=None, buttons=()):
        """A card that says something other than a result: the self-test, the welcome after installing. beside: as for show.
        buttons: [(text, what it does)] under the lines, for a card that asks before something is done."""
        import tkinter as tk
        w = self._open(pid, beside); self.one_line = False
        self._label(w, headline, tone, 12, True, row=1, column=0, pady=(0, SPACE))
        for i, (mark, text) in enumerate(lines):
            self._label(w, {True: '✓  ', False: '✗  ', None: '–  '}[mark] + text, {True: 'text', False: 'danger', None: 'muted'}[mark], 9, wrap=620, row=2 + i, column=0)
        if buttons:
            bar = tk.Frame(w, bg=self.t['surface']); bar.grid(row=2 + len(lines), column=0, sticky='w', pady=(2 * SPACE, 0))
            for col, (text, then) in enumerate(buttons): self._button(bar, text, then, row=0, column=col, padx=(0, SPACE))
        self._place()

    def line(self, text, tone='muted', seconds=0, pid=None, hold=False):
        """A card of one line that is not a result: a check under way, the guard's start. seconds: it closes itself
        after them; 0 = it stays until something replaces or closes it. Returns its window."""
        w = self._open(pid, None, hold); self.one_line = True
        self._label(w, text, tone, 12, True, row=1, column=0)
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
        t = self.t; d = self.asking = tk.Toplevel(self.root, bg=t['surface'], padx=3 * SPACE, pady=3 * SPACE)
        d.title('Bambu Filament Guard'); d.attributes('-topmost', True); d.resizable(False, False)
        self._label(d, f"Filament {'on the spool' if weigh else 'left'} in {tray['label']} ({tray['name'] or tray['type']})", size=10, bold=True, row=0, column=0, columnspan=3)
        self._label(d, 'Put the spool on a scale. The filament is what the scale shows less the empty spool (a Bambu spool: about 250 g; 0 if you weighed the filament alone). '
                       + (f"The printer reads {tray['reading']:.0f} g; from now on the guard counts this spool with no more than it held, and a spool weighed near empty "
                          'teaches it what the tray reads at empty. Before Save the spool must be back in its tray and read by the printer: Save asks the printer what the tray reads then.' if weigh else
                          'The guard counts down from this with every print it sees start; a print it cannot count makes the amount unknown again.'
                          + (' The guard is not running: the amount is kept, and counted down only while the guard runs.' if self.alone and not fg.is_running() else '')),
                    'muted', 9, wrap=420, row=1, column=0, columnspan=3, pady=(SPACE, 2 * SPACE))
        last = self.empty_spool                                             # the last weight above 0; a config.json that holds anything else starts as a new one does
        if isinstance(last, bool) or not isinstance(last, (int, float)) or not 0 < last <= 5000: last = fg.DEFAULTS['empty_spool_g']
        now = None if weigh else counted_now(res, tray)
        dated = None if weigh or now is not None else last_counted(res, tray)
        if dated:                                                           # said, and not put in the scale's field: the amount is what the user types, and the guard assumes nothing
            self._label(d, f'Last counted: {dated[0]:.0f} g, out of date' + (f': {dated[1]}' if dated[1] else '') + '. If this is the same spool and nothing was printed from it since, it still holds that.',
                        'muted', 9, wrap=420, row=2, column=0, columnspan=3, pady=(0, 2 * SPACE))
        scale, spool = tk.StringVar(value='' if now is None else f'{now + last:.0f}'), tk.StringVar(value=f'{last:g}')
        opened = (scale.get(), spool.get())                                 # with a figure of the guard's own in it: saved as it opened, it is no amount anyone entered
        own = lambda: bool(opened[0]) and scale.get() == opened[0]          # nor while the scale's field is as it opened: nothing was weighed, whatever the empty spool's field holds by then
        def field(row, text, var):
            self._label(d, text, size=9, row=row, column=0, padx=(0, 2 * SPACE))
            e = tk.Entry(d, textvariable=var, width=10, bg=t['raised'], fg=t['text'], insertbackground=t['text'], relief='flat', font=('Segoe UI', 11),
                         highlightthickness=1, highlightbackground=t['border'], highlightcolor=t['ok'])
            e.grid(row=row, column=1, sticky='w', ipady=SPACE // 2, pady=(0, SPACE)); return e
        entry, empty = field(3, 'On the scale, in grams', scale), field(4, 'Empty spool, in grams', spool)
        result = self._label(d, '', size=10, bold=True, wrap=420, row=5, column=0, columnspan=3)
        wrong = self._label(d, '', 'danger', 9, wrap=420, row=6, column=0, columnspan=3)
        doubted = []                                                        # a weigh-in far from the reading has had its line shown: Save again saves it
        def tare(): return fg.typed_grams(spool.get()) if spool.get().strip() else 0
        def show(*_):
            grams, _why = fg.filament_on(scale.get(), spool.get())
            if own() and spool.get() != opened[1]:                          # the empty spool's weight alone changed: what Save will do with it
                result.configure(text=f'{now:.0f} g of filament as counted: ' + (f'only the empty spool, {tare():g} g, is kept' if 0 < (tare() or 0) <= 5000 else 'no amount is entered'))
            else: result.configure(text='' if grams is None else f'{grams:.0f} g of filament' + ('' if tare() else ': nothing taken off for the spool'))
            wrong.configure(text=''); del doubted[:]                        # a number changed: asked anew
        scale.trace_add('write', show); spool.trace_add('write', show); show()
        def unsaved(e): return f'Not saved: {e if isinstance(e, fg.StateBusy) else e.__class__.__name__}. Save again in a moment.'
        def done(grams):                                                    # stored first, closed after: closed first, the window took the weight typed with it when the state file was held elsewhere
            try: self.act('amount', res, (tray, grams))
            except OSError as e: wrong.configure(text=unsaved(e)); return False
            d.destroy(); return True
        # A weigh-in is kept or refused by the guard once it has asked the printer, and until then its window stays open:
        # closed at Save, it had gone, with the weight typed, before the guard refused a spool that was still on the scale.
        waits = []                                                          # the weigh-in the guard is asking the printer about: Save does nothing meanwhile
        def answered(why, spool_g):                                         # from the guard: kept ('') or why not. False when the window has gone all the same (Escape, its card closed)
            if not d.winfo_exists(): return False
            del waits[:]; save.configure(text='Save', state='normal')
            if why: wrong.configure(text=why); return True
            d.destroy()
            if spool_g: self.act('spool', res, spool_g)
            return True
        def accept(*_):
            if waits: return                                                # Return in a field, or on the button, does not ask whether the button can be pressed
            if own():                                                       # nothing entered, and the plate checked again: the card is older than the figure this window showed.
                spool_g = tare() if spool.get() != opened[1] else 0         # The empty spool's weight changed beside it is kept for the next window, and no more: 250 changed to
                if spool_g is None or not 0 <= spool_g <= 5000: wrong.configure(text=fg.filament_on(scale.get(), spool.get())[1]); return   # 212 g was entered as 38 g more filament, weighed now
                d.destroy()
                if spool_g: self.act('spool', res, spool_g)
                self.act('recheck', res); return
            grams, why = fg.filament_on(scale.get(), spool.get())
            if grams is None: wrong.configure(text=why); return
            doubt = fg.weigh_doubt(grams, tray['reading']) if weigh else ''
            if doubt and not doubted: doubted.append(grams); wrong.configure(text=doubt); return
            spool_g = tare()
            if not weigh:
                if done(grams) and spool_g: self.act('spool', res, spool_g) # after the amount, which it must not cost: the next window starts with this spool's weight (not with 0)
                return
            waits.append(grams); save.configure(text='Asking the printer…', state='disabled'); wrong.configure(text='')
            try: self.act('weigh', res, (tray, grams, lambda why='': answered(why, spool_g)))
            except OSError as e: answered(unsaved(e), 0)
        bar = tk.Frame(d, bg=t['surface']); bar.grid(row=7, column=0, columnspan=3, sticky='w', pady=(SPACE, 0))
        save = self._button(bar, 'Save', accept, focus=True, row=0, column=0)
        if not weigh and (tray.get('entered') or tray.get('stale')): self._button(bar, 'Forget this amount', lambda: done(None), focus=True, row=0, column=1, padx=(SPACE, 0))
        for e in (entry, empty): e.bind('<Return>', accept)
        d.bind('<Escape>', lambda e: d.destroy())
        d.update_idletasks()
        # Above the card's corner, on the screen the card is on: held to x and y of 0 or more, it opened a screen away
        # from the card with Bambu Studio left of or above the primary screen. The gap is scaled like the card's distances.
        (x, y), w, h = self.spot or (200, 200), d.winfo_reqwidth(), d.winfo_reqheight()
        y -= h + int(8 * SPACE * d.winfo_fpixels('1i') / 96.0)
        area = work_area(self.owner or int((self.win if self.is_open() else d).wm_frame(), 16))
        if area.right - area.left >= w and area.bottom - area.top >= h: x, y = min(max(area.left, x), area.right - w), min(max(area.top, y), area.bottom - h)
        d.geometry(f'+{x}+{y}')
        d.focus_force(); entry.focus_set(); entry.select_range(0, 'end')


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
    t = THEMES['dark']; im = Image.new('RGBA', (64, 64), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    d.ellipse((3, 3, 61, 61), fill=t[tone]); d.ellipse((13, 13, 51, 51), outline=t['surface'], width=4); d.ellipse((24, 24, 40, 40), fill=t['surface'])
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
