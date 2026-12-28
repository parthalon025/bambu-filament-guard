"""Fixtures and markers for every test file."""
import gc
import os
import sys
import threading
import pytest
import filament_guard as fg
import guard_reader
import guard_tagcard
import guard_update


REAL = fg.STATE_DIR                                                                      # the owner's own folder (%LOCALAPPDATA%\\BambuFilamentGuard), read before any test can move it
WATCHED = ('guard.log', 'state.json', 'config.json')

def real_files():
    """(size, modified) of each file of the owner's folder that a test could write, None where there is none."""
    out = {}
    for name in WATCHED:
        try: st = os.stat(os.path.join(REAL, name)); out[name] = (st.st_size, st.st_mtime_ns)
        except OSError: out[name] = None
    return out


@pytest.fixture(autouse=True)
def state(tmp_path, monkeypatch):
    """The guard's state, log and settings in a folder of the test's own, for every test (autouse: a test that did not ask for
    it wrote to the owner's real folder, issue 26). A test that needs the path asks for `state` by name."""
    monkeypatch.setattr(fg, 'STATE_DIR', str(tmp_path)); monkeypatch.setattr(fg, 'CONFIG', str(tmp_path / 'config.json'))
    monkeypatch.setattr(fg, 'CONFIG_BEFORE', str(tmp_path / 'before' / 'config.json'))    # not a config.json that may lie beside the script
    monkeypatch.setattr(fg, 'BS_DATA', str(tmp_path / 'BambuStudio'))    # nor Bambu Studio's own: its printers would be judged against this machine's
    monkeypatch.setattr(fg, 'STARTUP_LNK', str(tmp_path / 'Startup' / 'Bambu Filament Guard.lnk'))    # nor this computer's own shortcut
    monkeypatch.setattr(fg, 'approval', lambda new=None: None)           # nor Windows' switch for this computer's Startup shortcut
    monkeypatch.setattr(fg, 'spawn', lambda cmd, folder: pytest.fail(f'a test started a program: {cmd}'))
    monkeypatch.setattr(guard_reader, 'winscard', lambda: (_ for _ in ()).throw(guard_reader.NoReader('no tag reader is connected')))    # nor a tag reader of this computer
    monkeypatch.setattr(guard_tagcard, 'SEEN', {'scan': None, 'busy': None, 'said': None})
    if 'guard_nozzle' in sys.modules: sys.modules['guard_nozzle'].STOPPING.clear()    # set for good by a test whose guard ended, as in a process that ends
    monkeypatch.setattr(guard_update, 'fetch', lambda url, most: pytest.fail(f'a test asked the internet for {url}'))
    return tmp_path


@pytest.fixture(scope='session', autouse=True)
def real_folder_untouched():
    """The backstop: the owner's own guard.log, state.json and config.json are as they were when the run ends. Where a guard
    is running, it writes them itself and nothing can be said, so the check is left out."""
    before = real_files(); yield
    try: running = fg.is_running()
    except (OSError, AttributeError): running = True
    assert running or real_files() == before, f'a test wrote to the real guard folder {REAL}: {before} -> {real_files()}'


def visible_windows():
    """{handle: window class} of the top-level windows of this process that Windows shows, on the screen or off it."""
    import ctypes, ctypes.wintypes as wt
    u, found = ctypes.WinDLL('user32'), {}
    def each(hwnd, _):
        pid = wt.DWORD(); u.GetWindowThreadProcessId(wt.HWND(hwnd), ctypes.byref(pid))
        if pid.value == os.getpid() and u.IsWindowVisible(wt.HWND(hwnd)):
            name = ctypes.create_unicode_buffer(80); u.GetClassNameW(wt.HWND(hwnd), name, 80); found[hwnd] = name.value
        return True
    u.EnumWindows(ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)(each), 0)
    return found


SHOWN, RUNNING, QUIET = {}, [''], []    # windows a quiet run has shown {handle: (class, test)}; the test running; non-empty while the run is quiet

def look():
    for hwnd, name in visible_windows().items(): SHOWN.setdefault(hwnd, (name, RUNNING[0]))

def pytest_runtest_logstart(nodeid):
    RUNNING[0] = nodeid

@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item):
    """A look as each test ends, before its windows are taken down: the watching thread could miss a short one. And what the
    tests left is collected here, on Tk's own thread (quiet_desktop)."""
    try: return (yield)
    finally:
        if QUIET:
            look()
            if gc.get_count()[0] > 20000: gc.collect()


@pytest.fixture(scope='session', autouse=True)
def quiet_desktop(request):
    """A run with no `desktop` test in it (the default, pytest.ini) leaves the developer's desktop alone (issue 41): Tk's
    windows stay withdrawn, the guard reads no pixel of the screen, and the run fails if a window of this process was
    shown all the same. A run that holds `desktop` tests has real windows for every test, as CI does.
    Python collects by itself on whichever thread allocates, so also on the watching one, and there each picture of a card
    waits a second for a main loop that is not there: tests/test_tagcard.py once took five minutes for half of one. So it
    does not while the run is quiet, and pytest_runtest_call does."""
    if sys.platform != 'win32' or any(item.get_closest_marker('desktop') for item in request.session.items):
        yield; return
    import tkinter as tk, guard_send
    stop = threading.Event()
    def watch():
        while not stop.wait(0.02): look()
    with pytest.MonkeyPatch.context() as mp:
        made = tk.Toplevel.__init__
        def withdrawn(self, *args, **kw): made(self, *args, **kw); self.withdraw()
        mp.setattr(tk.Toplevel, '__init__', withdrawn)
        mp.setattr(tk.Wm, 'deiconify', lambda self: None)
        mp.setattr(tk.Misc, 'focus_force', lambda self: None)            # nor is the keyboard taken from what the developer types in
        mp.setattr(guard_send.Desktop, 'pixels', lambda *a, **k: pytest.fail('a test not marked `desktop` read the screen'))
        watcher = threading.Thread(target=watch, daemon=True); QUIET.append(True); gc.disable(); watcher.start()
        try: yield
        finally: stop.set(); watcher.join(); QUIET.clear(); gc.enable()
    assert not SHOWN, f'windows were shown on the desktop (mark the test `desktop`, or keep its window withdrawn): {sorted({(test, name) for name, test in SHOWN.values()})}'


def pytest_collection_modifyitems(config, items):
    # A -m on the command line replaces the one of pytest.ini: "-m 'not simulation'" must not bring the desktop tests back.
    if 'desktop' not in config.option.markexpr:
        left = [item for item in items if item.get_closest_marker('desktop')]
        if left:
            config.hook.pytest_deselected(items=left); items[:] = [item for item in items if item not in left]
    # The card, the icon and the state file's named mutex call the Windows API: off Windows those tests cannot run, so
    # they are skipped and say why, rather than failing on ctypes.windll. CI runs on Windows, where every test runs.
    if sys.platform == 'win32': return
    skip = pytest.mark.skip(reason='needs Windows (the card, the icon or the named mutex call the Windows API)')
    for item in items:
        if 'windows' in item.keywords: item.add_marker(skip)
