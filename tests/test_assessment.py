"""Judging one filament against the spools that could print it (filament_guard.assess)."""
import json

import filament_guard as fg
from helpers import CFG, tray, fil, running, H2D_SWITCH, H2D_LIVE, h2d_live


def test_enough_tight_short():
    assert fg.assess(fil(50), [tray('B2', 81)], CFG)['status'] == 'OK'
    assert fg.assess(fil(50), [tray('B2', 52)], CFG)['status'] == 'TIGHT'            # holds it, not with the 10 % margin
    row = fg.assess(fil(50), [tray('B2', 33)], CFG)
    assert row['status'] == 'SHORT' and 'short by 17 g' in row['note']
    assert fg.assess(fil(10), [tray('B2', 81)], CFG, times=9)['status'] == 'SHORT'

def test_a_nearly_empty_spool_is_tight_however_small_the_need():
    """2026-11-19: C3, a 1 kg spool the AMS put at 105 g, ran dry after 84-85 g of a print that needed 85.3 g."""
    row = fg.assess(fil(85.3, colour='#0A2989'), [tray('C3', 105, colour='#0A2989', weight=1000)], CFG)
    assert row['status'] == 'TIGHT' and '20 g to spare' in row['note'] and '30 g out' in row['note']
    assert fg.assess(fil(85.3, colour='#0A2989'), [tray('C3', 116, colour='#0A2989', weight=1000)], CFG)['status'] == 'OK'
    assert fg.assess(fil(5), [tray('B2', 30, weight=1000)], CFG)['status'] == 'TIGHT'       # 5 g from a spool that may be 30 g out
    assert fg.assess(fil(400), [tray('B2', 435, weight=1000)], CFG)['status'] == 'TIGHT'    # the 10 % of a large need is the larger reserve

def test_the_reserve_is_a_share_of_the_largest_spool_the_filament_could_be_printed_from():
    """Not of the fullest spool's: which spool is the fullest changes with what is learned of the trays, and the reserve
    must not."""
    small, large = tray('B2', 200, weight=250), tray('C1', 10, weight=1000)
    assert fg.assess(fil(180), [dict(small)], CFG)['reserve'] == 18.0 and fg.assess(fil(180), [dict(small)], CFG)['status'] == 'OK'   # alone: 10 % of the need
    for trays in ([small, large], [large, small]):
        row = fg.assess(fil(180), [dict(t) for t in trays], CFG)
        assert (row['status'], row['reserve'], row['best']) == ('TIGHT', 30.0, 200) and "the AMS's figure can be 30 g out" in row['note']
    assert fg.assess(fil(180), [dict(small), tray('C1', 10)], CFG)['reserve'] == 30.0      # a spool whose full weight the printer does not know counts as a 1 kg spool

GUESS = "which spools the AMS pairs is the guard's guess: this printer does not report it"

def test_two_spools_of_the_same_filament():
    """Together they hold the need and the reserve: "needs two spools", the lower one picked first. Together they hold
    the need only: "tight across two spools". The reserve is asked of their total as of one spool: 70 g for a 50 g need,
    with a reserve of 30 g, read "needs two spools"."""
    row = fg.assess(fil(50), [tray('B2', 45), tray('C1', 40)], CFG)
    assert (row['status'], row['best'], row['total']) == ('SPLIT', 45, 85)
    assert row['use'] == {'trays': ['C1', 'B2'], 'why': 'start on C1, the lower spool: the AMS empties it, then goes on to B2'}
    row = fg.assess(fil(50), [tray('B2', 30), tray('C1', 40)], CFG)
    assert (row['status'], row['best'], row['total']) == ('TIGHT', 40, 70)
    assert row['note'] == f"tight across two spools, C1 + B2: 20 g to spare, and the AMS's figure can be 30 g out; AMS auto refill must be on; {GUESS}"
    assert row['use']['trays'] == ['B2', 'C1'] and fg.severity(row) > fg.SEVERITY['SPLIT']      # needs two spools, and lacks the reserve as well

def test_another_material_never_counts():
    row = fg.assess(fil(50), [tray('A2', 900, typ='PETG', fid='GFG02')], CFG)
    assert row['status'] == 'MISSING' and row['trays'] == []

def test_spool_on_the_other_nozzle_does_not_count():
    row = fg.assess(fil(50, nozzle='right'), [tray('B2', 900, nozzle='left')], CFG)
    assert row['status'] == 'MISSING' and 'other nozzle (B2)' in row['note']
    assert fg.assess(fil(50, nozzle='right'), [tray('Ext', 900, nozzle=None)], CFG)['status'] == 'OK'

def test_similar_colour_of_another_product_is_named_not_counted():
    row = fg.assess(fil(50), [tray('B2', 33), tray('B3', 192, colour='#D02727', fid='GFA06', name='PLA Silk+')], CFG)
    assert row['status'] == 'SHORT' and [t['label'] for t in row['trays']] == ['B2'] and 'B3 PLA Silk+ 192 g' in row['note']

def test_another_colour_never_counts():
    """2026-11-19: with the blue spool empty, blue read "enough" on C1, a terracotta PLA Marble with 708 g."""
    row = fg.assess(fil(85.3, colour='#0A2989'), [tray('C1', 708, colour='#AD4E38', name='PLA Marble'), tray('C2', 538, colour='#FFFFFF')], CFG)
    assert row['status'] == 'COLOUR' and row['trays'] == [] and row['best'] is None
    assert 'nearest is C1 PLA Marble (#AD4E38), 708 g' in row['note']
    res = {'error': None, 'worst': 'COLOUR', 'rows': [row]}
    assert fg.exit_code(res) == 2 and fg.headline(res) == 'A filament of this print is not loaded' and 'COLOUR' in fg.DEFAULTS['popup_on']

def test_spool_without_an_amount_is_unknown_not_empty():
    assert fg.assess(fil(50), [tray('A3', None)], CFG)['status'] == 'UNKNOWN'

