"""The card's tabs and buttons (guard_ui), the way an extension adds its own, and what the buttons do (filament_guard.Guard.act).
The card is a real one, on a real Tk root; a machine without a screen skips these."""
import sys
import re
import types

import pytest

import filament_guard as fg
import guard_ui
from helpers import CFG, BLUE, running, blue_reads

pytestmark = pytest.mark.windows

TABS = ['Check', 'Before you print', 'Spools', 'Insights']


@pytest.fixture(scope='module')
def tk_root():
    import gc, tkinter as tk
    try: r = tk.Tk()
    except tk.TclError: pytest.skip('no screen for Tk')
    r.withdraw(); yield r
    gc.collect()   # the cards' pictures go here, on Tk's own thread: collected on another, each waits a second for a main loop that is not there
    r.destroy()                                             # one root for the module: a Tk made and destroyed again and again fails now and then


@pytest.fixture
def root(tk_root):
    yield tk_root
    for w in tk_root.winfo_children(): w.destroy()


OWN_TABS, OWN_BUTTONS = ('check', 'preflight', 'spools', 'insights'), ('apply', 'copy', 'all_plates')

@pytest.fixture(autouse=True)
def registries(monkeypatch):
    """The card's own registries, and a card with no Bambu Studio window around it; what a test adds goes with it. An
    extension imported elsewhere in the run (guard_nozzle, by its tests) has registered its tab and button by then: they
    are left out, as EXTENSIONS is emptied."""
    monkeypatch.setattr(guard_ui, 'TABS', {k: v for k, v in guard_ui.TABS.items() if k in OWN_TABS})
    monkeypatch.setattr(guard_ui, 'BUTTONS', {k: v for k, v in guard_ui.BUTTONS.items() if k in OWN_BUTTONS})
    monkeypatch.setattr(guard_ui, 'EXTENSIONS', []); monkeypatch.setattr(guard_ui, '_loaded', set())
    monkeypatch.setattr(guard_ui, 'studio_window', lambda pid=None: None); monkeypatch.setattr(guard_ui, 'theme', lambda: guard_ui.THEMES['dark'])


def full(monkeypatch):
    """An answer carrying every key of the contract (issue 15)."""
    running(monkeypatch, blue_reads(500))
    res = fg.evaluate(BLUE, CFG, 'Benchy'); res['pid'], res['plate_no'] = 1, 1
    res['printer'].update(refill=True, groups=[['C2', 'C3']])
    assert res['plan'] == [{'slot': 1, 'tray': res['rows'][0]['use']['trays'][0]}]            # as the guard builds them: the first tray of the row's 'use'
    res['preflight'] = [{'kind': 'humidity', 'level': 'info', 'title': 'C3 is damp', 'detail': 'Dry it first.', 'tray': 'C3', 'link': 'https://wiki.bambulab.com/x'},
                        {'kind': 'nozzle', 'level': 'danger', 'title': 'Wrong nozzle', 'detail': 'CF needs hardened steel.', 'tray': None, 'link': None}]
    res['spools'] = [{'label': 'C2', 'name': 'PLA Basic', 'type': 'PLA', 'colour': '#0A2989', 'grams': 420.0, 'humidity': 3, 'drying': {'temp': 55, 'hours': 8}, 'days_left': 21.0, 'nozzle': None, 'switch': True},
                     {'label': 'C3', 'name': 'PETG', 'type': 'PETG', 'colour': '#FFFFFF', 'grams': 90.0, 'humidity': None, 'nozzle': 'left'}]
    res['insights'] = {'purge': {'share': 0.25, 'grams': 12.0, 'by_slot': {1: 12.0}, 'pairs': [{'from': 1, 'to': 2, 'grams': 7.5}]},
                       'restock': [{'label': 'C3', 'name': 'PETG', 'type': 'PETG', 'colour': '#FFFFFF', 'grams': 90.0, 'per_week': 60.0, 'days_left': 5.0, 'note': 'order now'}],
                       'facts': [{'title': 'Nozzle wear', 'detail': '800 h on the left nozzle.', 'level': 'warn'}], 'swaps': {'count': 4, 'inlets': {'0': {'count': 3, 'trays': ['B1', 'B2']}, '1': {'count': 1, 'trays': ['C3']}}}}
    return res

