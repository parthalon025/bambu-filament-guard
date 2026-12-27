"""The guard installs new releases of itself (guard_update, issue 46). GitHub is stood in for by `fetch`."""
import ast
import contextlib
import ctypes
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import sys
import time
import types
import zipfile

import pytest

import filament_guard as fg
import guard_update as gu


def packed(version='9.0.0', extra=()):
    """A release's zip: just the files a whole guard has to have."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as z:
        for name in ('python.exe', 'pythonw.exe', 'app/filament_guard.py', 'app/guard_update.py'): z.writestr('BambuFilamentGuard/' + name, f"VERSION = '{version}'\n")
        for name in extra: z.writestr(name, 'x')
    return out.getvalue()

def release(data=b'', version='9.0.0', **change):
    name = f'BambuFilamentGuard-{version}.zip'
    asset = {'name': name, 'digest': 'sha256:' + hashlib.sha256(data).hexdigest(), 'browser_download_url': f'{gu.FILES}v{version}/{name}'}
    return {'tag_name': 'v' + version, 'draft': False, 'prerelease': False, 'assets': [dict(asset, **change)]}

@pytest.fixture
def github(monkeypatch, tmp_path):
    """GitHub, with version 9.0.0 out, and a packaged guard that asks it: .release and .zip are what it
    gives. asked: the addresses that were fetched."""
    class GitHub:
        def __init__(self): self.zip = packed(); self.release, self.asked = release(self.zip), []
        def fetch(self, url, most):
            self.asked.append(url); answer = json.dumps(self.release).encode() if url == gu.LATEST else self.zip
            if isinstance(answer, Exception): raise answer
            return answer
    hub, root = GitHub(), tmp_path / 'installed'
    gu.unpack(packed('1.0.0'), str(tmp_path / 'unpacked')); os.rename(tmp_path / 'unpacked' / 'BambuFilamentGuard', root)
    monkeypatch.setattr(gu, 'fetch', hub.fetch); monkeypatch.setattr(gu, 'root_of', lambda: str(root)); monkeypatch.setattr(gu, 'try_start', lambda root, version: None)
    monkeypatch.setattr(gu, 'flushed', lambda folder: None); monkeypatch.setattr(fg, 'held_by_one', lambda name: False); hub.root = str(root)
    return hub

def looked(idle=False):
    """An Updater after its first look has ended."""
    u = gu.Updater(); u.look(idle)
    if u.work: u.work.join(10)
    return u

def test_a_new_release_is_put_in_place_once_bambu_studio_is_closed_and_no_guard_runs(state, github, monkeypatch):
    started = []; monkeypatch.setattr(fg, 'spawn', lambda cmd, folder: started.append(cmd))
    u = looked(); u.look(idle=False); assert u.ready and started == []
    u.look(idle=True); assert u.ready is None
    assert started == [[os.path.join(gu.staging(), 'BambuFilamentGuard', 'pythonw.exe'), os.path.join(gu.staging(), 'BambuFilamentGuard', 'app', 'filament_guard.py'), 'swap', github.root]]

def test_it_waits_while_setup_installs(state, github, monkeypatch):
    u = looked(); monkeypatch.setattr(fg, 'held_by_one', lambda name: name.endswith('-setup')); u.look(idle=True); assert u.ready

def test_github_is_asked_once_a_day_and_after_an_hour_when_that_failed(state, github):
    looked(); assert github.asked == [gu.LATEST, github.release['assets'][0]['browser_download_url']]
    u = gu.Updater(); at = gu.kept()['looked']
    assert not u.due(at + gu.DAY - 1) and u.due(at + gu.DAY) and u.due(at - 5)
    gu.keep(error='no internet', hourly=True); assert not u.due(at + gu.HOUR - 1) and u.due(at + gu.HOUR)

@pytest.mark.parametrize('version', [fg.VERSION, '1.4.0', '0.9.9'])
def test_the_same_or_an_older_version_is_not_downloaded(state, github, version):
    github.release = release(github.zip, version); u = looked(); assert u.ready is None and github.asked == [gu.LATEST] and 'error' not in gu.kept()

@pytest.mark.parametrize('change, why', [
    ({'digest': 'sha256:' + '0' * 64}, 'does not match'), ({'digest': None}, 'gives no SHA-256'), ({'browser_download_url': 'https://example.com/BambuFilamentGuard-9.0.0.zip'}, "not at this repository's address"),
    ({'name': 'other.zip'}, 'has no BambuFilamentGuard-9.0.0.zip')])
def test_a_file_that_is_not_the_published_one_is_refused(state, github, change, why):
    github.release = release(github.zip, **change); u = looked()
    assert u.ready is None and why in gu.kept()['error'] and not os.path.exists(gu.staging())

@pytest.mark.parametrize('change', [{'draft': True}, {'prerelease': True}, {'tag_name': 'v9.0.0-rc1'}, {'tag_name': None}])
def test_a_draft_or_a_pre_release_is_no_release(state, github, change):
    github.release = dict(github.release, **change); assert looked().ready is None and github.asked == [gu.LATEST]

@pytest.mark.parametrize('path', ['BambuFilamentGuard/../../evil.txt', 'evil.txt', 'BambuFilamentGuard/C:evil.txt', 'BambuFilamentGuard\\..\\..\\evil.txt'])
def test_a_zip_with_a_path_outside_its_folder_is_refused(state, github, path):
    github.zip = packed(extra=[path]); github.release = release(github.zip)
    assert looked().ready is None and 'does not belong' in gu.kept()['error'] and not os.path.exists(gu.staging())

def test_without_internet_nothing_changes_and_the_log_says_it_once(state, github, monkeypatch):
    def gone(url, most): raise OSError('no route')
    monkeypatch.setattr(gu, 'fetch', gone); monkeypatch.setattr(gu, 'SAID', set()); looked(); gu.keep(looked=0); looked()
    assert (state / 'guard.log').read_text().count('no route') == 1

def test_turned_off_it_asks_nothing(state, github):
    (state / 'config.json').write_text('{"auto_update": false}')
    assert looked().ready is None and github.asked == [] and gu.words() == (None, 'It does not update itself: turned off in the settings, or config.json or update.json cannot be read')

def test_turned_off_after_the_download_nothing_is_installed(state, github):
    u = looked(); (state / 'config.json').write_text('{"auto_update": false}'); u.look(idle=True); assert u.ready is None

def test_a_version_that_did_not_start_here_is_not_tried_again(state, github, monkeypatch):
    gu.keep(failed=['9.0.0']); assert looked().ready is None and github.asked == [gu.LATEST]

def test_a_new_version_that_does_not_load_is_not_installed(state, github, monkeypatch):
    def broken(root, version): raise gu.UpdateError('it does not start here: no Tk')
    monkeypatch.setattr(gu, 'try_start', broken); assert looked().ready is None and gu.kept()['error'] == 'it does not start here: no Tk'
    gu.keep(looked=0); github.asked.clear(); looked(); assert github.asked == [gu.LATEST] and 'did not start on this computer' in gu.words()[1]     # and it is not fetched again

def test_a_guard_from_source_is_told_once_and_left_alone(state, github, monkeypatch):
    monkeypatch.setattr(gu, 'root_of', lambda: None)
    assert looked().ready is None and github.asked == [gu.LATEST]
    assert gu.news() == 'Bambu Filament Guard 9.0.0 is out: this copy runs from source, update it with git' and gu.news() == ''

@pytest.mark.parametrize('url', ['http://github.com/x', 'file:///C:/x', 'ftp://x'])
def test_only_https_is_fetched(url, monkeypatch):
    spec = importlib.util.spec_from_file_location('fresh_update', gu.__file__); fresh = importlib.util.module_from_spec(spec); spec.loader.exec_module(fresh)   # `fetch` itself: conftest stands in for the module's
    with pytest.raises(fresh.UpdateError): fresh.fetch(url, 10)
    with pytest.raises(fresh.UpdateError): fresh.HttpsOnly().redirect_request(None, None, 302, '', {}, url)

@pytest.mark.parametrize('text', ['{"auto_update": false, "margin_pct": 25,}', '{"auto_update": "off"}', '{"auto_update": 0}', '[]'])
def test_a_slip_in_the_settings_does_not_turn_updates_on(state, github, text):
    """load_config puts the default, on, in the place of what it cannot use."""
    (state / 'config.json').write_text(text); assert looked().ready is None and github.asked == [] and not (state / 'guard.log').exists()

def test_a_download_that_is_refused_is_not_fetched_again_within_the_day(state, github):
    github.release = release(github.zip, digest='sha256:' + '0' * 64); looked(); at = gu.kept()['looked']; assert not gu.Updater().due(at + gu.HOUR) and gu.Updater().due(at + gu.DAY)

def test_the_failed_versions_outlive_a_damaged_note(state):
    gu.keep(failed=['9.0.0']); gu.keep(looked=1.0); (state / 'update.json').write_text(''); gu.keep(looked=2.0); assert gu.kept()['failed'] == ['9.0.0']

# ---- the exchange

class Off(BaseException):
    """The computer goes off."""

@pytest.fixture
def exchange(state, tmp_path, monkeypatch):
    """swap() of an unpacked 9.0.0 (this process, it is taken for) for an installed 1.0.0, with the Startup shortcut in `link` and the
    listeners started in `started`, by version; those of `fails` do not come up."""
    class X: root, started, fails, link, runs = tmp_path / 'Guard', [], set(), [None], [True]
    for version, to in (('1.0.0', X.root), ('9.0.0', tmp_path / 'fresh')):
        gu.unpack(packed(version), str(tmp_path / 'u')); os.rename(tmp_path / 'u' / 'BambuFilamentGuard', to)
    X.link[0] = (str(X.root / 'pythonw.exe'), 'listen', str(X.root / 'app'))
    def comes_up(root):
        X.started.append(gu.version_in(root)); X.runs[0] = X.started[-1] not in X.fails; return X.runs[0]
    def stop(wait=10, update=True): X.runs[0] = False; return 'stopped'
    monkeypatch.setattr(gu, 'root_of', lambda: str(tmp_path / 'fresh')); monkeypatch.setattr(fg, 'VERSION', '9.0.0'); monkeypatch.setattr(fg, 'HERE', str(tmp_path / 'fresh' / 'app'))
    monkeypatch.setattr(gu, 'comes_up', comes_up); monkeypatch.setattr(fg, 'stop', stop); monkeypatch.setattr(fg, 'listening', lambda: X.runs[0]); monkeypatch.setattr(fg, 'studio_open', lambda: False)
    monkeypatch.setattr(fg, 'sole_guard', lambda name=fg.MUTEX: 0); monkeypatch.setattr(gu.time, 'sleep', lambda s: None)
    monkeypatch.setattr(fg, 'shortcut_folder', lambda: X.link[0][2]); monkeypatch.setattr(fg, 'shell_link', lambda path, make=None: X.link.__setitem__(0, make[:3]))
    X.version = lambda tail='': gu.version_in(str(X.root) + tail)
    X.linked = lambda: (X.link[0][0], X.link[0][1].split()[-1]) == (str(X.root / 'pythonw.exe'), 'listen')
    return X

def test_the_new_version_takes_the_folder_of_the_old_and_says_so_once(exchange):
    x = exchange; assert gu.swap(str(x.root)) == 0 and x.started == ['9.0.0'] and x.version() == '9.0.0' and x.version('.previous') == '1.0.0' and x.linked()
    assert gu.news() == 'Bambu Filament Guard was updated to 9.0.0' and gu.news() == ''

def test_a_version_that_does_not_come_up_is_taken_back(exchange):
    x = exchange; x.fails.add('9.0.0')
    assert gu.swap(str(x.root)) == 1 and x.started == ['9.0.0', '1.0.0'] and x.version() == '1.0.0' and x.linked() and x.runs[0]
    assert gu.kept()['failed'] == ['9.0.0'] and not os.path.exists(str(x.root) + '.failed') and gu.news() == ''

@pytest.mark.parametrize('nth', [1, 2])
def test_a_folder_that_cannot_be_renamed_leaves_the_old_version_running(exchange, monkeypatch, nth):
    """The first rename refused (a terminal open in the folder), or the second."""
    x, real, calls = exchange, gu.renamed, []
    def renamed(old, new):
        calls.append(1)
        if len(calls) == nth: raise PermissionError('held')
        real(old, new)
    monkeypatch.setattr(gu, 'renamed', renamed)
    assert gu.swap(str(x.root)) == 1 and x.started == ['1.0.0'] and x.version() == '1.0.0' and x.linked() and 'failed' not in gu.kept() and not os.path.exists(str(x.root) + '.new')

def test_when_the_new_versions_folder_cannot_be_moved_the_old_one_runs_from_where_it_is(exchange, monkeypatch):
    x, real = exchange, gu.renamed; x.fails.add('9.0.0')
    def renamed(old, new):
        if new.endswith('.failed'): raise PermissionError('held')
        real(old, new)
    monkeypatch.setattr(gu, 'renamed', renamed); assert gu.swap(str(x.root)) == 1
    assert x.started == ['9.0.0', '1.0.0'] and x.runs[0] and x.link[0][2] == os.path.join(str(x.root) + '.previous', 'app')

@pytest.mark.parametrize('what', ['guard', 'studio', 'disk', 'note'])
def test_whatever_keeps_the_update_from_happening_a_listener_runs_at_the_end(exchange, monkeypatch, what):
    """A guard that does not end, Bambu Studio opened meanwhile, no room on the disk, and nothing that can be noted."""
    x = exchange
    def no(*a, **k): raise OSError(28, 'No space left on device')
    if what == 'guard': monkeypatch.setattr(fg, 'stop', lambda wait=10, update=True: (x.runs.__setitem__(0, False), 'still running')[1])
    if what == 'studio': monkeypatch.setattr(fg, 'studio_open', lambda: True)
    if what in ('disk', 'note'): monkeypatch.setattr(fg, 'write_json', no)
    if what == 'disk': monkeypatch.setattr(gu.shutil, 'copytree', no)
    if what == 'note': x.fails.add('9.0.0')
    assert gu.swap(str(x.root)) == 1 and x.runs[0] and x.version() == '1.0.0' and x.linked()

@pytest.mark.parametrize('at', ['between the renames', 'between them, the copy lost', 'after them', 'after them, files of zeros'])
def test_after_a_power_cut_the_next_logon_takes_the_exchange_up_again(exchange, monkeypatch, at):
    """The shortcut then points at the exchange, not at a folder that is not there or was never seen to run."""
    x, real, up = exchange, gu.renamed, gu.comes_up
    def renamed(old, new):
        if at.startswith('between') and old.endswith('.new'): raise Off
        real(old, new)
    monkeypatch.setattr(gu, 'renamed', renamed)
    def off(root): raise Off
    if at.startswith('after'): monkeypatch.setattr(gu, 'comes_up', off)
    with pytest.raises(Off): gu.exchange(str(x.root), gu.root_of())                              # not swap: a computer that is off tidies nothing up
    assert x.link[0][1].split()[0:1] != ['listen'] and 'swap' in x.link[0][1] and x.link[0][2] == fg.HERE
    monkeypatch.setattr(gu, 'renamed', real); monkeypatch.setattr(gu, 'comes_up', up); monkeypatch.setattr(fg, 'listening', lambda: x.runs[0]); x.runs[0] = False
    if at.endswith('lost'): gu.shutil.rmtree(str(x.root) + '.new')
    if at.endswith('zeros'): (x.root / 'python.exe').write_bytes(bytes(20))
    kept = at in ('between the renames', 'after them')
    assert gu.swap(str(x.root)) == (0 if kept else 1) and x.version() == ('9.0.0' if kept else '1.0.0') and x.runs[0] and x.linked() and 'failed' not in gu.kept()

def test_a_listener_that_hangs_is_ended_and_its_folder_let_go(state, tmp_path, monkeypatch):
    """A real process that stands in the folder and never takes the mutex: the old version could not be put back over it."""
    import subprocess, sys
    root = tmp_path / 'Guard'; (root / 'app').mkdir(parents=True); runs = []
    monkeypatch.setattr(fg, 'spawn', lambda cmd, folder: (runs.append(subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'], cwd=folder)), runs[-1])[1])
    monkeypatch.setattr(fg, 'listening', lambda: False); monkeypatch.setattr(gu, 'COMES_UP', 1)
    assert gu.comes_up(str(root)) is False and runs[0].poll() is not None; gu.renamed(str(root), str(root) + '.failed')

def test_an_install_under_way_is_not_disturbed(exchange, monkeypatch):
    monkeypatch.setattr(fg, 'sole_guard', lambda name=fg.MUTEX: None); assert gu.swap(str(exchange.root)) == 1 and exchange.started == [] and exchange.version() == '1.0.0'

def test_an_exchange_taken_up_again_and_not_finished_leaves_no_shortcut_to_what_is_deleted(exchange, monkeypatch):
    """The computer went off before the first rename; at the next logon Bambu Studio is open. The shortcut went on starting the
    unpacked copy, which the listener then deletes: no guard from the next logon on."""
    x = exchange; x.link[0] = (str(x.root), 'swap', fg.HERE); monkeypatch.setattr(fg, 'studio_open', lambda: True)
    assert gu.swap(str(x.root)) == 1 and x.runs[0] and x.linked()

def test_the_unpacked_copy_stays_while_the_shortcut_starts_it(state, github, monkeypatch):
    kept = os.path.join(gu.staging(), 'BambuFilamentGuard', 'app'); os.makedirs(kept); (state / 'config.json').write_text('{"auto_update": false}')
    monkeypatch.setattr(fg, 'shortcut_folder', lambda: kept); u = gu.Updater(); u.look(False); assert os.path.isdir(kept)
    monkeypatch.setattr(fg, 'shortcut_folder', lambda: github.root); u.look(False); assert not os.path.exists(kept)

def test_a_version_windows_does_not_start_is_taken_back(state, monkeypatch):
    def refused(cmd, folder): raise PermissionError('blocked')
    monkeypatch.setattr(fg, 'spawn', refused); assert gu.comes_up('C:/Guard') is False

def test_with_no_way_back_to_its_name_the_old_version_runs_from_where_it_is(exchange, monkeypatch):
    x, real = exchange, gu.renamed
    def renamed(old, new):
        if new == str(x.root): raise PermissionError('held')
        real(old, new)
    monkeypatch.setattr(gu, 'renamed', renamed); assert gu.swap(str(x.root)) == 1
    assert x.started == ['1.0.0'] and x.runs[0] and x.link[0][2] == os.path.join(str(x.root) + '.previous', 'app') and x.link[0][1].split()[-1] == 'listen'

def test_updates_unticked_while_the_settings_cannot_be_written_are_off(state, github, monkeypatch):
    guard = fg.Guard(dict(fg.DEFAULTS), type('Root', (), {'quit': None})(), standing=False); said = []; monkeypatch.setattr(guard, 'say', lambda head, lines, *a, **k: said.append(lines))
    def full(*a, **k): raise PermissionError('held')
    with monkeypatch.context() as m: m.setattr(fg, 'save_config', full); guard.set_option('auto_update', False)
    assert gu.wanted() is False and said and looked().ready is None and github.asked == []
    guard.set_option('auto_update', True); assert gu.wanted() is True
    with monkeypatch.context() as m: m.setattr(fg, 'save_config', full); m.setattr(gu, 'keep', full); guard.set_option('auto_update', False)
    assert 'Updates stay on' in said[-1][0][1]

def test_a_note_that_cannot_be_written_does_not_make_it_ask_every_two_seconds(state, github, monkeypatch):
    def full(*a, **k): raise OSError(28, 'No space left on device')
    monkeypatch.setattr(fg, 'write_json', full); monkeypatch.setattr(gu, 'SAID', set()); u = looked(); u.ready = None
    for _ in range(20):
        u.look(False)
        if u.work: u.work.join(10)
    assert github.asked.count(gu.LATEST) == 1 and (state / 'guard.log').read_text().count('No space') <= 2

def test_a_settings_file_with_a_byte_order_mark_is_read(state):
    (state / 'config.json').write_text('\ufeff{"auto_update": true}', encoding='utf-8'); assert gu.wanted() is True

@pytest.mark.windows
def test_one_that_finds_a_mutex_held_does_not_hold_it_too():
    """setup waits for an update by trying again: its own first try then stood in its way."""
    name = f'Local\\BambuFilamentGuard-test-{os.getpid()}'; first = fg.sole_guard(name)
    assert first and fg.sole_guard(name) is None
    fg.let_go(first); again = fg.sole_guard(name); assert again; fg.let_go(again)

def hourly(updater, looks=3):
    """The listener's looks, each more than an hour after the one before."""
    for _ in range(looks):
        updater.asked = None if updater.asked is None else updater.asked - gu.HOUR - 1
        updater.look(False)
        if updater.work: updater.work.join(10)