def test_grams_left():
    assert fg.grams_left({'remain_g': 81, 'remain': 8, 'tray_weight': '1000'}) == 81
    assert fg.grams_left({'remain': 8, 'tray_weight': '1000'}) == 80                  # older firmware: percent of the spool
    assert fg.grams_left({'remain_g': 0, 'remain': 0, 'tray_weight': '1000'}) == 0    # a tagged spool that is empty
    assert fg.grams_left({'remain_g': -1, 'remain': -1, 'tray_weight': '0'}) is None  # no tag, nothing measured
    assert fg.grams_left({'remain_g': 0, 'remain': 0, 'tray_weight': '0'}) is None    # an external spool holder with nothing known

def test_trays_of_a_two_nozzle_status():
    """Without a track switch, bits 8-11 of the AMS 'info' word name the nozzle it feeds: 0 right, 1 left."""
    status = {'device': {'extruder': {'info': [{'id': 0, 'snow': 0x0202}, {'id': 1, 'snow': 0xFEFF}]}},
              'ams': {'ams': [{'id': '1', 'info': '01000103', 'tray': [{'id': '1', 'tray_type': 'PLA', 'tray_color': 'C12E1FFF', 'remain_g': 81, 'tray_info_idx': 'GFA00'}, {'id': '2'}]},
                              {'id': '2', 'info': '00000003', 'tray': [{'id': '2', 'tray_type': 'PLA', 'tray_color': '0A2989FF', 'remain_g': 105}]}]},
              'vir_slot': [{'id': '254', 'tray_type': ''}]}
    trays, two = fg.trays_of(status)
    assert two and [(t['label'], t['nozzle'], t['switch'], t['grams'], t['colour']) for t in trays] == [('B2', 'left', False, 81, '#C12E1F'), ('C3', 'right', False, 105, '#0A2989')]
    assert [t['weight'] for t in trays] == [None, None]
    status['ams']['ams'][0]['tray'][0]['tray_weight'] = '1000'
    assert fg.trays_of(status)[0][0]['weight'] == 1000
    del status['ams']['ams'][1]['info']                                             # no word: the tray the right nozzle loaded tells
    assert [t['nozzle'] for t in fg.trays_of(status)[0]] == ['left', 'right']

def test_trays_behind_the_track_switch_feed_either_nozzle():
    trays, two = fg.trays_of(H2D_SWITCH)
    assert two and [(t['label'], t['nozzle'], t['switch']) for t in trays] == [('B2', None, True), ('C2', None, True)]
    # An X2D (ha-bambulab PR #2166): an AMS 2 Pro and an AMS HT on the switch, the HT's filament at the left nozzle now.
    x2d = {'device': {'extruder': {'info': [{'id': 0, 'snow': 65535}, {'id': 1, 'snow': 32768}]}, 'fila_switch': {'in': [32768, -1], 'out': [1, 1]}},
           'ams': {'ams': [{'id': '0', 'info': '11001E03', 'tray': [{'id': '2', 'tray_type': 'PLA', 'tray_color': '000000FF'}]},
                           {'id': '128', 'info': '10002E04', 'tray': [{'id': '0', 'tray_type': 'PA', 'tray_color': '000000FF'}]}]}}
    assert [(t['label'], t['nozzle'], t['switch']) for t in fg.trays_of(x2d)[0]] == [('A3', None, True), ('HT-A', None, True)]

def test_a_filament_for_the_left_nozzle_is_found_behind_the_switch():
    """2026-12-16, a shoe rack in black PETG for the left nozzle: "PETG is loaded only for the other nozzle (B2)"."""
    trays, _ = fg.trays_of(H2D_SWITCH)
    for side in ('left', 'right'):
        row = fg.assess(fil(358.2, '#000000', 'PETG', 'GFG00', nozzle=side), trays, CFG)
        assert row['status'] == 'OK' and row['trays'][0]['label'] == 'B2'
    plain = [dict(t, nozzle='right', switch=False) for t in trays]                  # the same spools plumbed to the right nozzle only
    assert fg.assess(fil(358.2, '#000000', 'PETG', 'GFG00', nozzle='left'), plain, CFG)['status'] == 'MISSING'

def test_the_answer_says_the_track_switch_feeds_either_nozzle(state, monkeypatch):
    plate = {'printer_model': 'Bambu Lab H2D', 'time': '', 'layers': 10,
             'filaments': [{'slot': 1, 'type': 'PETG', 'fid': 'GFG00', 'colour': '#000000', 'name': 'Bambu PETG Basic', 'grams': 358.2, 'nozzle': 'left'}]}
    running(monkeypatch, dict(H2D_SWITCH, gcode_state='IDLE')); res = fg.evaluate(plate, CFG, 'Shoe rack')
    assert res['rows'][0]['status'] == 'OK' and res['printer']['switch'] == ['B', 'C']
    assert 'the Filament Track Switch feeds either nozzle from AMS B and C, so their spools count for both' in fg.report_text(res)
    one_nozzle = dict(plate, filaments=[dict(plate['filaments'][0], nozzle=None)])  # a plate for one nozzle: nothing to say
    assert 'Track Switch' not in fg.report_text(fg.evaluate(one_nozzle, CFG, 'Shoe rack'))

def test_two_slots_of_one_colour_are_judged_together():
    fils = [dict(fil(80), slot=1), dict(fil(80), slot=2)]; trays = [tray('B2', 100, weight=250)]
    rows = [fg.assess(f, trays, CFG) for f in fils]
    assert [r['status'] for r in rows] == ['OK', 'OK']                                  # each alone fits the spool
    fg.share_spools(rows, fils, trays, CFG, 1)
    assert [r['status'] for r in rows] == ['SHORT', 'SHORT'] and 'filaments 1, 2 share B2 and need 160 g together: short by 60 g' in rows[0]['note']

def test_the_spools_a_print_goes_on_with_are_taken_in_the_order_without_learning():
    """B owes 65 g more than it holds; A and C hold the same filament. Learning that counts A lower must not leave A
    counted higher than without learning, as taking C first (now the fullest) would."""
    trays = [tray('A1', 100), tray('B1', 20), tray('C1', 90)]
    learned = {'A1': {'credited': 50.0, 'evidence': 'it read 50 g when a spool ran dry in it on 19 Nov'}}
    plain = {t['label']: t['grams'] for t in fg.credit([dict(t) for t in trays], {'B1': 85.0})}
    strict = {t['label']: t['grams'] for t in fg.credit([dict(t) for t in trays], {'B1': 85.0}, learned)}
    assert plain == {'A1': 35.0, 'B1': 0.0, 'C1': 90.0} and strict == {'A1': 0.0, 'B1': 0.0, 'C1': 75.0}