def widgets(parent):
    yield parent
    for child in parent.winfo_children(): yield from widgets(child)

def texts(card, kind):
    return [w.cget('text') for w in widgets(card.win) if w.winfo_class() == kind]

def pressed(card, text):
    next(w for w in widgets(card.win) if w.winfo_class() == 'Button' and w.cget('text') == text).invoke()

def card_of(root, res, acts=None):
    card = guard_ui.Card(root, act=lambda name, res, arg=None: acts.append((name, arg)) if acts is not None else None)
    card.show(res); return card


def test_the_card_has_four_tabs_each_with_its_badge(root, monkeypatch):
    res = full(monkeypatch); card = card_of(root, res)
    buttons = texts(card, 'Button')
    assert [b for b in buttons if b in TABS] == TABS
    t = card.t
    shown = [(w.cget('text'), w.cget('bg')) for w in widgets(card.win) if w.winfo_class() == 'Label' and w.cget('fg') == t['badge_text']]
    assert shown == [('✓', t['ok']), ('2', t['danger']), ('2', t['muted']), ('2', t['warn'])]     # as drawn, tab by tab, each in its tone
    marks = {key: guard_ui.badge_of(tab, card.res) for key, tab in guard_ui.TABS.items()}
    assert marks == {'check': ('✓', 'ok'), 'preflight': ('2', 'danger'), 'spools': ('2', 'muted'), 'insights': ('2', 'warn')}   # the worst level, a count, and a restock due in a week
    assert card.tab == 'check' and 'Filament' in texts(card, 'Label') and 'Use' in texts(card, 'Label') and ' + '.join(res['rows'][0]['use']['trays']) in texts(card, 'Label') and res['rows'][0]['use']['why'] in texts(card, 'Label')   # today's table, with its Use column


def test_every_tab_says_nothing_to_report_without_its_data(root, monkeypatch):
    res = full(monkeypatch)
    for key in ('plan', 'preflight', 'spools', 'insights'): del res[key]
    del res['rows'][0]['use']
    card = card_of(root, res)
    assert [b for b in texts(card, 'Button') if b in TABS] == TABS and 'Use' not in texts(card, 'Label')
    for tab in ('preflight', 'spools', 'insights'):
        card.select(tab); assert 'Nothing to report.' in texts(card, 'Label'), tab
        assert guard_ui.badge_of(guard_ui.TABS[tab], res) is None
    assert 'Apply recommended' not in texts(card, 'Button')


def test_the_tabs_show_their_data(root, monkeypatch):
    card = card_of(root, full(monkeypatch))
    card.select('preflight'); labels = texts(card, 'Label')
    assert labels.index('Wrong nozzle') < labels.index('C3 is damp  (C3)') and 'https://wiki.bambulab.com/x' in labels       # the worst first, and the wiki link
    card.select('spools'); labels = texts(card, 'Label')
    assert 'either (track switch)' in labels and 'C3' in labels and '3 (dry 55 °C, 8 h)' in labels and '21 days' in labels and 'C2 + C3' in labels   # backup group
    card.select('insights'); labels = texts(card, 'Label')
    assert '25 % of this plate is purged (12 g)' in labels and any('5 days left' in x for x in labels) and 'Nozzle wear' in labels and '4 nozzle swaps through the switch: 3 through inlet 1 (B1, B2), 1 through inlet 2 (C3)' in labels and 'Filament 1 → 2: 7.5 g' in labels


def test_the_buttons_and_what_each_asks_the_guard_for(root, monkeypatch):
    acts = []; card = card_of(root, full(monkeypatch), acts)
    assert [b for b in texts(card, 'Button') if b not in TABS + ['✕']][:4] == ['Apply recommended', 'Copy', 'Check all plates', 'Check again']
    for text in ('Apply recommended', 'Copy', 'Check all plates', 'Check again'): pressed(card, text)
    assert acts == [('apply', 'check'), ('copy', 'check'), ('all_plates', 'check'), ('recheck', None)]
    del acts[:]; pressed(card, 'Insights')
    assert acts == [('tab', 'insights')] and card.tab == 'insights'
    pressed(card, 'Copy'); assert acts[-1] == ('copy', 'insights')                      # the restock list, on this tab