@pytest.mark.parametrize('why', ['checksum', 'unpack', 'start'])
def test_a_version_this_listener_could_not_install_is_not_fetched_again_where_nothing_can_be_noted(state, github, monkeypatch, why):
    """update.json cannot be written: the note of the day's look is lost, and the zip came down again every hour."""
    def full(*a, **k): raise OSError(28, 'No space left on device')
    monkeypatch.setattr(fg, 'write_json', full); monkeypatch.setattr(gu, 'SAID', set())
    if why == 'checksum': github.release = release(github.zip, digest='sha256:' + '0' * 64)
    if why == 'unpack': monkeypatch.setattr(gu, 'unpack', full)
    if why == 'start': monkeypatch.setattr(gu, 'try_start', full)
    u = gu.Updater(); hourly(u)
    assert github.asked.count(gu.LATEST) == 3 and len(github.asked) == 4 and u.ready is None
    assert set(u.refused) == {'9.0.0'}

def test_a_download_cut_short_is_tried_again(state, github, monkeypatch):
    real = github.fetch
    def cut(url, most):
        if url != gu.LATEST: github.asked.append(url); raise OSError('the connection was reset')
        return real(url, most)
    monkeypatch.setattr(gu, 'fetch', cut); monkeypatch.setattr(fg, 'write_json', lambda *a, **k: (_ for _ in ()).throw(OSError(28, 'full'))); monkeypatch.setattr(gu, 'SAID', set())
    u = gu.Updater(); hourly(u); assert len(github.asked) == 6 and u.refused == {}