def tray_labels(row):
    return [t['label'] for t in row['trays']]

def judged(fils, trays, times=1):
    """The rows of a plate, as evaluate judges them: (each filament's status alone, the rows once those that share a spool were judged together)."""
    rows = [fg.assess(f, trays, CFG, times) for f in fils]; alone = [r['status'] for r in rows]
    fg.share_spools(rows, fils, trays, CFG, times)
    return alone, rows

def test_a_spool_that_stands_in_for_another_product_is_shared_with_its_own_filament():
    """Slot 1 is PLA Basic black, slot 2 PLA Matte black, of which no spool is loaded: A1, PLA Basic, counts for both, and
    A2 for slot 2 alone. Their tray lists differ, so each was judged alone, and both read "enough" on A1's 100 g."""
    fils = [dict(fil(60, '#000000'), slot=1), dict(fil(60, '#000000', fid='GFA01'), slot=2)]
    alone, rows = judged(fils, [tray('A1', 100, '#000000', weight=1000), tray('A2', 30, '#000000', fid='GFL99', name='Generic PLA', weight=1000)])
    assert alone == ['OK', 'OK'] and [tray_labels(r) for r in rows] == [['A1'], ['A1', 'A2']]
    assert [r['status'] for r in rows] == ['SHORT', 'SHORT']
    assert rows[0]['note'] == 'filaments 1, 2 share A1 and need 120 g together: short by 20 g; similar colour: A2 Generic PLA 30 g'
    assert rows[1]['note'] == ("filaments 1, 2 share A1 and need 120 g together: short by 20 g; AMS auto refill does not go on from A1 to A2 (30 g); "
                               "A1 is PLA Basic and A2 is Generic PLA, another product than the project's Bambu PLA Basic")

def test_the_external_spool_is_shared_by_the_filaments_of_both_nozzles():
    """An external spool that counts for either nozzle (beside an AMS behind the track switch, or on a holder that is
    neither nozzle's own: trays_of): the left nozzle's filament can also print from B1, the right one's only from Ext,
    which does not hold both. A holder that is one nozzle's own is not shared with the other nozzle's filament."""
    fils = [dict(fil(60, nozzle='left'), slot=1), dict(fil(60, nozzle='right'), slot=2)]
    alone, rows = judged(fils, [tray('B1', 20, nozzle='left', weight=1000), tray('Ext', 100, weight=1000)])
    assert alone == ['OK', 'OK'] and [tray_labels(r) for r in rows] == [['Ext', 'B1'], ['Ext']]
    assert [r['status'] for r in rows] == ['SHORT', 'SHORT']
    assert rows[0]['note'] == 'filaments 1, 2 share Ext and need 120 g together: short by 20 g; AMS auto refill does not go on from Ext to B1 (20 g)'
    assert rows[1]['note'] == 'filaments 1, 2 share Ext and need 120 g together: short by 20 g'
    alone, rows = judged(fils, [tray('B1', 100, nozzle='right', weight=1000), tray('Ext', 100, nozzle='left', weight=1000)])   # the left nozzle's holder (id 254)
    assert [tray_labels(r) for r in rows] == [['Ext'], ['B1']] and alone == [r['status'] for r in rows] == ['OK', 'OK'] and rows[0]['note'] == rows[1]['note'] == ''

def test_two_shades_within_tolerance_of_one_spool_share_it():
    """Two greys of the project, both within the colour tolerance of the grey in A1; only the lighter one is also within
    it of A2."""
    fils = [dict(fil(60, '#808080', fid=''), slot=1), dict(fil(60, '#949494', fid=''), slot=2)]
    alone, rows = judged(fils, [tray('A1', 100, '#8A8A8A', fid='', weight=1000), tray('A2', 20, '#9E9E9E', fid='', weight=1000)])
    assert alone == ['OK', 'OK'] and [tray_labels(r) for r in rows] == [['A1'], ['A1', 'A2']]
    assert [r['status'] for r in rows] == ['SHORT', 'SHORT']
    assert rows[0]['note'] == 'filaments 1, 2 share A1 and need 120 g together: short by 20 g'
    assert rows[1]['note'] == 'filaments 1, 2 share A1 and need 120 g together: short by 20 g; AMS auto refill does not go on from A1 to A2 (20 g)'

def test_a_filament_is_judged_with_those_it_shares_a_spool_with_against_its_own_spools():
    """Three greys in a row: slot 1 prints from A1, slot 2 from A1 or A2, slot 3 from A2. Slot 2 may take either, so it
    is added to both of the others, and they to it; slots 1 and 3 share nothing and are not added to each other."""
    fils = [dict(fil(60, c, fid=''), slot=n) for n, c in ((1, '#808080'), (2, '#949494'), (3, '#A8A8A8'))]
    alone, rows = judged(fils, [tray('A1', 250, '#8A8A8A', fid='', weight=1000), tray('A2', 100, '#9E9E9E', fid='', weight=1000)])
    assert alone == ['OK', 'OK', 'OK'] and [tray_labels(r) for r in rows] == [['A1'], ['A1', 'A2'], ['A2']]
    assert [r['status'] for r in rows] == ['OK', 'OK', 'SHORT']                         # 120 g of A1's 250; 180 g of them; 120 g of A2's 100
    assert [r['note'] for r in rows] == ['filaments 1, 2 share A1 and need 120 g together', 'filaments 1, 2, 3 share A1 + A2 and need 180 g together',
                                         'filaments 2, 3 share A2 and need 120 g together: short by 20 g']