def test_the_last_tab_is_kept_for_the_session_and_the_card_keeps_its_place(root, monkeypatch):
    res = full(monkeypatch); card = card_of(root, res)
    card.select('spools'); card.show(res)
    assert card.tab == 'spools' and 'Humidity' in texts(card, 'Label')
    card.select('check'); card.win.update()
    assert int(card.win.geometry().split('+')[1]) >= 0                                  # no owner: placed as a window of its own, as before


@pytest.mark.desktop
def test_a_card_that_no_window_owns_is_shown_on_the_screen(root, monkeypatch):
    res = full(monkeypatch); card = card_of(root, res)
    card.select('spools'); card.show(res); card.select('check'); card.win.update()          # shown a second time, as by the next check
    assert card.win.winfo_ismapped() and card.win.winfo_x() >= 0 and card.win.winfo_y() >= 0


def test_an_error_card_has_no_tabs_and_only_check_again(root):
    res = {'title': 'Benchy', 'times': 1, 'model': '', 'time': '', 'plate': None, 'printer': None, 'rows': [], 'worst': 'OK', 'error': 'the printer is off'}
    card = card_of(root, res)
    assert texts(card, 'Button') == ['✕', 'Check again']


def test_register_tab_and_register_button_add_a_tab_and_a_button(root, monkeypatch):
    built, acts = [], []
    guard_ui.register_tab('nozzles', 'Nozzles', lambda parent, res, card: (built.append(res['title']), card._label(parent, 'compared', row=0, column=0)),
                          lambda res: ('9', 'warn'), order=25)
    guard_ui.register_button('compare', 'Compare nozzles', 'nozzles', lambda res: not res['error'], tab='nozzles')
    card = card_of(root, full(monkeypatch), acts)
    assert [b for b in texts(card, 'Button') if b in TABS + ['Nozzles']] == ['Check', 'Before you print', 'Nozzles', 'Spools', 'Insights']   # in its order
    assert 'Compare nozzles' not in texts(card, 'Button')                                # a button of its tab only
    pressed(card, 'Nozzles'); assert built == ['Benchy'] and 'compared' in texts(card, 'Label') and 'Compare nozzles' in texts(card, 'Button')
    pressed(card, 'Compare nozzles'); assert acts[-1] == ('nozzles', 'nozzles')
    guard_ui.register_tab('broken', 'Broken', lambda parent, res, card: 1 / 0)             # a tab that fails costs the card nothing
    card.select('broken'); assert 'This tab could not be drawn.' in texts(card, 'Label')


def test_extensions_are_imported_once_at_the_first_card_and_a_broken_one_is_skipped(root, monkeypatch, tmp_path, state):
    (tmp_path / 'ext_demo.py').write_text("import guard_ui\nLOADED = globals().setdefault('N', 0) + 1\n"
                                          "guard_ui.register_tab('demo', 'Demo', lambda p, r, c: None, order=5)\nguard_ui.register_button('demo', 'Demo', 'demo')\n", newline='')
    monkeypatch.syspath_prepend(str(tmp_path)); monkeypatch.delitem(sys.modules, 'ext_demo', raising=False)
    guard_ui.EXTENSIONS.extend(['ext_demo', 'ext_not_there'])
    res = full(monkeypatch); card = card_of(root, res); card.show(res)
    assert 'Demo' in texts(card, 'Button') and sys.modules['ext_demo'].LOADED == 1
    assert 'ext_not_there could not be loaded' in (state / 'guard.log').read_text()
    monkeypatch.delitem(sys.modules, 'ext_demo')


def test_register_action_is_what_guard_act_does_for_a_name_of_its_own(monkeypatch):
    seen = []
    monkeypatch.setattr(fg, 'ACTIONS', {}); fg.register_action('nozzles', lambda guard, res, arg: seen.append((res, arg)))
    guard = guard_with(); guard.act('nozzles', {'title': 'x'}, 'tab'); guard.act('unknown', {}, None)
    assert seen == [({'title': 'x'}, 'tab')]
    fg.register_action('boom', lambda guard, res, arg: 1 / 0); guard.act('boom', {}, None)
    assert guard.card.told[-1][0].startswith('That did not work')                          # and an action that fails ends nothing