@pytest.mark.parametrize('broken', ['settings', 'disk'])
def test_the_card_does_not_say_both_that_updates_stay_on_and_that_the_setting_is_in_force(state, github, monkeypatch, broken):
    guard = fg.Guard(dict(fg.DEFAULTS), type('Root', (), {'quit': None})(), standing=False); said = []; monkeypatch.setattr(guard, 'say', lambda head, lines, *a, **k: said.append(' '.join(t for _, t in lines)))
    def full(*a, **k): raise PermissionError('held')
    if broken == 'disk': monkeypatch.setattr(fg, 'save_config', full)
    else: (state / 'config.json').write_text('{"auto_update": true}'); monkeypatch.setattr(fg, 'save_config', lambda *a: (_ for _ in ()).throw(fg.SettingsUnreadable('not JSON')))
    with monkeypatch.context() as m: m.setattr(gu, 'keep', full); guard.set_option('auto_update', False)
    assert 'Updates stay on' in said[-1] and 'in force' not in said[-1] and guard.cfg['auto_update'] is True
    assert 'in force until' not in (state / 'guard.log').read_text()
    guard.set_option('auto_update', False)                                  # the note can be written: off, and not only until the guard stops
    assert 'stay off until you turn them on' in said[-1] and 'in force' not in said[-1] and guard.cfg['auto_update'] is False and gu.wanted() is False
    guard.set_option('margin_pct', 5); assert 'in force until the guard stops' in said[-1]

