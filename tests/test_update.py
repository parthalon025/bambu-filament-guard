"""The guard installs new releases of itself (guard_update, issue 46). GitHub is stood in for by `fetch`."""
import hashlib
import io
import json
import os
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
    monkeypatch.setattr(fg, 'held_by_one', lambda name: False); hub.root = str(root)
    return hub

def looked(idle=False):
    """An Updater after its first look has ended."""
    u = gu.Updater(); assert u.look(idle) is False
    if u.work: u.work.join(10)
    return u

def test_a_new_release_is_put_in_place_once_bambu_studio_is_closed_and_no_guard_runs(state, github, monkeypatch):
    started = []; monkeypatch.setattr(fg, 'spawn', lambda cmd, folder: started.append(cmd))
    u = looked(); assert u.ready and u.look(idle=False) is False and started == []
    assert u.look(idle=True) is True
    assert started == [[os.path.join(gu.staging(), 'BambuFilamentGuard', 'pythonw.exe'), os.path.join(gu.staging(), 'BambuFilamentGuard', 'app', 'filament_guard.py'), 'swap', github.root]]

def test_it_waits_while_setup_installs(state, github, monkeypatch):
    u = looked(); monkeypatch.setattr(fg, 'held_by_one', lambda name: name.endswith('-setup')); assert u.look(idle=True) is False and u.ready

def test_github_is_asked_once_a_day_and_after_an_hour_when_that_failed(state, github):
    looked(); assert github.asked == [gu.LATEST, github.release['assets'][0]['browser_download_url']]
    u = gu.Updater(); at = gu.kept()['looked']
    assert not u.due(at + gu.DAY - 1) and u.due(at + gu.DAY) and u.due(at - 5)
    gu.keep(error='no internet'); assert not u.due(at + gu.HOUR - 1) and u.due(at + gu.HOUR)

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
    monkeypatch.setattr(gu, 'fetch', gone); looked(); gu.keep(looked=0); looked()
    assert (state / 'guard.log').read_text().count('no route') == 1

def test_turned_off_it_asks_nothing(state, github):
    (state / 'config.json').write_text('{"auto_update": false}')
    assert looked().ready is None and github.asked == [] and gu.words() == (None, 'It does not update itself: turned off in the settings')

def test_turned_off_after_the_download_nothing_is_installed(state, github):
    u = looked(); (state / 'config.json').write_text('{"auto_update": false}'); assert u.look(idle=True) is False and u.ready is None

def test_a_version_that_did_not_start_here_is_not_tried_again(state, github, monkeypatch):
    gu.keep(failed=['9.0.0']); assert looked().ready is None and github.asked == [gu.LATEST]

def test_a_new_version_that_does_not_load_is_not_installed(state, github, monkeypatch):
    def broken(root, version): raise gu.UpdateError('it does not start here: no Tk')
    monkeypatch.setattr(gu, 'try_start', broken); assert looked().ready is None and gu.kept()['error'] == 'it does not start here: no Tk'

def test_a_guard_from_source_is_told_once_and_left_alone(state, github, monkeypatch):
    monkeypatch.setattr(gu, 'root_of', lambda: None)
    assert looked().ready is None and github.asked == [gu.LATEST]
    assert gu.news() == 'Bambu Filament Guard 9.0.0 is out: this copy runs from source, update it with git' and gu.news() == ''

@pytest.mark.parametrize('url', ['http://github.com/x', 'file:///C:/x', 'ftp://x'])
def test_only_https_is_fetched(url, monkeypatch):
    import importlib.util
    spec = importlib.util.spec_from_file_location('fresh_update', gu.__file__); fresh = importlib.util.module_from_spec(spec); spec.loader.exec_module(fresh)   # `fetch` itself: conftest stands in for the module's
    with pytest.raises(fresh.UpdateError): fresh.fetch(url, 10)
    with pytest.raises(fresh.UpdateError): fresh.HttpsOnly().redirect_request(None, None, 302, '', {}, url)

# ---- the exchange

@pytest.fixture
def exchange(state, tmp_path, monkeypatch):
    """swap() of an unpacked 9.0.0 (this process, it is taken for) for an installed 1.0.0; comes(root) says whether the listener of the copy in root comes up."""
    root = tmp_path / 'Guard'
    for version, to in (('1.0.0', root), ('9.0.0', tmp_path / 'fresh')):
        gu.unpack(packed(version), str(tmp_path / 'u')); os.rename(tmp_path / 'u' / 'BambuFilamentGuard', to)
    monkeypatch.setattr(gu, 'root_of', lambda: str(tmp_path / 'fresh')); monkeypatch.setattr(fg, 'VERSION', '9.0.0'); monkeypatch.setattr(fg, 'stop', lambda wait=10: 'stopped')
    monkeypatch.setattr(gu.time, 'sleep', lambda s: None)
    started = []; monkeypatch.setattr(gu, 'comes_up', lambda folder: (started.append(gu.version_in(folder)), started[-1] not in exchange_fails)[1]); exchange_fails = set()
    return root, started, exchange_fails

def test_the_new_version_takes_the_folder_of_the_old_and_says_so_once(exchange):
    root, started, _ = exchange
    assert gu.swap(str(root)) == 0 and started == ['9.0.0'] and gu.version_in(str(root)) == '9.0.0' and gu.version_in(str(root) + '.previous') == '1.0.0'
    assert gu.news() == 'Bambu Filament Guard was updated to 9.0.0' and gu.news() == ''

def test_a_version_that_does_not_come_up_is_taken_back(exchange):
    root, started, fails = exchange; fails.add('9.0.0')
    assert gu.swap(str(root)) == 1 and started == ['9.0.0', '1.0.0'] and gu.version_in(str(root)) == '1.0.0'
    assert gu.kept()['failed'] == ['9.0.0'] and not os.path.exists(str(root) + '.failed') and gu.news() == ''

@pytest.mark.parametrize('nth', [1, 2])
def test_a_folder_that_cannot_be_renamed_leaves_the_old_version_running(exchange, monkeypatch, nth):
    """The first rename refused (a terminal open in the folder), or the second."""
    root, started, _ = exchange; real, calls = gu.renamed, []
    def renamed(old, new):
        calls.append(1)
        if len(calls) == nth: raise PermissionError('held')
        real(old, new)
    monkeypatch.setattr(gu, 'renamed', renamed)
    assert gu.swap(str(root)) == 1 and started == ['1.0.0'] and gu.version_in(str(root)) == '1.0.0' and 'failed' not in gu.kept() and not os.path.exists(str(root) + '.new')

def test_a_guard_that_does_not_end_is_not_replaced(exchange, monkeypatch):
    root, started, _ = exchange; monkeypatch.setattr(fg, 'stop', lambda wait=10: 'still running')
    assert gu.swap(str(root)) == 1 and started == [] and gu.version_in(str(root)) == '1.0.0'