def test_a_spool_of_another_product_that_counts_is_named_even_when_there_is_enough():
    """PLA Basic red in the project, only a PLA Silk+ red loaded (31 apart in colour): it counts, as it can be picked at
    "Send print job", and the row says which spool that is. It read "enough" with nothing said."""
    silk = tray('B3', 192, colour='#D02727', fid='GFA06', name='PLA Silk+')
    row = fg.assess(fil(50), [silk], CFG)
    assert row['status'] == 'OK' and row['note'] == "B3 is PLA Silk+, another product than the project's Bambu PLA Basic"
    row = fg.assess(fil(50), [silk, tray('C1', 20, colour='#C02020', fid='GFL99', name='')], CFG)       # two of them, one that names no product
    assert row['status'] == 'OK' and row['note'] == "B3 is PLA Silk+ and C1 is PLA, another product than the project's Bambu PLA Basic"
    row = fg.assess(fil(50), [dict(silk, grams=None)], CFG)
    assert row['status'] == 'UNKNOWN' and row['note'] == "B3 reports no remaining amount; B3 is PLA Silk+, another product than the project's Bambu PLA Basic"
    assert fg.assess(fil(50), [tray('B2', 81)], CFG)['note'] == ''                                     # the project's own product
    assert fg.assess(fil(50, fid=''), [silk], CFG)['note'] == ''                                       # a project that names no product

def test_two_spools_count_together_only_where_ams_auto_refill_goes_on_from_one_to_the_other():
    """The same product and colour, both in an AMS. A total reached only with another spool is "not enough", and the note
    names that spool and its amount: it read "AMS auto refill must be on" across an AMS tray and the external spool."""
    row = fg.assess(fil(100), [tray('A1', 60), tray('Ext', 60)], CFG)
    assert (row['status'], row['best'], row['total']) == ('SHORT', 60, 120)
    assert row['note'] == 'short by 40 g; AMS auto refill does not go on from A1 to Ext (60 g)'
    row = fg.assess(fil(100, fid='GFA01'), [tray('A1', 60), tray('A2', 60, colour='#D02727', fid='GFA06', name='PLA Silk+')], CFG)   # two other products
    assert row['status'] == 'SHORT' and row['note'] == ("short by 40 g; AMS auto refill does not go on from A1 to A2 (60 g); "
                                                        "A1 is PLA Basic and A2 is PLA Silk+, another product than the project's Bambu PLA Basic")
    row = fg.assess(fil(100, fid=''), [tray('A1', 60, fid=''), tray('A2', 60, colour='#C43020', fid='')], CFG)                       # two shades
    assert row['status'] == 'SHORT' and row['note'] == 'short by 40 g; AMS auto refill does not go on from A1 to A2 (60 g)'
    three = [tray('A1', 60), tray('A2', 60), tray('Ext', 30)]
    row = fg.assess(fil(90), three, CFG)
    ext = 'AMS auto refill does not go on from A1 + A2 to Ext (30 g)'                                   # named, not counted
    assert row['status'] == 'SPLIT' and row['note'] == f'only across A1 + A2: AMS auto refill must be on; {GUESS}; {ext}'
    row = fg.assess(fil(100), three, CFG)                                                              # the need, not the reserve
    assert row['status'] == 'TIGHT' and row['note'] == f"tight across two spools, A1 + A2: 20 g to spare, and the AMS's figure can be 30 g out; AMS auto refill must be on; {GUESS}; {ext}"
    row = fg.assess(fil(140), three, CFG)
    assert row['status'] == 'SHORT' and row['note'] == 'short by 20 g; AMS auto refill does not go on from A1 + A2 to Ext (30 g)'
    assert fg.assess(fil(200), three, CFG)['note'] == 'short by 50 g'                                  # not there with every spool either
    row = fg.assess(fil(90), [tray('A1', 60), tray('A2', 60)], CFG)
    assert row['status'] == 'SPLIT' and row['note'] == f'only across these spools: AMS auto refill must be on; {GUESS}'
    res = {'error': None, 'worst': 'SHORT', 'rows': [fg.assess(fil(100), [tray('A1', 60), tray('Ext', 60)], CFG)]}
    assert fg.exit_code(res) == 2 and fg.headline(res) == 'Not enough filament for this print'

def test_a_filament_without_a_weight_is_unknown_and_says_why():
    """Bambu Studio writes 0.00 g for a filament whose profile has density 0 (parse_plate keeps it, with no grams): how
    much it needs cannot be told, so it is not "enough" whatever the spool holds. A spool that is not loaded is still
    the worse answer."""
    blue = dict(fil(None, colour='#0A2989'), density=0.0)
    row = fg.assess(blue, [tray('C3', 900, colour='#0A2989')], CFG, times=3)
    assert (row['status'], row['need'], tray_labels(row), row['best']) == ('UNKNOWN', None, ['C3'], 900)   # with its spools: those that share them are judged by it
    assert row['note'] == "Bambu Studio gives no weight for this filament (its profile's density is 0)"
    assert fg.assess(dict(blue, density=1.24), [tray('C3', 900, colour='#0A2989')], CFG)['note'] == 'Bambu Studio gives no weight for this filament'
    assert fg.assess(blue, [tray('C3', 900)], CFG)['status'] == 'COLOUR' and fg.assess(blue, [tray('A2', 900, typ='PETG')], CFG)['status'] == 'MISSING'
    res = {'title': 'Vase', 'times': 1, 'error': None, 'worst': 'UNKNOWN', 'rows': [row], 'printer': {'model': 'Bambu Lab H2D', 'state': 'IDLE'}}
    assert fg.need_text(row) == '?' and fg.need_text(fg.assess(fil(50), [tray('B2', 81)], CFG)) == '50.0 g'
    assert fg.exit_code(res) == 1 and fg.report_text(res).splitlines()[2] == (
        "   2 PLA      #0A2989 Bambu PLA Basic        needs         ?   C3         has 900 g                  unknown"
        "  (Bambu Studio gives no weight for this filament (its profile's density is 0))")