def test_updates_that_cannot_be_turned_on_again_are_said_to_stay_off(state, github, monkeypatch):
    guard = fg.Guard(dict(fg.DEFAULTS), type('Root', (), {'quit': None})(), standing=False); said = []; monkeypatch.setattr(guard, 'say', lambda head, lines, *a, **k: said.append(' '.join(t for _, t in lines)))
    (state / 'config.json').write_text('{"auto_update": false}')
    def full(*a, **k): raise PermissionError('held')
    monkeypatch.setattr(fg, 'save_config', full); guard.set_option('auto_update', True)
    assert 'Updates stay off' in said[-1] and 'in force' not in said[-1] and guard.cfg['auto_update'] is False

def carded(monkeypatch):
    """A guard whose cards are kept: (guard, said)."""
    guard = fg.Guard(dict(fg.DEFAULTS), type('Root', (), {'quit': None})(), standing=False); said = []
    monkeypatch.setattr(guard, 'say', lambda head, lines, *a, **k: said.append(' '.join([head, *(t for _, t in lines)])))
    return guard, said

def full(*a, **k): raise PermissionError('held')

def test_updates_are_not_said_to_stay_off_where_only_the_unreadable_settings_turn_them_off(state, github, monkeypatch):
    (state / 'config.json').write_text('{"margin_pct": 25,}'); guard, said = carded(monkeypatch)
    with monkeypatch.context() as m: m.setattr(gu, 'keep', full); guard.set_option('auto_update', False)
    assert 'off only while config.json cannot be read' in said[-1] and 'stay off until' not in said[-1]
    (state / 'config.json').write_text('{"margin_pct": 25}'); assert gu.wanted()          # which is what the card said

