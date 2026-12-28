"""Tests never touch the owner's real guard folder (issue 26), and the watch that keeps them off the desktop (issue 41)."""
import os
import re
import threading
from types import SimpleNamespace

import pytest

import filament_guard as fg
from conftest import QUIET, REAL, pytest_collection_modifyitems, real_files, visible_windows


def test_every_test_runs_with_the_state_in_a_folder_of_its_own(tmp_path):                # asks for no fixture: the isolation is automatic
    assert fg.STATE_DIR == str(tmp_path) != REAL
    assert os.path.dirname(fg.CONFIG) == str(tmp_path) and os.path.dirname(fg.CONFIG_BEFORE).startswith(str(tmp_path))


def test_the_log_and_the_state_are_written_in_that_folder(tmp_path):
    before = real_files()
    fg.log('a line from the isolation test'); fg.update_state(lambda st: st.setdefault('looked', {}).__setitem__('SERIAL', 1))
    assert 'a line from the isolation test' in (tmp_path / 'guard.log').read_text(encoding='utf-8') and fg.load_state()['looked'] == {'SERIAL': 1}
    assert real_files() == before or fg.is_running()


@pytest.mark.parametrize('expression, left_out', [('not simulation', True), ('', True), ('desktop', False), ('desktop or not desktop', False)])
def test_the_desktop_tests_run_only_when_m_names_desktop(expression, left_out):
    """A -m on the command line replaces the one of pytest.ini, so conftest.py leaves them out itself."""
    plain, marked = (SimpleNamespace(keywords={}, get_closest_marker=lambda name, has=has: has or None) for has in (False, True))
    gone, items = [], [plain, marked]
    config = SimpleNamespace(option=SimpleNamespace(markexpr=expression), hook=SimpleNamespace(pytest_deselected=lambda items: gone.extend(items)))
    pytest_collection_modifyitems(config, items)
    assert (items, gone) == (([plain], [marked]) if left_out else ([plain, marked], []))


def test_the_scripts_contributing_says_grab_the_screen_do_grab_it():
    """CONTRIBUTING.md gave studio_window.py pictures of the screen as its reason to be on it; it takes none."""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    def read(*path): return open(os.path.join(here, *path), encoding='utf-8').read()
    paragraph = next(line for line in read('CONTRIBUTING.md').split('\n') if 'their pictures are grabs' in line)
    named = re.findall(r'`(\w+\.py)`', paragraph.split('their pictures are grabs')[0])
    assert named and [name for name in named if 'ImageGrab.grab' not in read('.github', 'scripts', name)] == []


def test_in_a_quiet_run_nothing_a_test_left_is_collected_on_another_thread():
    """A card's pictures, collected on the thread that watches the desktop, waited a second each for Tk's main loop."""
    if not QUIET: pytest.skip('a run with real windows has no watching thread')
    gone = []
    class Left:
        def __init__(self): self.itself = self
        def __del__(self): gone.append(threading.current_thread())
    Left(); busy = threading.Thread(target=lambda: [[i] for i in range(50000)]); busy.start(); busy.join()
    assert not gone


@pytest.mark.windows
@pytest.mark.desktop
def test_the_watch_on_the_desktop_sees_a_window_that_is_shown():
    """What quiet_desktop (conftest.py) looks with: it sees a window on screen, and not one withdrawn."""
    import tkinter as tk
    try: root = tk.Tk()
    except tk.TclError: pytest.skip('no screen for Tk')
    try:
        root.withdraw(); root.update(); before = set(visible_windows())
        window = tk.Toplevel(root); window.update()
        assert int(window.wm_frame(), 16) in set(visible_windows()) - before
        window.withdraw(); window.update()
        assert int(window.wm_frame(), 16) not in visible_windows()
    finally: root.destroy()
