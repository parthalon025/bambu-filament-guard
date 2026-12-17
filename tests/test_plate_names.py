"""A plate is named to the owner by its place in its project, not by Bambu Studio's temporary file counter (issue 27)."""
import pytest

import filament_guard as fg
import guard_ledger as gl
import guard_nozzle as gn
from helpers import CFG, gcode, sliced, kept, running, project_3mf
from test_guard import guard_with, run_queued, card_widgets, ENOUGH

pytestmark = pytest.mark.windows


def session(tmp_path, n=2, saved=None, saved_plates=None, three=None, title='Modu_Pot'):
    """The slice of plate counter n+1 (.1.<n>.gcode) in a session folder of `title`, with the project's own file
    beside it when `three` is (index, name); a project saved at `saved` with `saved_plates` plates when given."""
    meta = tmp_path / 'bamboo_model' / 'Wed_Dec_16' / '01_02_03#1#9' / 'Metadata'; meta.mkdir(parents=True, exist_ok=True)
    origin = tmp_path / f'{title}.3mf'
    if saved_plates: project_3mf(origin, saved_plates[0][0], listed=saved_plates, sliced=[])
    (meta.parent / 'origin.txt').write_text(str(origin))
    path = meta / f'.1.{n}.gcode'; path.write_text(gcode())
    if three: project_3mf(meta / f'.1.{n}.3mf', three[0], three[1])
    return path


# ---------------------------------------------------------------- where the plate's number comes from

def test_the_project_file_beside_the_gcode_gives_the_plates_index_and_name(tmp_path):
    g = session(tmp_path, n=2, three=(5, '140mm'))
    assert fg.plate_number(str(g)) == 3 and fg.plate_project(str(g)) == {'plate_index': 5, 'plate_name': '140mm'}


def test_a_plate_without_a_name_has_its_index_only(tmp_path):
    assert fg.plate_project(str(session(tmp_path, three=(2, '')))) == {'plate_index': 2}


def test_a_project_file_that_lists_several_sliced_plates_does_not_say_which(tmp_path):
    g = session(tmp_path, three=(1, ''))
    project_3mf(g.with_suffix('.3mf'), 1, sliced=[1, 2], listed=[(1, 'a'), (2, 'b')])
    assert fg.plate_project(str(g)) == {}


def test_a_project_file_is_read_by_its_gcode_when_slice_info_names_no_plate(tmp_path):
    import zipfile
    g = session(tmp_path)
    with zipfile.ZipFile(g.with_suffix('.3mf'), 'w') as z:
        z.writestr('Metadata/plate_4.gcode', ';'); z.writestr('Metadata/model_settings.config', '<config><plate><metadata key="plater_id" value="4"/><metadata key="plater_name" value="Lid"/></plate></config>')
    assert fg.plate_project(str(g)) == {'plate_index': 4, 'plate_name': 'Lid'}


@pytest.mark.parametrize('body', [b'', b'PK\x03\x04 cut short', b'not a zip at all'])
def test_a_project_file_that_cannot_be_read_gives_nothing_and_does_not_raise(tmp_path, body):
    g = session(tmp_path); g.with_suffix('.3mf').write_bytes(body)
    assert fg.plate_project(str(g)) == {}


def test_a_project_saved_with_one_plate_is_that_plate_when_no_file_sits_beside_the_gcode(tmp_path):
    assert fg.plate_project(str(session(tmp_path, saved_plates=[(1, 'Pot')]))) == {'plate_index': 1, 'plate_name': 'Pot'}
    assert fg.plate_project(str(session(tmp_path, saved_plates=[(1, 'Pot'), (2, 'Lid')]))) == {}      # of five plates, which of them is not told


def test_nothing_is_read_of_a_name_that_is_not_a_temporary_gcode(tmp_path):
    assert fg.plate_project(str(tmp_path / 'x.gcode')) == {}


def test_reading_writes_nothing_of_bambu_studios(tmp_path):
    g = session(tmp_path, three=(5, 'x')); before = sorted((p.name, p.stat().st_mtime_ns, p.stat().st_size) for p in g.parent.parent.rglob('*'))
    fg.plate_project(str(g)); assert before == sorted((p.name, p.stat().st_mtime_ns, p.stat().st_size) for p in g.parent.parent.rglob('*'))


# ---------------------------------------------------------------- what the owner is told