def test_updates_the_settings_already_have_off_are_said_to_stay_off(state, github, monkeypatch):
    (state / 'config.json').write_text('{"auto_update": false}'); guard, said = carded(monkeypatch)
    monkeypatch.setattr(fg, 'save_config', full)
    with monkeypatch.context() as m: m.setattr(gu, 'keep', full); guard.set_option('auto_update', False)
    assert 'stay off until you turn them on here' in said[-1]

def test_updates_turned_on_whose_note_stays_are_shown_as_off(state, github, monkeypatch):
    gu.keep(off=True); guard, said = carded(monkeypatch); guard.cfg['auto_update'] = False
    with monkeypatch.context() as m: m.setattr(gu, 'keep', full); guard.set_option('auto_update', True)
    assert guard.cfg['auto_update'] is False and gu.wanted() is False and said[-1].startswith('Updates stay off')
    said.clear(); guard.set_option('auto_update', True)                     # the note can be removed now
    assert guard.cfg['auto_update'] is True and gu.wanted() and said == []

@contextlib.contextmanager
def held(path):
    """Another program has the file open and shares it with nobody, as a backup or a virus scanner may."""
    k32 = ctypes.WinDLL('kernel32', use_last_error=True); k32.CreateFileW.restype = ctypes.c_void_p
    k32.CreateFileW.argtypes = (ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p)
    handle = k32.CreateFileW(str(path), 0x80000000, 0, None, 3, 0, None)                  # to read, shared with nobody, an existing file
    assert handle != ctypes.c_void_p(-1).value, ctypes.get_last_error()
    try: yield
    finally: k32.CloseHandle(ctypes.c_void_p(handle))

