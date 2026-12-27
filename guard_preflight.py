"""Pre-flight findings: what the printer already reports that a print can fail on, besides "is there enough".

check(status, plate, trays) -> [{'kind', 'level', 'title', 'detail', 'tray', 'link'}], from the printer's status, the
sliced plate (filament_guard.parse_plate) and the loaded spools (filament_guard.trays_of). Pure: nothing is sent to the
printer, and nothing is started (no drying cycle, ever). No finding where nothing is wrong or where the status does not
say: an unreadable field is no evidence.
  kind   'humidity' | 'nozzle' | 'temperature' | 'abrasive' | 'hms'
  level  'danger' (the print will fail or damage something) | 'warn' | 'info'
Decoded as Bambu Studio 02.x does (src/slic3r/GUI/DeviceCore):
  AMS humidity   DevFilaSystem.cpp: 'humidity' is a level 1-5, larger = drier; 'humidity_raw' a percentage, only where the
                 AMS has a sensor for one (absent or negative = none)
  nozzles        DevNozzleSystem.cpp ParseV2_0 / s_parse_nozzle_type: device.nozzle.info[]: the low nibble of id is the
                 nozzle (0 = right/main, 1 = left), the next nibble 1 = a nozzle on the rack; type "H<flow><kind>", kind 00
                 stainless, 01 hardened, 05 tungsten carbide ("HH05"), or a name (hardened_steel, stainless_steel ...)
  HMS            DevHMS.cpp / HMS.cpp: attr = module<<24 | number<<16 | part<<8 | reserved, code = level<<16 | message;
                 the long code is "%02X%02X%02X%02X00%02X%04X", the wiki page https://e.bambulab.com/index.php?e=<code>&s=device_hms"""
import re
import filament_guard as fg

HMS_HOST = 'https://e.bambulab.com'
HMS_MODULES = {0x03: 'motion controller', 0x05: 'mainboard', 0x07: 'AMS', 0x08: 'toolhead', 0x0C: 'camera'}
AMS_MODULE = 0x07
HMS_LEVELS = {1: ('danger', 'fatal'), 2: ('danger', 'serious'), 3: ('warn', 'common'), 4: ('info', 'info')}
RANK = {'danger': 0, 'warn': 1, 'info': 2}
WET = re.compile(r'^(PA\w*|PET\w*|PC\w*|TPU|TPE|PVA|BVOH|PPS\w*|PPA\w*|PEI|PEEK)$')          # moisture-sensitive: nylons, polyesters, polycarbonate, TPU, PVA ...
ABRASIVE = re.compile(r'(^|[-_ ])(CF|GF|CFRP|GFRP)($|[-_ ])')                                  # carbon or glass fibre
HARDENED = {'01', '05', 'hardened_steel', 'tungsten_carbide'}
SOFT = {'00', 'stainless_steel', 'brass', 'E3D'}


def wet(kind):
    return bool(WET.match(str(kind).upper().split('-')[0]))

def abrasive(kind):
    return bool(ABRASIVE.search(str(kind).upper()))

def number(value):
    try: return float(value)
    except (TypeError, ValueError): return None

def finding(kind, level, title, detail, tray=None, link=None):
    return {'kind': kind, 'level': level, 'title': title, 'detail': detail, 'tray': tray, 'link': link}

def mm(x):
    return f'{x:g} mm'


def candidates(fil, trays, cfg):
    """The loaded spools this filament could be printed from: its material, reachable by its nozzle, of its colour where
    one is (as fg.assess matches)."""
    same = [t for t in trays if t['type'].upper() == fil['type'].upper() and (not fil.get('nozzle') or t.get('nozzle') in (None, fil['nozzle']))]
    near = [t for t in same if fg.colour_distance(t['colour'], fil['colour']) <= cfg['colour_tolerance']]
    return near or same

def ams_trays(status):
    """{label: (the AMS's dict, the tray's dict)} as fg.trays_of labels them."""
    out = {}
    for a in (status.get('ams') or {}).get('ams') or []:
        try: aid = int(a.get('id', 0))
        except (TypeError, ValueError): continue
        for t in a.get('tray') or []:
            try: label = fg.ams_label(aid) if aid >= 128 else f"{fg.ams_label(aid)}{int(t.get('id', 0)) + 1}"
            except (TypeError, ValueError): continue
            out[label] = (a, t)
    return out