def test_no_colour_stands_in_guard_ui_outside_its_themes():
    """A deterministic check: every colour of the card is a token of THEMES."""
    import ast
    source = open(guard_ui.__file__, encoding='utf-8').read()
    themes = next(n for n in ast.parse(source).body if isinstance(n, ast.Assign) and n.targets[0].id == 'THEMES')
    lines = source.splitlines()
    outside = '\n'.join(l for i, l in enumerate(lines, start=1) if not themes.lineno <= i <= themes.end_lineno)
    assert re.findall(r'#[0-9A-Fa-f]{3,8}\b', outside.replace("'#32770'", '')) == []
    assert re.findall(r'\brgb\(|\bhsl\(', outside) == []
    assert set(guard_ui.THEMES['dark']) == set(guard_ui.THEMES['light'])                  # every token has its light and its dark


# ---------------------------------------------------------------- the card's look (issue 28): drawn, from tokens, readable

def drawn(card, kind):
    """What the drawing helpers drew in the card, of one kind ('pill', 'meter', 'mark', ...), in the order made."""
    return [w.drawn for w in widgets(card.win) if getattr(w, 'drawn', ('',))[0] == kind]

def test_each_row_has_its_mark_its_meter_and_its_result_in_a_pill(root, monkeypatch):
    """Status is never colour alone: the banner's mark has the shape of its tone (a check, a warning sign, a cross), and
    each row's result is a word in a pill. The meter is the row's spool against its need, with the reserve's tick."""
    res = full(monkeypatch); res['rows'].append(dict(res['rows'][0], slot=2, status='SHORT', best=20.0, need=85.3, reserve=30.0, use={}))
    res['worst'] = 'SHORT'; card = card_of(root, res)
    assert drawn(card, 'mark') == [('mark', 'cross', 'danger')]                           # the banner's, for "Not enough filament"
    assert drawn(card, 'pill') == [('pill', 'Enough', 'ok'), ('pill', 'Not enough', 'danger')]
    first = res['rows'][0]
    assert drawn(card, 'meter') == [('meter', guard_ui.have_of(first), first['need'], first['reserve'], 'ok'), ('meter', 20.0, 85.3, 30.0, 'danger')]
    assert [x[1] for x in drawn(card, 'swatch')] == ['#0A2989', '#0A2989']
    for tone, kind in (('ok', 'check'), ('warn', 'warning'), ('danger', 'cross'), ('muted', 'info')):
        card.note('A note', [], tone); assert drawn(card, 'mark') == [('mark', kind, tone)], tone

def test_one_primary_button_and_the_rest_secondary(root, monkeypatch):
    card = card_of(root, full(monkeypatch))
    kinds = {w.cget('text'): w.drawn[1] for w in widgets(card.win) if w.winfo_class() == 'Button'}
    assert kinds == {'✕': 'close', 'Check': 'tab_on', 'Before you print': 'tab', 'Spools': 'tab', 'Insights': 'tab', 'Apply recommended': 'primary',
                     'Copy': 'secondary', 'Check all plates': 'secondary', 'Check again': 'secondary'}
    t = card.t; apply = next(w for w in widgets(card.win) if w.winfo_class() == 'Button' and w.cget('text') == 'Apply recommended')
    assert (apply.fill, apply.edge, apply.cget('fg')) == (t['accent'], None, t['on_accent'])
    card.select('spools')
    assert {w.cget('text'): w.drawn[1] for w in widgets(card.win) if w.winfo_class() == 'Button' and w.cget('text') in TABS} == {
        'Check': 'tab', 'Before you print': 'tab', 'Spools': 'tab_on', 'Insights': 'tab'}
    assert [x for x in drawn(card, 'indicator')] == [('indicator', 'spools')]           # the accent's rule under the tab that shows

def test_the_badges_are_pills_of_their_tone(root, monkeypatch):
    card = card_of(root, full(monkeypatch))
    assert drawn(card, 'badge') == [('badge', '✓', 'ok'), ('badge', '2', 'danger'), ('badge', '2', 'muted'), ('badge', '2', 'warn')]