@pytest.mark.windows
def test_updates_turned_on_while_update_json_is_held_are_shown_as_off(state, github, monkeypatch):
    """The held file read as one without the note: the tick went on, updates stayed off and no card said so."""
    (state / 'config.json').write_text('{"auto_update": false}'); gu.keep(off=True); guard, said = carded(monkeypatch); guard.cfg['auto_update'] = False
    with held(state / 'update.json'): guard.set_option('auto_update', True)
    assert guard.cfg['auto_update'] is False and said[-1].startswith('Updates stay off') and gu.wanted() is False
    said.clear(); guard.set_option('auto_update', True)                     # let go
    assert guard.cfg['auto_update'] is True and gu.wanted() and said == []

@pytest.mark.windows
def test_nothing_is_asked_while_the_note_that_updates_are_off_cannot_be_read(state, github):
    """config.json could not take the choice and still has updates on: the listener went online while update.json was held."""
    (state / 'config.json').write_text('{"auto_update": true}'); gu.keep(off=True)
    with held(state / 'update.json'):
        assert gu.wanted() is False and looked().ready is None
    assert github.asked == []

@pytest.mark.windows
def test_updates_not_noted_as_off_because_update_json_is_held_are_said_to_stay_on(state, github, monkeypatch):
    (state / 'config.json').write_text('{"auto_update": true}'); gu.keep(looked=1.0); guard, said = carded(monkeypatch)
    monkeypatch.setattr(fg, 'save_config', full)
    with held(state / 'update.json'): guard.set_option('auto_update', False)
    assert 'Updates stay on' in said[-1] and guard.cfg['auto_update'] is True and gu.wanted()