# ---------------------------------------------------------------- damp filament

def air(status):
    """{tray label: {'humidity': 'as the AMS gives it' or None, 'drying': {'temp', 'hours'} or None}} for the card's Spools tab."""
    out = {}
    for label, (a, spool) in ams_trays(status).items():
        pct, level, temp, hours = number(a.get('humidity_raw')), number(a.get('humidity')), number(spool.get('drying_temp')), number(spool.get('drying_time'))
        said = f'{pct:g} %' if pct is not None and pct >= 0 else f'level {level:g} of 5' if level is not None and 1 <= level <= 5 else None
        out[label] = {'humidity': said, 'drying': {'temp': temp, 'hours': hours} if temp and hours else None}
    return out

def humidity(status, wanted, cfg):
    """A warning for each of the wanted spools (labels) that sits in an AMS above the humidity threshold."""
    out, have = [], ams_trays(status)
    for t in wanted:
        a, spool = have.get(t['label'], (None, None))
        if a is None or not wet(t['type']): continue
        pct, level = number(a.get('humidity_raw')), number(a.get('humidity'))
        if pct is not None and pct >= 0:
            if pct < cfg['humidity_warn_pct']: continue
            said = f'{pct:g} % humidity'
        elif level is not None and 1 <= level <= 5:
            if level > cfg['humidity_warn_level']: continue
            said = f'humidity level {level:g} of 5 (5 is driest)'
        else: continue
        temp, hours = number(spool.get('drying_temp')), number(spool.get('drying_time'))
        how = (f" The spool's own drying setting is {temp:g} °C" + (f' for {hours:g} h' if hours else '') + '.') if temp else ''
        out.append(finding('humidity', 'warn', f"{t['label']} {t['type']}: the AMS reads {said}",
                           f"{t['type']} takes up moisture, which shows as stringing, bubbles and weak parts. Dry it first.{how} The guard does not start drying.", t['label']))
    return out


# ---------------------------------------------------------------- the nozzles fitted

def nozzle_kind(code):
    """True hardened, False not, None unknown, for a type as the printer writes it."""
    code = str(code or '')
    if code in HARDENED: return True
    if code in SOFT: return False
    if len(code) >= 4 and code[0] == 'H':
        if code[2:4] in HARDENED: return True
        if code[2:4] in SOFT: return False
    return None

def fitted(status):
    """{'left'|'right'|None: {'diameter': mm or None, 'hardened': bool or None}} for the nozzles on the printer (None = its
    only nozzle). Rack nozzles are not fitted."""
    info = ((status.get('device') or {}).get('nozzle') or {}).get('info')
    out = {}
    if isinstance(info, list) and info:
        mine = [n for n in info if isinstance(n, dict) and isinstance(n.get('id'), int) and (n['id'] >> 4) & 0xF != 1]
        for n in mine:
            side = None if len(mine) == 1 else 'right' if n['id'] & 0xF == 0 else 'left'
            d = number(n.get('diameter'))
            out[side] = {'diameter': d if d else None, 'hardened': nozzle_kind(n.get('type'))}
    elif status.get('nozzle_diameter') or status.get('nozzle_type'):       # a printer with the one nozzle and the older report
        d = number(status.get('nozzle_diameter'))
        out[None] = {'diameter': d if d else None, 'hardened': nozzle_kind(status.get('nozzle_type'))}
    return out

def sides_of(fil, nozzles):
    """The fitted nozzles this filament prints on."""
    if fil.get('nozzle') in nozzles: return [fil['nozzle']]
    return list(nozzles) if fil.get('nozzle') is None else []

def nozzle_name(side):
    return f'the {side} nozzle' if side else 'the nozzle'