def test_a_spool_of_unknown_full_weight_or_with_an_entered_amount_counts_as_1_kg_for_the_reserve():
    """Such a tray had 10 % of the need for a reserve and nothing of the spool: 100 g of a spool put at 115 g read
    "enough" where a 1 kg spool at 115 g is "tight". An amount typed in rests on a kitchen scale and a typed empty-spool
    weight, and had 3 % of itself."""
    row = fg.assess(fil(100), [tray('B2', 115)], CFG)                                      # the printer reports no full weight
    assert (row['status'], row['reserve']) == ('TIGHT', 30.0) and "15 g to spare, and the AMS's figure can be 30 g out" in row['note']
    row = fg.assess(fil(100), [dict(tray('A3', 115, weight=115.0), entered=1.7e9)], CFG)   # as guard_ledger gives it: the amount first entered for a weight
    assert (row['status'], row['reserve']) == ('TIGHT', 30.0)
    assert fg.assess(fil(100), [tray('B2', 115, weight=250)], CFG)['status'] == 'OK'       # a 250 g spool by the printer's word: 10 % of the need is the larger
    assert fg.assess(fil(400), [tray('B2', 445)], CFG)['reserve'] == 40.0                  # as it is of a large need
    assert fg.assess(fil(100), [dict(tray('A3', 2500, weight=3000.0), entered=1.7e9)], CFG)['reserve'] == 90.0   # 3 kg entered: 3 % of that, as before, not of 1 kg

def test_a_filament_that_shares_a_spool_with_one_without_a_weight_is_not_enough_either():
    """Two blues of a plate print from C3, and Bambu Studio gives the first no weight (its profile has density 0). The
    second, 50 g of a spool that holds 900 g, read "enough" in its row, though what the first takes of C3 cannot be
    told. A filament that shares no spool with it is judged as before."""
    blue, no_weight = dict(fil(50, colour='#0A2989'), slot=2), dict(fil(None, colour='#0A2989'), slot=1, density=0.0)
    trays = [tray('C3', 900, colour='#0A2989', weight=1000), tray('B2', 900, weight=1000)]
    alone, rows = judged([no_weight, blue, dict(fil(50), slot=3)], trays)
    assert alone == ['UNKNOWN', 'OK', 'OK'] and [tray_labels(r) for r in rows] == [['C3'], ['C3'], ['B2']]
    assert [(r['status'], r['note']) for r in rows] == [('UNKNOWN', "Bambu Studio gives no weight for this filament (its profile's density is 0)"),
                                                        ('UNKNOWN', 'filament 1 can also print from C3, and Bambu Studio gives it no weight'), ('OK', '')]
    alone, rows = judged([no_weight, dict(blue, grams=500), dict(blue, grams=500, slot=3)], trays)     # with others that have a weight: those are added up, and the worse answer stays
    assert [r['status'] for r in rows] == ['UNKNOWN', 'SHORT', 'SHORT']
    assert rows[1]['note'] == 'filaments 2, 3 share C3 and need 1000 g together: short by 100 g; filament 1 can also print from C3, and Bambu Studio gives it no weight'
    alone, rows = judged([no_weight, dict(no_weight, slot=4), blue], trays)
    assert (rows[2]['status'], rows[2]['note']) == ('UNKNOWN', 'filaments 1, 4 can also print from C3, and Bambu Studio gives them no weight')
    assert rows[0]['note'] == rows[1]['note'] == "Bambu Studio gives no weight for this filament (its profile's density is 0)"   # each says its own

def linked(monkeypatch, reports, tenths=None):
    """read_status on a stand-in for the link to the printer: `reports` are (tenths of a second after the link is up, the
    "print" part of a report), on a clock that only time.sleep moves (tenths: a list of one, to read it by). Returns
    the status read."""
    tenths, heard = tenths if tenths is not None else [0], []
    def link(ip, serial, code, client_id, on_report, on_refused=None):
        heard.append(on_report); told()
        return type('Client', (), {'loop_stop': lambda self: None, 'disconnect': lambda self: None})()
    def told():
        for at, report in reports:
            if at == tenths[0]: heard[0](json.loads(json.dumps(report)))                 # as it comes off the link: a message of its own
    monkeypatch.setattr(fg, 'printer_link', link); monkeypatch.setattr(fg.time, 'sleep', lambda s: (tenths.__setitem__(0, tenths[0] + 1), told()))
    return fg.read_status('printer', 'SERIAL', 'code')

WHOLE = {'gcode_state': 'IDLE', 'ams': {'tray_now': '255', 'ams': [{'id': '0', 'tray': [{'id': '0', 'tray_type': 'PLA', 'tray_color': '0A2989FF', 'remain_g': 640}]}]}}

def test_a_report_still_in_pieces_is_waited_for_until_it_has_its_spools(monkeypatch):
    """A printer sends its report in pieces. With a small piece of "ams" ahead of the whole ({"tray_now": ...}), the
    status was returned after a second as it stood: no spool loaded, yet taken for complete."""
    piece = {'gcode_state': 'IDLE', 'ams': {'tray_now': '255', 'version': 4}}
    assert not fg.has_spools(piece) and not fg.has_spools({'gcode_state': 'IDLE'}) and not fg.has_spools({'ams': None}) and not fg.has_spools({'ams': {'ams': None}})
    assert fg.has_spools(WHOLE) and fg.has_spools({'ams': {'ams': []}})                    # an AMS with nothing in it, or none: said by the printer
    status = linked(monkeypatch, [(0, piece), (15, WHOLE)])
    assert fg.has_spools(status) and [t['label'] for t in fg.trays_of(status)[0]] == ['A1']
    assert not fg.has_spools(linked(monkeypatch, [(0, piece), (40, WHOLE)]))               # not within three seconds: returned as it is, and not taken for whole

def test_a_report_is_read_until_no_piece_has_come_for_half_a_second(monkeypatch):
    """The H2D sends its nozzles and its external holders in pieces of their own. The status was returned a second after
    its first piece, or as soon after that as it had its AMS list: a piece that followed a late list by 0.3 s was left
    out, and with it which nozzle each AMS feeds. It is read until it can be judged and nothing has come for half a
    second: a report that comes whole is not waited for longer, and one that never falls silent for three seconds."""
    head, spools, nozzles = {'gcode_state': 'IDLE'}, {'ams': WHOLE['ams']}, {'device': {'extruder': {'info': [{'id': 0, 'snow': 0xFFFF}, {'id': 1, 'snow': 0xFFFF}]}}}
    clock = [0]; status = linked(monkeypatch, [(0, head), (12, spools), (15, nozzles), (18, {'vir_slot': [{'id': '254'}, {'id': '255'}]})], clock)
    assert fg.has_spools(status) and len(status['device']['extruder']['info']) == 2 and len(status['vir_slot']) == 2 and clock == [23]
    clock = [0]; assert fg.has_spools(linked(monkeypatch, [(0, WHOLE)], clock)) and clock == [5]
    clock = [0]; assert fg.has_spools(linked(monkeypatch, [(n, dict(WHOLE, mc_percent=n)) for n in range(0, 60, 3)], clock)) and clock == [30]
    clock = [0]; assert not fg.has_spools(linked(monkeypatch, [(0, head), (3, nozzles)], clock)) and clock == [30]   # silent, but without its spools: waited for to the end