def test_a_button_shows_the_mouse_and_check_again_is_done_with_once_pressed(root, monkeypatch):
    acts = []; card = card_of(root, full(monkeypatch), acts); t = card.t
    copy = next(w for w in widgets(card.win) if w.winfo_class() == 'Button' and w.cget('text') == 'Copy'); card.win.update()
    copy.winfo_id()                                                                      # makes the widget's window: without one, as in a card kept withdrawn, Tk drops the events below
    copy.event_generate('<Enter>'); assert copy.fill == t['hover']
    copy.event_generate('<ButtonPress-1>'); assert copy.fill == t['pressed']
    copy.event_generate('<Leave>'); copy.event_generate('<ButtonRelease-1>'); assert copy.fill == t['raised']
    pressed(card, 'Check again'); assert 'Checking…' in texts(card, 'Button')
    again = next(w for w in widgets(card.win) if w.winfo_class() == 'Button' and w.cget('text') == 'Checking…')
    again.invoke(); assert acts == [('recheck', None)] and (again.fill, again.cget('fg')) == (t['raised'], t['muted'])   # once: the second press does nothing
    assert str(again.cget('state')) == 'normal'                                          # greyed by its look: Tk's disabled state stipples a picture

def test_an_extension_tab_draws_with_the_cards_helpers(root, monkeypatch):
    """The helpers the module's docstring names, called from a tab of an extension, as its build would."""
    def build(parent, res, card):
        card.section(parent, 'Nozzles', row=0, column=0)
        box = card.panel(parent, 'raised', row=1, column=0, sticky='ew')
        card.swatch(box, '#C12E1F', row=0, column=0); card.pill(box, 'Hardened', 'ok', row=0, column=1)
        card.meter(box, 400, 120, 30, 'warn', row=0, column=2); card.bar(box, 0.4, 'muted', row=0, column=3)
        card.mark(box, 'danger', row=0, column=4); card._label(box, 'Left nozzle', 'muted', row=0, column=5)
        card._button(box, 'Compare', lambda: None, row=0, column=6)
    guard_ui.register_tab('nozzles', 'Nozzles', build, order=25)
    card = card_of(root, full(monkeypatch)); card.select('nozzles')
    shown = [w.drawn for w in widgets(card.body) if hasattr(w, 'drawn')]
    assert ('section', 'Nozzles') in shown and ('panel', 'raised') in shown and ('swatch', '#C12E1F') in shown and ('pill', 'Hardened', 'ok') in shown
    assert ('meter', 400.0, 120.0, 30.0, 'warn') in shown and ('bar', 0.4, 'muted') in shown and ('mark', 'cross', 'danger') in shown and ('button', 'secondary') in shown
    assert 'This tab could not be drawn.' not in texts(card, 'Label')

def test_the_spools_tab_shows_each_ams_with_its_four_trays(root, monkeypatch):
    card = card_of(root, full(monkeypatch)); card.select('spools')
    assert [x[1:] for x in drawn(card, 'tray')] == [(None, guard_ui.swatch(None, card.t)), (0.42, '#0A2989'), (0.09, '#FFFFFF'), (None, guard_ui.swatch(None, card.t))]
    labels = texts(card, 'Label')
    assert labels.count('Empty') == 2 and 'AMS C' in labels and 'C1' in labels and 'C4' in labels

def every_card(root, monkeypatch):
    """Each kind of card and each tab, as built: (what it is, the card)."""
    res = full(monkeypatch); card = card_of(root, res)
    for key in TABS: card.select({'Check': 'check', 'Before you print': 'preflight', 'Spools': 'spools', 'Insights': 'insights'}[key]); yield key, card
    card.tell('Copied.'); yield 'told', card
    card.show(res, brief=8); yield 'one line', card
    card.show(dict(res, error='the printer is off', at=1.0)); yield 'error', card
    card.note('Self-test', [(True, 'Fine.'), (False, 'Not fine.'), (None, 'A path.')], 'ok', buttons=[('Again', lambda: None)]); yield 'note', card
    card.line('Checking the spools…'); yield 'checking', card
    card.ask_amount(res, {'label': 'Ext', 'name': '', 'type': 'PETG', 'grams': 412.0, 'entered': 1.0}); yield 'amount', types.SimpleNamespace(win=card.asking, t=card.t)

