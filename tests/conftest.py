"""Fixtures and markers for every test file."""
import os
import sys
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


def pytest_collection_modifyitems(config, items):
    # The card, the icon and the state file's named mutex call the Windows API: off Windows those tests cannot run, so
    # they are skipped and say why, rather than failing on ctypes.windll. CI runs on Windows, where every test runs.
    if sys.platform == 'win32': return
    skip = pytest.mark.skip(reason='needs Windows (the card, the icon or the named mutex call the Windows API)')
    for item in items:
        if 'windows' in item.keywords: item.add_marker(skip)