def two_nozzles(infos=(), external=()):
    """The status of a printer with two nozzles: an AMS for each 'info' word, each with one spool of red PLA, and the
    external holders with these ids. Returns the nozzle of each tray, by label."""
    spool = {'tray_type': 'PLA', 'tray_color': 'C12E1FFF', 'remain_g': 100}
    status = {'device': {'extruder': {'info': [{'id': 0, 'snow': 0xFFFF}, {'id': 1, 'snow': 0xFFFF}]}},
              'ams': {'ams': [{'id': str(i), 'info': info, 'tray': [dict(spool, id='0')]} for i, info in enumerate(infos)]}, 'vir_slot': [dict(spool, id=i) for i in external]}
    return {t['label']: t['nozzle'] for t in fg.trays_of(status)[0]}

def test_the_nozzle_an_ams_feeds_is_read_as_bambu_studio_reads_it():
    """Bambu Studio takes the extruder an AMS is bound to from bits 8-11 of its 'info' word: 0 the main one (right), 1 the
    deputy (left). 0xE there is an AMS behind the Filament Track Switch, which feeds either nozzle; bits 24-27 are then
    the switch inlet, which the guard once took for the nozzle. An AMS that says its nozzle by Bambu Studio's bits
    read as right whatever it fed."""
    assert two_nozzles(['00000103', '00000003']) == {'A1': 'left', 'B1': 'right'}             # bound: 1 the left nozzle, 0 the right
    assert two_nozzles(['51001E03', '50001E03']) == {'A1': None, 'B1': None}                  # 0xE: behind the switch, either nozzle, whatever the top byte
    assert two_nozzles(['50000103', '51000003']) == {'A1': 'left', 'B1': 'right'}             # both there, and at odds: the binding counts
    assert two_nozzles([0x51001E03, None, '', 'no number', ['51001E03']]) == {label: None for label in ('A1', 'B1', 'C1', 'D1', 'E1')}   # not text: not known, and no error

def test_an_external_spool_counts_for_its_own_nozzle_on_a_printer_with_two():
    """The H2D has an external holder for each nozzle: id 254 the left (Ext-L), 255 the right (Ext-R). Both counted for
    either nozzle: 900 g on the left holder made "enough" of a filament the right nozzle prints, which had 20 g."""
    assert two_nozzles(['00000003'], ['254', '255']) == {'A1': 'right', 'Ext': 'left', 'Ext2': 'right'}
    assert two_nozzles(['50001E03'], ['254', '255']) == {'A1': None, 'Ext': None, 'Ext2': None}   # an AMS behind the track switch: Bambu supports no external spool there, and nothing says where one would feed
    assert two_nozzles([], [255, 254, '7']) == {'Ext': 'right', 'Ext2': 'left', 'Ext3': None}  # by its id, not its place; an id that is neither: not known
    trays = [tray('A1', 20, nozzle='right'), tray('Ext', 900, nozzle=two_nozzles([], ['254'])['Ext'])]
    row = fg.assess(fil(300, nozzle='right'), trays, CFG)
    assert row['status'] == 'SHORT' and [t['label'] for t in row['trays']] == ['A1'] and fg.assess(fil(300, nozzle='left'), trays, CFG)['status'] == 'OK'
    one = fg.trays_of({'ams': {'ams': []}, 'vt_tray': {'id': '254', 'tray_type': 'PLA', 'tray_color': 'C12E1FFF'}})
    assert one == ([{'label': 'Ext', 'type': 'PLA', 'fid': '', 'colour': '#C12E1F', 'name': '', 'grams': None, 'weight': None, 'nozzle': None, 'switch': False, 'spool': None}], False)   # one nozzle: no side


def test_auto_refill_and_the_backup_groups_are_read_as_bambu_studio_reads_them():
    """2026-12-16, the owner's H2D: auto refill on, by both bit 10 of home_flag and bit 18 of cfg; bit 25 of fun2 is 0, so
    each extruder's filam_bak lists the backup groups, and neither lists one: no two spools of one filament are loaded.
    A white PLA Basic put in B4 is the twin of C2's: the printer pairs them, bits 7 and 9 of one mask."""
    assert fg.refill_of(H2D_LIVE) == {'on': True, 'groups': []}
    assert fg.refill_of(dict(H2D_LIVE, home_flag=H2D_LIVE['home_flag'] & ~(1 << 10)))['on'] is False
    by_cfg = {k: v for k, v in H2D_LIVE.items() if k != 'home_flag'}
    assert fg.refill_of(by_cfg)['on'] is True and fg.refill_of(dict(by_cfg, cfg=format(int(H2D_LIVE['cfg'], 16) & ~(1 << 18), 'X')))['on'] is False
    assert fg.refill_of(dict(by_cfg, cfg='not hex'))['on'] is None and fg.refill_of({}) == {'on': None, 'groups': None}
    assert fg.refill_of(h2d_live(1 << 7 | 1 << 9, b4=200))['groups'] == [['B4', 'C2']]
    assert fg.refill_of(h2d_live(1 << 40 | 640, 640, b4=200))['groups'] == [['B4', 'C2']]      # bits from 32 on count for nothing, as in Bambu Studio; one group listed twice is one
    both = h2d_live(640, b4=200); both['device']['extruder']['info'][1]['filam_bak'] = [640]
    assert fg.refill_of(both)['groups'] == [['B4', 'C2']]                                            # both extruders list it
    a1_mini = {'home_flag': 863847824, 'filam_bak': [], 'vt_tray': {'id': '254', 'tray_type': ''}}    # read the same day: one nozzle, its groups at the top level
    assert fg.refill_of(a1_mini) == {'on': True, 'groups': []}
    ht = {'filam_bak': [1 << 0 | 1 << 16], 'ams': {'ams': [{'id': '0', 'tray': [{'id': '0', 'tray_type': 'PLA'}]}, {'id': '128', 'tray': [{'id': '0', 'tray_type': 'PLA'}]}]}}
    assert fg.refill_of(ht)['groups'] == [['A1', 'HT-A']]                                            # an AMS HT is bit 16 + its id - 128
    assert fg.refill_of(h2d_live(1 << 24 | 1 << 9, b4=200))['groups'] is None                       # a spool it cannot name (an AMS Lite of mixed trays): the guess