def hex_of(w, colour):
    return '#%02X%02X%02X' % tuple(v // 257 for v in w.winfo_rgb(colour))

@pytest.mark.parametrize('mode', ['dark', 'light'])
def test_every_word_on_every_card_meets_wcag_aa_on_what_it_stands_on(root, monkeypatch, mode):
    """The card as built, not the token list: each text's colour against the fill under it (a pill's, a button's, a
    panel's), 4.5 to 1 at least (3 to 1 from the title's size, bold), in both themes."""
    import guard_draw as draw
    monkeypatch.setattr(guard_ui, 'theme', lambda: guard_ui.THEMES[mode])
    seen = 0
    for what, card in every_card(root, monkeypatch):
        for w in widgets(card.win):
            if w.winfo_class() not in ('Label', 'Button') or not str(w.cget('text')).strip(): continue
            under = getattr(w, 'fill', None) or hex_of(w, w.cget('bg'))
            size = abs(int(w.tk.call('font', 'actual', w.cget('font'), '-size')))
            need = guard_ui.LARGE if size >= guard_ui.FONT['title'] else guard_ui.TEXT
            ratio = draw.contrast(hex_of(w, w.cget('fg')), under)
            assert ratio >= need, f"{mode} {what}: {w.cget('text')!r} is {ratio:.2f} to 1 on {under}"
            seen += 1
    assert seen > 60

@pytest.mark.parametrize('mode', ['dark', 'light'])
def test_every_pair_of_tokens_the_card_uses_meets_wcag_aa(mode):
    import guard_draw as draw
    t = guard_ui.THEMES[mode]
    low = [(a, b, round(draw.contrast(t[a], t[b]), 2), need) for a, b, need in guard_ui.CONTRAST if draw.contrast(t[a], t[b]) < need]
    assert low == []
    assert {a for a, _, _ in guard_ui.CONTRAST} >= {'text', 'muted', 'link', 'on_accent', 'badge_text', 'ok_text', 'warn_text', 'danger_text', 'muted_text', 'focus', 'tick'}
    assert t['focus'] == t['text'] and draw.contrast(t['on_accent'], t['surface']) < 1.5   # what the keyboard's ring is laid out on (guard_ui.TK_FOCUS_ROW)

def test_the_card_is_drawn_for_the_screens_scale(root, monkeypatch):
    """At 150 % every distance and picture is half again as large: the pictures are drawn for the screen, not scaled."""
    before = root.tk.call('tk', 'scaling')
    try:
        sizes = {}
        for scaling in (96 / 72, 1.5 * 96 / 72):
            root.tk.call('tk', 'scaling', scaling)
            card = card_of(root, full(monkeypatch))
            mark = next(w for w in widgets(card.win) if getattr(w, 'drawn', ('',))[0] == 'mark')
            sizes[scaling] = (round(card.k, 2), mark.winfo_reqwidth(), card.px(guard_ui.PAD['lg']))
            card.close()
        assert list(sizes.values()) == [(1.0, guard_ui.SIZE['mark'], guard_ui.PAD['lg']), (1.5, round(guard_ui.SIZE['mark'] * 1.5), round(guard_ui.PAD['lg'] * 1.5))]
    finally: root.tk.call('tk', 'scaling', before)

def test_no_size_font_or_duration_stands_in_guard_ui_outside_its_tokens():
    """A deterministic check, as for colours: a distance, a font family or a duration in the card's code is a token
    (SPACE, PAD, SIZE, RADIUS, FONT, FAMILY, DURATION, WRAP...), never a figure where it is used. 0 is no distance."""
    import ast
    source = open(guard_ui.__file__, encoding='utf-8').read()
    tree = ast.parse(source)
    sized = {'padx', 'pady', 'ipadx', 'ipady', 'width', 'height', 'wraplength', 'wrap', 'size', 'highlightthickness', 'bd', 'borderwidth', 'minsize', 'font'}
    def figures(expr):
        """The numbers in an expression, but 0 and a count of a token (the 2 of 2 * PAD['md'])."""
        above = {child: node for node in ast.walk(expr) for child in ast.iter_child_nodes(node)}
        for c in ast.walk(expr):
            if isinstance(c, ast.Constant) and type(c.value) in (int, float) and c.value != 0:
                if not (isinstance(above.get(c), ast.BinOp) and isinstance(above[c].op, (ast.Mult, ast.Div, ast.FloorDiv))): yield c.value
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            found += [(node.lineno, k.arg, x) for k in node.keywords if k.arg in sized for x in figures(k.value)]
            if getattr(node.func, 'attr', '') == 'after' and node.args: found += [(node.lineno, 'after', x) for x in figures(node.args[0])]
    assert found == []
    family = next(n for n in tree.body if isinstance(n, ast.Assign) and getattr(n.targets[0], 'id', '') == 'FAMILY')
    named = [(c.lineno, c.value) for c in ast.walk(tree) if isinstance(c, ast.Constant) and isinstance(c.value, str) and 'Segoe' in c.value
             and not family.lineno <= c.lineno <= family.end_lineno and not c.value.startswith('"""') and '\n' not in c.value]
    assert named == []                                                                   # a family is named in FAMILY only


# ---------------------------------------------------------------- Guard.act: copy, tab, all_plates, apply

class FakeCard:
    """The card as the guard sees it: what it was told, and the tab."""
    def __init__(self): self.win, self.one_line, self.beside, self.tab, self.told, self.shown = None, False, None, 'check', [], []
    def is_open(self): return self.win is not None
    def tell(self, text, tone='muted'): self.told.append((text, tone))
    def select(self, key): self.tab = key
    def show(self, res, brief=0, beside=None, hold=False): self.win, self.res = object(), res; self.shown.append(('show', beside))
    def close(self): self.win = None
    def follow(self): pass

class Root:
    def __init__(self): self.clip = ''
    def clipboard_clear(self): self.clip = ''
    def clipboard_append(self, text): self.clip += text
    def quit(self): pass

def guard_with():
    guard = fg.Guard(dict(CFG), Root(), standing=False); guard.card = FakeCard(); return guard

def queued(guard):
    guard.todo.get(timeout=5)()


def test_act_tab_copy_and_all_plates(state, monkeypatch):
    res = full(monkeypatch); guard = guard_with()
    guard.act('tab', res, 'insights'); assert guard.card.tab == 'insights'
    guard.act('copy', res, 'check'); assert guard.root.clip == fg.report_text(res) and guard.card.told[-1][0] == 'Answer copied.'
    guard.act('copy', res, 'insights'); assert guard.root.clip == 'C3 PETG: 90 g left, 60 g a week, 5 days left (order now)'
    del res['insights']; guard.act('copy', res, 'insights'); assert guard.card.told[-1][0] == 'Nothing to copy.'
    found = []
    monkeypatch.setattr(fg, 'check_sliced', lambda path, cfg: (found.append(path), dict(res, title='All of Benchy'))[1])
    monkeypatch.setattr(fg, 'newest_gcode', lambda pid=None: 'plate.gcode')
    guard.act('all_plates', res); queued(guard)
    assert found == ['plate.gcode'] and guard.card.res['title'] == 'All of Benchy'


def test_apply_fills_send_print_job_when_it_is_open_and_says_what_it_could_not(state, monkeypatch):
    res = full(monkeypatch); guard = guard_with(); calls = []; full_res = [res]       # fill is given the fresh answer, not the card's
    send = types.ModuleType('guard_send')
    send.fill = lambda pid, plan, res: (calls.append((pid, plan, res['title'], res is not full_res[0])), {'filled': plan, 'failed': [{'slot': 2, 'tray': 'B3'}], 'reason': 'tray not offered'})[1]
    monkeypatch.setitem(sys.modules, 'guard_send', send)
    monkeypatch.setattr(guard_ui, 'send_dialogs', lambda: {77: 1}); monkeypatch.setattr(guard_ui, 'visible', lambda hwnd: True)
    guard.act('apply', res); queued(guard)
    assert calls == [(1, [{'slot': 1, 'tray': 'C3'}], 'Benchy', True)] and guard.card.shown == [('show', 77)]               # the card beside the dialog
    text, tone = guard.card.told[-1]
    assert 'Put into "Send print job": 1 -> C3' in text and 'pick by hand: 2 -> B3 (tray not offered)' in text and 'Send is yours to press' in text and tone == 'warn'
    assert fg.load_state()['advice']['Benchy']['plan'] == [{'slot': 1, 'tray': 'C3'}] and fg.load_state()['advice']['Benchy']['filled'] is True


def test_apply_does_not_set_trays_the_fresh_check_no_longer_recommends(state, monkeypatch):
    """The card recommends C3, which has gone down to 20 g since: the old advice was set in the dialog, in the tone of success."""
    res = full(monkeypatch); guard = guard_with(); send = types.ModuleType('guard_send'); send.fill = lambda *a: pytest.fail('it set a tray')
    monkeypatch.setitem(sys.modules, 'guard_send', send); monkeypatch.setattr(guard_ui, 'send_dialogs', lambda: {77: 1}); running(monkeypatch, blue_reads(20))
    guard.act('apply', res); queued(guard)
    assert guard.card.told[-1] == ('There is no recommended plan for this plate.', 'warn')


def test_apply_without_the_dialog_shows_the_trays_and_presses_nothing(state, monkeypatch):
    res = full(monkeypatch); guard = guard_with(); calls = []
    send = types.ModuleType('guard_send'); send.fill = lambda pid, plan, res: calls.append(plan)
    monkeypatch.setitem(sys.modules, 'guard_send', send); monkeypatch.setattr(guard_ui, 'send_dialogs', lambda: {})
    guard.act('apply', res); queued(guard)
    assert calls == [] and 'Pick these trays in "Send print job" (it is not open):\n1' in guard.card.told[-1][0] and '-> C3' in guard.card.told[-1][0]
    assert fg.load_state()['advice']['Benchy']['filled'] is False
    monkeypatch.setitem(sys.modules, 'guard_send', None); monkeypatch.setattr(guard_ui, 'send_dialogs', lambda: {77: 1})     # the dialog is open, the module is not there
    guard.act('apply', res); queued(guard); assert guard.card.told[-1][0].startswith('Pick these trays in "Send print job":')
    bare = {k: v for k, v in res.items() if k != 'plan'}; monkeypatch.setattr(fg, 'evaluate', lambda *a, **k: dict(bare))        # a check that gives no plan
    del res['plan']; guard.act('apply', res); queued(guard); assert guard.card.told[-1][0] == 'There is no recommended plan for this plate.'


def test_the_running_prints_leftover_is_worded_as_the_guard_words_it(root, monkeypatch):
    res = full(monkeypatch); res['printer'].update(state='RUNNING', counted=True, beyond={'C3': 40.0})
    for extra, said in (({'groups': None}, "needs 40 g more of C3's filament than the loaded spools hold."), ({'groups': [['C3', 'C2']]}, 'needs 40 g more than C3 and the spools the AMS goes on with from it hold.'),
                        ({'groups': [['C3', 'C2']], 'refill': False}, 'needs 40 g more than C3 holds, and AMS auto refill is off.')):
        res['printer'].update(extra); card = card_of(root, res)
        assert any(said in x for x in texts(card, 'Label')), extra


def test_apply_shows_the_sentence_guard_send_gives_when_it_has_one(state, monkeypatch):
    res = full(monkeypatch); guard = guard_with()
    send = types.ModuleType('guard_send'); send.fill = lambda pid, plan, res: {'filled': plan, 'failed': [], 'reason': ''}; send.summary = lambda result: 'Filled 1 of 1.'
    monkeypatch.setitem(sys.modules, 'guard_send', send); monkeypatch.setattr(guard_ui, 'send_dialogs', lambda: {77: 1}); monkeypatch.setattr(guard_ui, 'visible', lambda hwnd: True)
    guard.act('apply', res); queued(guard)
    assert guard.card.told[-1] == ('Filled 1 of 1.', 'ok')


def test_a_told_line_goes_with_its_tab_and_never_stacks(root, monkeypatch):
    res = full(monkeypatch); card = card_of(root, res)
    card.tell('Answer copied.'); assert 'Answer copied.' in texts(card, 'Label')
    card.select('spools')
    assert 'Answer copied.' not in texts(card, 'Label') and card.told is None
    card.tell('One.'); card.tell('Two.')
    assert 'One.' not in texts(card, 'Label') and texts(card, 'Label').count('Two.') == 1