def test_how_a_plate_is_named():
    held = {'filaments': [{'type': 'PLA'}, {'type': 'PETG'}, {'type': 'PLA'}]}
    assert fg.plate_words({'plate_index': 5, 'plate_name': '140mm', 'plate_no': 3}) == 'plate 5 (140mm)'
    assert fg.plate_words({'plate_index': 5, 'plate_no': 3}) == 'plate 5'
    assert fg.plate_words({'plate_name': '140mm', 'plate_no': 3, 'plate': held}) == 'plate "140mm"'     # no index: its name
    assert fg.plate_words({'plate_no': 3, 'plate': held}) == 'PLA + PETG plate'                          # no name: what it holds
    assert fg.plate_words({'plate_no': 3}) == '' and '3' not in fg.plate_words({'plate_no': 3, 'plate': held})


def test_the_icon_text_card_and_log_name_the_projects_plate_not_the_files_count(state, tmp_path, monkeypatch):
    """2026-12-14: the fifth plate of Modu_Pot, sliced after Terra_Pot's two, was told as plate 3."""
    g = session(tmp_path, n=2, three=(5, '140mm'))
    running(monkeypatch, ENOUGH); guard = guard_with(); guard.take_slice(str(g), fg.parse_plate(g.read_text())); run_queued(guard)
    res = guard.last
    assert (res['plate_no'], res['plate_index'], res['plate_name']) == (3, 5, '140mm')          # the count stays what the state is keyed by
    assert guard.last_text().endswith('Modu_Pot, plate 5 (140mm)') and 'plate 3' not in guard.last_text()
    log = (state / 'guard.log').read_text()
    assert 'Modu_Pot, plate 5 (140mm): no per-layer profile' in log and 'plate 3' not in log
    kept_slice = fg.load_state()['slices'][0]
    assert (kept_slice['title'], kept_slice['plate'], kept_slice['plate_index'], kept_slice['plate_name']) == ('Modu_Pot', 3, 5, '140mm')   # key unchanged, the index beside it


def test_with_no_project_file_the_plate_is_named_by_what_it_holds_never_by_the_count(state, tmp_path, monkeypatch):
    g = session(tmp_path, n=2)
    running(monkeypatch, ENOUGH); guard = guard_with(); guard.take_slice(str(g), fg.parse_plate(g.read_text())); run_queued(guard)
    assert guard.last['plate_no'] == 3 and 'plate 3' not in guard.last_text() and guard.last_text().endswith('Modu_Pot, PLA plate')
    assert 'plate 3' not in (state / 'guard.log').read_text()


def test_the_cards_line_under_the_headline_says_the_plate_by_its_index(monkeypatch):
    running(monkeypatch, ENOUGH)
    res = dict(fg.evaluate(fg.parse_plate(gcode()), CFG, 'Modu_Pot'), plate_no=3, plate_index=5, plate_name='140mm')
    under = next(w.k['text'] for w in card_widgets(monkeypatch, res) if type(w).__name__ == 'Label' and w.k['text'].startswith('Modu_Pot'))
    assert under.startswith('Modu_Pot · plate 5 (140mm) · ') and 'plate 3' not in under


def test_at_send_print_job_an_unread_plate_is_not_named_by_the_count(state, tmp_path, monkeypatch):
    g = session(tmp_path, n=4, three=(2, 'Lid')); g.write_text(gcode(complete=False))
    res = fg.Guard.not_read(str(g), f"Bambu Studio is still writing the G-code of {fg.plate_words(fg.plate_project(str(g)))}")
    assert res['error'].endswith('of plate 2 (Lid)') and res['plate_no'] == 5 and res['plate_index'] == 2


def test_the_ledgers_log_names_slices_by_index_when_it_has_one(state):
    s = {'title': 'Pot', 'plate': 3, 'plate_index': 5, 'plate_name': '140mm', 'layers': 10, 'filaments': [{'slot': 1, 'grams': 41.0, 'type': 'PLA'}]}
    line = gl.unmatched({'subtask_name': 'Pot_140mm', 'total_layer_num': 12}, [s])
    assert 'plate 5 (140mm), 10 layers, 41 g' in line and 'plate 3' not in line


# ---------------------------------------------------------------- the nozzle comparison slices the project's plate

def test_the_nozzle_comparison_slices_the_plate_of_the_project_not_the_counted_one(tmp_path, monkeypatch):
    saved = project_3mf(tmp_path / 'Pot.3mf', 5)
    g = session(tmp_path, n=2, three=(5, '140mm')); (g.parent.parent / 'origin.txt').write_text(saved)
    res = {'gcode': str(g), 'plate_no': 3, 'plate_index': 5, 'error': None}
    assert gn.project_of(res) == (saved, 5, None)
    assert gn.project_of(dict(res, plate_index=None))[0] is None and gn.project_of(dict(res, plate_index=None))[2] == gn.NO_PLATE
