"""Tests never touch the owner's real guard folder (issue 26)."""
import os

import filament_guard as fg
from conftest import REAL, real_files


def test_every_test_runs_with_the_state_in_a_folder_of_its_own(tmp_path):                # asks for no fixture: the isolation is automatic
    assert fg.STATE_DIR == str(tmp_path) != REAL
    assert os.path.dirname(fg.CONFIG) == str(tmp_path) and os.path.dirname(fg.CONFIG_BEFORE).startswith(str(tmp_path))


def test_the_log_and_the_state_are_written_in_that_folder(tmp_path):
    before = real_files()
    fg.log('a line from the isolation test'); fg.update_state(lambda st: st.setdefault('looked', {}).__setitem__('SERIAL', 1))
    assert 'a line from the isolation test' in (tmp_path / 'guard.log').read_text(encoding='utf-8') and fg.load_state()['looked'] == {'SERIAL': 1}
    assert real_files() == before or fg.is_running()