def test_the_self_test_goes_on_saying_why_a_refused_version_is_not_installed(state, github):
    github.release = release(github.zip, digest='sha256:' + '0' * 64); u = looked()
    gu.keep(looked=0); u.asked = None; u.look(False); u.work.join(10)        # the next day
    assert github.asked.count(gu.LATEST) == 2 and len(github.asked) == 3     # not fetched again
    mark, text = gu.words(); assert mark is None and 'does not match' in text

# ---- the stand-in of the release build (.github/scripts/packaged_run.py, which only CI runs)

def build_scripts(monkeypatch):
    monkeypatch.syspath_prepend(os.path.join(os.path.dirname(gu.__file__), '.github', 'scripts'))
    monkeypatch.delitem(sys.modules, 'stand_in_github', raising=False)

def pointed_update(path, base):
    """The real guard_update.py, changed as the build changes the copy under test, and loaded from `path`: (module, code)."""
    import stand_in_github
    with open(gu.__file__, encoding='utf-8') as f: code = stand_in_github.pointed_at(f.read(), base)
    path.write_text(code, encoding='utf-8')
    spec = importlib.util.spec_from_file_location('pointed_update', path); pointed = importlib.util.module_from_spec(spec); spec.loader.exec_module(pointed)
    return pointed, code