def test_where_the_printer_lists_its_groups_in_refillinfo_they_are_read_in_its_order_and_where_it_does_not_they_are_unknown():
    listed = format(int(H2D_LIVE['fun2'], 16) | 1 << 25, 'X')                                       # bit 25 of fun2: the groups are in RefillInfo
    info = [{'spool': [{'pos': 2 << 8 | 1, 'ext': 0}, {'pos': 1 << 8 | 3, 'ext': 0}]}]               # pos: AMS id * 256 + tray, C2 then B4
    assert fg.refill_of(h2d_live(b4=200, fun2=listed, RefillInfo=info)) == {'on': True, 'groups': [['C2', 'B4']]}
    assert fg.refill_of(h2d_live(b4=200, fun2=listed))['groups'] is None                            # not in this report
    assert fg.refill_of(h2d_live(b4=200, fun2=listed, RefillInfo=[{'spool': [{'pos': 2 << 8 | 1}, {'pos': 40 << 8}]}]))['groups'] is None   # a spool it cannot name
    old = h2d_live()
    for e in old['device']['extruder']['info']: del e['filam_bak']
    assert fg.refill_of(old) == {'on': True, 'groups': None}                                         # firmware that does not report them

PAIR = [tray('B4', 45, '#FFFFFF'), tray('C2', 40, '#FFFFFF')]
PAIRED, NONE = {'on': True, 'groups': [['B4', 'C2']]}, {'on': True, 'groups': []}

def test_two_spools_count_together_only_within_one_of_the_printers_backup_groups():
    """B4 and C2, white PLA Basic, 45 g and 40 g, for 50 g of white with a 30 g reserve. Where the printer pairs them, they
    hold it together, and the lower is picked first. Where it pairs none, they do not: the guard's own match once said
    "AMS auto refill must be on" for spools the AMS never goes on between. Where it does not say, that match is kept,
    and called a guess."""
    white = fil(50, '#FFFFFF')
    row = fg.assess(white, PAIR, CFG, refill=PAIRED)
    assert row['status'] == 'SPLIT' and row['note'] == 'only across these spools: AMS auto refill is on'
    assert row['use'] == {'trays': ['C2', 'B4'], 'why': 'start on C2, the lower spool: the AMS empties it, then goes on to B4'}
    row = fg.assess(white, PAIR, CFG, refill=NONE)
    assert row['status'] == 'SHORT' and row['note'] == 'short by 5 g; AMS auto refill does not go on from B4 to C2 (40 g)' and 'use' not in row
    row = fg.assess(white, PAIR, CFG, refill={'on': True, 'groups': None})
    assert row['status'] == 'SPLIT' and row['note'] == f'only across these spools: AMS auto refill is on; {GUESS}'
    # A third white spool in no group with them, and a white of another product: named, not counted.
    more = PAIR + [tray('A1', 30, '#FFFFFF'), tray('C3', 300, '#FAFAFA', fid='GFA06', name='PLA Silk+')]
    row = fg.assess(white, more, CFG, refill=PAIRED)
    assert row['status'] == 'SPLIT' and row['use']['trays'] == ['C2', 'B4']
    assert row['note'] == 'only across B4 + C2: AMS auto refill is on; AMS auto refill does not go on from B4 + C2 to A1 (30 g); similar colour: C3 PLA Silk+ 300 g'
    row = fg.assess(fil(60, '#FFFFFF'), more, CFG, refill=PAIRED)                                   # 85 g for 60 g and a 30 g reserve
    assert row['status'] == 'TIGHT' and row['use']['trays'] == ['C2', 'B4'] and row['note'] == (
        "tight across two spools, B4 + C2: 25 g to spare, and the AMS's figure can be 30 g out; AMS auto refill is on; "
        "AMS auto refill does not go on from B4 + C2 to A1 (30 g); similar colour: C3 PLA Silk+ 300 g")

def test_with_auto_refill_off_two_spools_are_not_enough():
    """The print would stop when the first spool runs out. Whatever groups the printer lists while it is off, the note
    names the spools that would do it together."""
    for groups in ([['B4', 'C2']], [], None):
        row = fg.assess(fil(50, '#FFFFFF'), PAIR, CFG, refill={'on': False, 'groups': groups})
        assert (row['status'], row['note']) == ('SHORT', 'only across B4 + C2, and AMS auto refill is off: turn it on, or load a fuller spool') and 'use' not in row
    assert fg.assess(fil(40, '#FFFFFF'), PAIR, CFG, refill={'on': False, 'groups': []})['status'] == 'TIGHT'   # one spool holds it: auto refill does not matter

def test_with_auto_refill_off_reach_is_the_fullest_spool_not_the_sum_of_the_pair():
    """#35. reach is what the print gets without a spool changed by hand, and with auto refill off the printer feeds one
    spool and stops when it runs out. It was the sum of the spools it would pair (85 g), which the ignore's "short by"
    (shortfalls) counted as held. The status and the note, which says to turn auto refill on, are as they were."""
    for groups in ([['B4', 'C2']], [], None):
        row = fg.assess(fil(50, '#FFFFFF'), PAIR, CFG, refill={'on': False, 'groups': groups})
        assert (row['reach'], row['best'], row['total']) == (45, 45, 85) and row['status'] == 'SHORT'
        assert row['note'] == 'only across B4 + C2, and AMS auto refill is off: turn it on, or load a fuller spool'
        assert fg.shortfalls({'plate': {}, 'rows': [row]}) == [[2, 'SHORT', 'PLA', '#FFFFFF', None, 50, 5.0, 0.0]]   # 50 g less the fullest spool; the spools together hold it

