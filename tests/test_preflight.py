"""Pre-flight findings (guard_preflight): damp filament, nozzle, temperature, abrasives and printer errors, from the owner's H2D's status."""
import filament_guard as fg
import guard_preflight as gp
from helpers import CFG, gcode, running

# The H2D as it reported on 2026-12-16: AMS B at 39 % (level 2) with PETG in B2, two 0.4 mm HH05 nozzles, three HMS entries.
H2D = {'gcode_state': 'IDLE', 'device': {'nozzle': {'info': [{'diameter': 0.4, 'type': 'HH05', 'wear': 0.0, 'id': 0}, {'diameter': 0.4, 'type': 'HH05', 'wear': 0.0, 'id': 1}]},
                                         'extruder': {'info': [{'id': 0}, {'id': 1}]}},
       'ams': {'ams': [{'id': '1', 'humidity': '2', 'humidity_raw': '39', 'temp': '23.2', 'info': '01000103',
                        'tray': [{'id': '1', 'tray_type': 'PETG', 'tray_color': '101010FF', 'tray_info_idx': 'GFG00', 'remain_g': 500, 'tray_weight': '1000',
                                  'drying_temp': '65', 'drying_time': '8', 'nozzle_temp_min': '230', 'nozzle_temp_max': '260'}]}]},
       'hms': [{'attr': 83952640, 'code': 196610}, {'attr': 83952640, 'code': 196612}, {'attr': 83886592, 'code': 196618}]}
PETG = {'printer_model': 'Bambu Lab H2D', 'time': '', 'layers': 10, 'nozzle_diameters': [0.4, 0.4],
        'filaments': [{'slot': 1, 'type': 'PETG', 'fid': 'GFG00', 'colour': '#101010', 'name': 'Bambu PETG Basic', 'grams': 40.0, 'nozzle': None, 'temp': 255}]}

def check(status=H2D, plate=PETG, **more):
    return gp.check(status, plate, fg.trays_of(status)[0], more or None)

def of(findings, kind): return [f for f in findings if f['kind'] == kind]

def test_damp_petg_names_the_spools_own_drying_setting():
    [f] = of(check(), 'humidity')
    assert (f['level'], f['tray'], f['link']) == ('warn', 'B2', None) and '39 %' in f['title'] and '65 °C for 8 h' in f['detail']
    assert of(check(H2D, dict(PETG, filaments=[dict(PETG['filaments'][0], type='PLA')])), 'humidity') == []      # PLA is not moisture-sensitive
    dry = dict(H2D, ams={'ams': [dict(H2D['ams']['ams'][0], humidity_raw='12', humidity='4')]})
    assert of(check(dry), 'humidity') == []
    level_only = dict(H2D, ams={'ams': [dict(H2D['ams']['ams'][0], humidity_raw='-1', humidity='1')]})
    assert 'level 1 of 5' in of(check(level_only), 'humidity')[0]['title']

def test_the_nozzle_is_compared_per_side_and_a_matching_one_says_nothing():
    assert of(check(), 'nozzle') == []
    one_side = dict(PETG, nozzle_diameters=[0.6, 0.4], filaments=[dict(PETG['filaments'][0], nozzle='left')])
    [f] = of(check(plate=one_side), 'nozzle')
    assert f['level'] == 'danger' and f['title'] == 'The slice is for a 0.6 mm nozzle, the left nozzle is 0.4 mm'
    assert len(of(check(plate=dict(PETG, nozzle_diameters=[0.6, 0.6])), 'nozzle')) == 2
    on_rack = dict(H2D, device={'nozzle': {'info': [{'diameter': 0.4, 'type': 'HH05', 'id': 0}, {'diameter': 0.6, 'type': 'HS00', 'id': 0x11}]}})
    assert of(check(on_rack, dict(PETG, nozzle_diameters=[0.4])), 'nozzle') == []                              # a nozzle on the rack is not fitted

def test_carbon_fibre_on_a_nozzle_that_is_not_hardened_is_danger():
    cf = dict(PETG, filaments=[dict(PETG['filaments'][0], type='PETG-CF')])
    assert of(check(plate=cf), 'abrasive') == []                                                              # HH05 is tungsten carbide
    soft = dict(H2D, device={'nozzle': {'info': [{'diameter': 0.4, 'type': 'HS00', 'id': 0}, {'diameter': 0.4, 'type': 'HH05', 'id': 1}]}})
    [f] = of(check(soft, dict(cf, filaments=[dict(cf['filaments'][0], nozzle='right')])), 'abrasive')
    assert f['level'] == 'danger' and 'right nozzle' in f['title']
    assert of(check(soft, dict(cf, filaments=[dict(cf['filaments'][0], nozzle='left')])), 'abrasive') == []   # the hardened side prints it
    assert of(check(dict(soft, device={'nozzle': {'info': [{'diameter': 0.4, 'type': 'N/A', 'id': 0}]}}), cf), 'abrasive') == []    # an unreadable type is no evidence

def test_a_temperature_outside_the_spools_range_is_a_warning():
    assert of(check(), 'temperature') == []
    [f] = of(check(plate=dict(PETG, filaments=[dict(PETG['filaments'][0], temp=280)])), 'temperature')
    assert f['tray'] == 'B2' and '280 °C' in f['title'] and '230-260' in f['title']

def test_hms_errors_carry_bambus_code_and_link_and_the_ams_comes_first():
    found = of(check(), 'hms')
    assert [f['title'] for f in found] == ['Mainboard error 0501-0400-0003-0002', 'Mainboard error 0501-0400-0003-0004', 'Mainboard error 0500-0200-0003-000A']
    assert found[0]['link'] == 'https://e.bambulab.com/index.php?e=0501040000030002&s=device_hms&lang=en' and found[0]['level'] == 'warn'
    ams = dict(H2D, hms=H2D['hms'] + [{'attr': 0x07010100, 'code': 0x00020001}])
    assert check(ams)[0]['title'].startswith('AMS error 0701-0100-0002-0001') and check(ams)[0]['level'] == 'danger'

def test_a_quiet_printer_has_no_finding():
    quiet = dict(H2D, hms=[], ams={'ams': [dict(H2D['ams']['ams'][0], humidity_raw='15', humidity='4')]})
    assert check(quiet) == []

def test_findings_have_the_contracts_shape():
    for f in check():
        assert set(f) == {'kind', 'level', 'title', 'detail', 'tray', 'link'} and f['level'] in ('danger', 'warn', 'info')

def test_the_slice_gives_its_temperatures_and_nozzles():
    plate = fg.parse_plate(gcode(nozzles='0.4,0.6', fmap='1,1,2', settings=('; nozzle_temperature = 220,250,230', '; nozzle_type = hardened_steel,stainless_steel')))
    assert [f['temp'] for f in plate['filaments']] == [220, 230] and plate['nozzle_diameters'] == [0.4, 0.6] and plate['nozzle_types'] == ['hardened_steel', 'stainless_steel']
    assert fg.parse_plate(gcode())['filaments'][0]['temp'] is None

def test_the_answer_and_its_text_carry_the_findings(state, monkeypatch):
    running(monkeypatch, H2D); res = fg.evaluate(PETG, CFG, 'Shoe rack')
    assert any(f['kind'] == 'humidity' and f['tray'] == 'B2' for f in res['preflight'])
    text = fg.report_text(res)
    assert 'WARN   B2 PETG: the AMS reads 39 % humidity' in text and 'Mainboard error 0501-0400-0003-0002' in text