def test_a_download_a_closed_connection_cut_short_is_tried_again(state, tmp_path, monkeypatch):
    """A read of a given size hands back half a file without an error: it failed the checksum, and the version was refused."""
    build_scripts(monkeypatch)
    import stand_in_github
    release_ = stand_in_github.Release(); cut = [True]
    class Closes(release_.server.RequestHandlerClass):
        def do_GET(self):
            answer = release_.answers[self.path]; self.send_response(200); self.send_header('Content-Length', str(len(answer))); self.end_headers()
            self.wfile.write(answer[:len(answer) // 2] if cut[0] and self.path.endswith('.zip') else answer); self.close_connection = True
    release_.server.RequestHandlerClass = Closes
    try:
        pointed, code = pointed_update(tmp_path / 'pointed_update.py', release_.base)
        monkeypatch.setattr(pointed, 'root_of', lambda: str(tmp_path / 'installed')); monkeypatch.setattr(pointed, 'try_start', lambda root, version: None)
        monkeypatch.setattr(fg, 'held_by_one', lambda name: False)
        release_.publish(code, '100.0.0', packed('100.0.0')); u = pointed.Updater(); u.look(False); u.work.join(10)
        assert 'cut short' in pointed.kept()['error'] and u.refused == {} and u.ready is None
        cut[0] = False; pointed.keep(looked=0); u.asked = None; u.look(False); u.work.join(10)       # the next day
        assert u.ready and u.ready[1] == '100.0.0'
    finally: release_.close()

def test_the_release_builds_update_step_runs_after_listeners_have_noted_their_looks(state, tmp_path, monkeypatch):
    """packaged_run.py's own updates_itself, on a state folder with an update.json and its kept copy, as the steps before it
    leave them: the file failed the updates-off check, and the copy held the listener back from asking. The programs it
    starts are stood in for: the listener by the pointed Updater, the exchange by writing the new version."""
    build_scripts(monkeypatch)
    import stand_in_github
    with open(os.path.join(os.path.dirname(gu.__file__), '.github', 'scripts', 'packaged_run.py'), encoding='utf-8') as f: tree = ast.parse(f.read())
    tree.body = [node for node in tree.body if isinstance(node, ast.FunctionDef)]        # the functions alone: the rest installs a guard
    folder = tmp_path / 'box' / 'BambuFilamentGuard'; (folder / 'app').mkdir(parents=True)
    for name in ('python.exe', 'pythonw.exe'): (folder / name).write_text('x')
    (folder / 'app' / 'filament_guard.py').write_text("VERSION = '98.0.0'\n")
    with open(gu.__file__, encoding='utf-8') as f: (folder / 'app' / 'guard_update.py').write_text(f.read(), encoding='utf-8')
    (state / 'config.json').write_text('{"margin_pct": 7}')
    gu.keep(looked=time.time()); gu.keep(latest='1.4.0'); assert (state / 'update.json.bak').exists()
    monkeypatch.setattr(fg, 'VERSION', '98.0.0'); monkeypatch.setattr(fg, 'held_by_one', lambda name: False)
    def exchanged(cmd, where):
        (folder / 'app' / 'filament_guard.py').write_text("VERSION = '100.0.0'\n")
        fg.log('version 100.0.0 is installed, in the place of 98.0.0')
    monkeypatch.setattr(fg, 'spawn', exchanged)
    running = []
    def look(updater):
        updater.look(False)
        if updater.work: updater.work.join(20)
    def listener(path):
        spec = importlib.util.spec_from_file_location('installed_update', folder / 'app' / 'guard_update.py'); installed = importlib.util.module_from_spec(spec); spec.loader.exec_module(installed)
        installed.root_of, installed.try_start = lambda: str(folder), lambda root, version: None
        updater = installed.Updater(); look(updater); running.append(updater)
        if updater.ready: updater.look(True)
    def said(*args, **kwargs):
        while args == ('stop',) and running: look(running.pop())     # it looks every two seconds, and "stop" takes a while to reach it
        return 0, 'stopped waiting for Bambu Studio starts automatically: yes'
    def stop_at(why): pytest.fail(why)
    def wait(what, test, seconds): assert test(), what
    script = {'os': types.SimpleNamespace(path=os.path, remove=os.remove, startfile=listener), 're': re, 'json': json, 'shutil': shutil,
              'time': types.SimpleNamespace(sleep=lambda seconds: None), 'stand_in_github': stand_in_github}
    exec(compile(tree, 'packaged_run.py', 'exec'), script)
    script.update(folder=str(folder), state=str(state), lnk='', stop_at=stop_at, wait=wait, log=lambda: (state / 'guard.log').read_text(),
                  said=said)
    script['updates_itself']('100.0.0')
    assert (folder / 'app' / 'filament_guard.py').read_text() == "VERSION = '100.0.0'\n"

def test_a_copy_pointed_at_the_release_builds_stand_in_downloads_and_unpacks_from_it(state, tmp_path, monkeypatch):
    """The real guard_update.py, changed as the build changes the copy under test, against its server on this computer: no
    address of the product can be set, so a line the change no longer finds has to fail here."""
    build_scripts(monkeypatch)
    import stand_in_github
    release_ = stand_in_github.Release()
    try:
        pointed, code = pointed_update(tmp_path / 'pointed_update.py', release_.base)
        paths = release_.publish(code, '100.0.0', packed('100.0.0'))
        found = pointed.newest(); data = pointed.fetch(found['url'], pointed.ZIP_MOST)
        assert found['version'] == '100.0.0' and release_.asked == paths and hashlib.sha256(data).hexdigest() == found['sha256']
        assert gu.version_in(pointed.unpack(data, str(tmp_path / 'u'))) == '100.0.0'
        with pytest.raises(pointed.UpdateError): pointed.fetch('http://example.com/x', 10)       # nothing else that is not HTTPS
    finally: release_.close()
    with pytest.raises(ValueError): stand_in_github.pointed_at('nothing of it', 'http://127.0.0.1:1')