def test_with_auto_refill_on_or_not_reported_reach_is_still_the_sum_of_the_spools_the_printer_pairs():
    """The guard for #35: only refill off changes what reach is."""
    for refill, status in ((PAIRED, 'SPLIT'), (None, 'SPLIT')):
        row = fg.assess(fil(50, '#FFFFFF'), PAIR, CFG, refill=refill)
        assert (row['reach'], row['best'], row['total'], row['status']) == (85, 45, 85, status)
        assert fg.shortfalls({'plate': {}, 'rows': [row]})[0][6:] == [0.0, 0.0]
    row = fg.assess(fil(50, '#FFFFFF'), PAIR, CFG, refill=NONE)                                   # on, and it pairs none of them
    assert (row['reach'], row['status']) == (45, 'SHORT')
    assert fg.assess(fil(40, '#FFFFFF'), PAIR, CFG, refill={'on': False, 'groups': []})['reach'] == 45   # one spool holds it: the same either way

def test_the_tray_to_pick_is_the_spool_with_the_least_on_it_that_holds_the_print_with_the_reserve():
    """So that near-empty spools get used up and the full ones keep for larger prints. Where none holds the reserve as
    well, the fullest."""
    spools = [tray('A1', 900), tray('A2', 95), tray('A3', 70), tray('A4', 81)]
    row = fg.assess(fil(50), spools, CFG)                                                            # 50 g and a 30 g reserve: A1, A2 and A4 hold it
    assert row['status'] == 'OK' and row['use'] == {'trays': ['A4'], 'why': 'of the 3 spools that hold it with the reserve, the one with the least on it: the fuller ones keep for larger prints'}
    assert fg.assess(fil(50), spools[:1], CFG)['use'] == {'trays': ['A1'], 'why': 'the only spool that holds it with the reserve'}
    row = fg.assess(fil(70), spools[1:], CFG)
    assert row['status'] == 'TIGHT' and row['use'] == {'trays': ['A2'], 'why': 'the fullest spool: it holds the need, not the reserve'}
    for status in ('SHORT', 'MISSING', 'COLOUR', 'UNKNOWN'):
        assert 'use' not in {'SHORT': fg.assess(fil(500), spools[1:], CFG), 'MISSING': fg.assess(fil(50, typ='PETG'), spools, CFG),
                             'COLOUR': fg.assess(fil(50, '#0A2989'), spools, CFG), 'UNKNOWN': fg.assess(fil(50), [tray('A1', None)], CFG)}[status]

WHITE_AND_BLACK = {'printer_model': 'Bambu Lab H2D', 'time': '', 'layers': 50,
                   'filaments': [{'slot': 1, 'type': 'PLA', 'fid': 'GFA00', 'colour': '#FFFFFF', 'name': 'Bambu PLA Basic', 'grams': 400.0, 'nozzle': None},
                                 {'slot': 3, 'type': 'PLA', 'fid': 'GFA00', 'colour': '#000000', 'name': 'Bambu PLA Basic', 'grams': 100.0, 'nozzle': None}]}

def test_the_answer_reads_auto_refill_off_the_printer_and_names_the_trays_to_pick(state, monkeypatch):
    """The owner's H2D with a white PLA Basic of 200 g put in B4 beside C2's 388 g, and a plate that needs 400 g of white
    and 100 g of black. The printer pairs B4 and C2: they hold the white with its 40 g reserve, B4 first; B3 holds the
    black."""
    running(monkeypatch, h2d_live(640, b4=200)); res = fg.evaluate(WHITE_AND_BLACK, CFG, 'Shelf')
    assert (res['printer']['refill'], res['printer']['groups']) == (True, [['B4', 'C2']])
    assert [r['status'] for r in res['rows']] == ['SPLIT', 'OK'] and res['plan'] == [{'slot': 1, 'tray': 'B4'}, {'slot': 3, 'tray': 'B3'}]
    assert [(t['label'], t['grams']) for t in res['spools']][3:6] == [('B4', 200), ('C1', 453), ('C2', 388)]
    assert 'only across these spools: AMS auto refill is on' in fg.report_text(res)
    assert fg.report_text(res).splitlines()[-1] == '  trays to pick: filament 1 B4, then C2; filament 3 B3'
    running(monkeypatch, h2d_live(b4=200)); res = fg.evaluate(WHITE_AND_BLACK, CFG, 'Shelf')       # the printer pairs none of them
    assert res['rows'][0]['status'] == 'SHORT' and res['plan'] == [{'slot': 3, 'tray': 'B3'}]
    assert 'short by 12 g; AMS auto refill does not go on from C2 to B4 (200 g)' in fg.report_text(res)
    off = h2d_live(640, b4=200, home_flag=H2D_LIVE['home_flag'] & ~(1 << 10))
    running(monkeypatch, off); res = fg.evaluate(WHITE_AND_BLACK, CFG, 'Shelf')
    assert res['printer']['refill'] is False and res['rows'][0]['status'] == 'SHORT' and fg.exit_code(res) == 2
    assert 'only across C2 + B4, and AMS auto refill is off: turn it on, or load a fuller spool' in fg.report_text(res)

def test_spools_known_only_by_the_most_they_hold_are_short_as_far_as_the_ams_goes_on_between_them():
    """Two spools of 400 g at most, their amounts out of date: 700 g may be there together, and are not where the AMS does
    not go on from one to the other. With a spool of which nothing is known, nothing is certain."""
    dated = lambda label, **most: dict(tray(label, None), stale=1.0, why='x', **most)
    said = lambda *spools, **refill: (lambda r: (r['status'], r['note']))(fg.assess(fil(700.0), list(spools), CFG, refill=refill or None)); a, b = dated('A1', most=400.0), dated('A2', most=400.0)
    assert said(a, b)[0] == 'UNKNOWN' and said(a, dated('A2', most=200.0))[0] == 'SHORT' and said(a, dated('A2'), on=False, groups=None)[0] == 'UNKNOWN'
    status, note = said(a, b, on=False, groups=None); assert status == 'SHORT' and 'short by at least 300 g: A1 holds at most 400 g, A2 holds at most 400 g' in note