def nozzle(status, plate, cfg):
    """Danger where the slice was made for another diameter than the nozzle that prints it."""
    nozzles, wanted, out = fitted(status), plate.get('nozzle_diameters') or [], []
    if not nozzles or not wanted: return out
    used = {s for f in plate['filaments'] for s in sides_of(f, nozzles)} or set(nozzles)
    for side in sorted(used, key=str):
        d = (nozzles[side] or {}).get('diameter')
        want = wanted[0] if len(wanted) == 1 else wanted[0 if side == 'left' else 1] if side and len(wanted) == 2 else None
        if not d or want is None or abs(d - want) < 0.005: continue
        out.append(finding('nozzle', 'danger', f'The slice is for a {mm(want)} nozzle, {nozzle_name(side)} is {mm(d)}',
                           'The flow and layer heights are wrong for this nozzle. Slice again for it, or change the nozzle in Bambu Studio.'))
    return out

def abrasives(status, plate):
    """Danger for carbon or glass fibre filament on a nozzle that is not hardened."""
    nozzles, out = fitted(status), []
    for f in plate['filaments']:
        if not abrasive(f['type']): continue
        soft = [s for s in sides_of(f, nozzles) if nozzles[s]['hardened'] is False]
        if soft:
            out.append(finding('abrasive', 'danger', f"{f['type']} wears {' and '.join(nozzle_name(s) for s in soft)}",
                               f"{f['type']} is abrasive and the nozzle is not hardened. Fit a hardened steel nozzle, or leave this filament out."))
    return out


# ---------------------------------------------------------------- the temperature

def temperature(status, plate, trays, cfg):
    """A warning where the slice's nozzle temperature is outside the range the spool's tag gives."""
    out, have = [], ams_trays(status)
    for f in plate['filaments']:
        temp = number(f.get('temp'))
        if not temp: continue
        for t in candidates(f, trays, cfg):
            low, high = (number(have[t['label']][1].get(k)) if t['label'] in have else None for k in ('nozzle_temp_min', 'nozzle_temp_max'))
            if not low or not high or low <= temp <= high: continue
            out.append(finding('temperature', 'warn', f"{t['label']} {t['type']}: the slice prints at {temp:g} °C, the spool is rated {low:g}-{high:g} °C",
                               'Too hot burns the filament and too cold under-extrudes it. Change the temperature in the slice or print from another spool.', t['label']))
    return out


# ---------------------------------------------------------------- errors

def hms(status):
    """The printer's active HMS entries, with Bambu's wiki link; those of the AMS first."""
    out, seen = [], set()
    for item in status.get('hms') or []:
        try: attr, code = int(item['attr']), int(item['code'])
        except (KeyError, TypeError, ValueError): continue
        if not code or (attr, code) in seen: continue
        seen.add((attr, code))
        module, level = (attr >> 24) & 0xFF, code >> 16
        long = '%02X%02X%02X%02X00%02X%04X' % (module, (attr >> 16) & 0xFF, (attr >> 8) & 0xFF, attr & 0xFF, level, code & 0xFFFF)
        short = '-'.join(long[i:i + 4] for i in range(0, 16, 4))
        mark, word = HMS_LEVELS.get(level, ('info', 'unrated'))
        part = HMS_MODULES.get(module, f'module {module:02X}')
        out.append((module != AMS_MODULE, finding('hms', mark, f"{part[0].upper() + part[1:] if part != 'AMS' else part} error {short}", f"The printer reports a {word} error. Bambu's wiki says what it means and what to do.",
                                                  link=f'{HMS_HOST}/index.php?e={long}&s=device_hms&lang=en')))
    return [f for _, f in sorted(out, key=lambda x: (x[0], RANK[x[1]['level']]))]


def check(status, plate, trays, cfg=None):
    """The findings, the printer's AMS and feed errors first, then by level."""
    cfg = dict(fg.DEFAULTS, **(cfg or {}))
    wanted = {}
    for f in plate['filaments']:
        for t in candidates(f, trays, cfg): wanted[t['label']] = t
    errors = hms(status)
    ams_first = [f for f in errors if f['title'].startswith('AMS')]
    rest = nozzle(status, plate, cfg) + abrasives(status, plate) + temperature(status, plate, trays, cfg) + humidity(status, list(wanted.values()), cfg) + [f for f in errors if f not in ams_first]
    return ams_first + sorted(rest, key=lambda f: RANK[f['level']])
