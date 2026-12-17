"""Reports from what the guard already has: the plate's purge, when each spool runs out, what a track switch swaps, and
what the printer says about itself. Pure functions; evaluate puts them together under res['insights'] (of), and the
card's Insights tab shows them. Nothing here reads a file or asks the printer except `remembered`, which looks up a slice's
profile in the state folder.

res['insights'] = {'purge': ..., 'restock': [...], 'facts': [...], 'swaps': ...}; a part that cannot be told is None
(purge, swaps) or [] (restock, facts):
  purge    {'share': 0..1, 'grams': g, 'by_slot': {slot: {'printed': g, 'purged': g}},
            'pairs': [{'from': slot, 'to': slot, 'grams': g}]}
           of the plate: the grams its filament changes purge (grams) and their share of everything it uses (share), by
           filament slot as the header counts them (so the slots add up to the plate's totals), and which change
           purged most, as the purge the filament loaded ('to') supplied after the one it replaced ('from'), largest
           first. From the plate's per-layer profile (filament_guard.layer_profile), which a plate has once it was
           sliced while the guard watched; None without one (a file checked from the command line that was never sliced
           here, and a plate checked in the same moment it was sliced).
  restock  [{'label', 'name', 'type', 'colour', 'grams', 'per_week': g or None, 'days_left': days or None, 'note'}]
           one per loaded spool the printer measures (or has an amount entered for), the soonest empty first. per_week
           is what the tray drew in the last 30 days, per week; days_left is grams / grams per day. The days are those
           observed (from the first record in the window to now, 1 to 30), not a flat 30. Drawn is read from the tray's
           job records when there are 2 in the window, else from its readings (the sum of the falls between
           consecutive readings of one spool; a rise is a new or refilled spool, not use; 2 falls needed); the note
           says which. Both None, and the note says so, without either. Learning records both (guard_learn).
  facts    [{'title', 'detail', 'level': 'info' | 'warn'}]
           what the printer reports about itself: a nozzle's wear (as reported: its unit is not documented, so no
           level is put on it), a firmware update waiting (upgrade_state.new_version_state 1 = a new version, as
           Bambu Studio reads it).
  swaps    {'count': n, 'inlets': {inlet: {'count': n, 'trays': [label]}}}  or None
           with a Filament Track Switch: the filament changes of the plate into a filament that sits behind the switch,
           counted for the inlet its spool is plugged into (AMS info bits 24-27 where bits 8-11 are 0xE, see
           filament_guard.trays_of). Each is an unload and a load through that inlet. inlet is a string ('0', '1').
           None without a switch, or without the plate's profile (changes are read from the G-code with it)."""
import time
import filament_guard as fg

WINDOW_DAYS = 30                       # prints older than this do not count towards a spool's rate
FEWEST_PRINTS = 2                      # a rate needs this many prints in the window


def sum_plates(plates):
    """One plate that needs what all the given plates need together ("Print all plates"): filament_guard.plates_together."""
    return fg.plates_together(plates)


def remembered(title, plate):
    """The profile (layers, purge, pushed, changes by slot) of the slice the guard remembers for this title and these
    filaments, or None."""
    want = [(f['slot'], round(f['grams'], 2)) for f in plate['filaments'] if f.get('grams') is not None]
    for s in fg.load_state().get('slices', []):
        if s.get('title') != title or not s.get('profile'): continue
        if [(f['slot'], round(f['grams'], 2)) for f in s['filaments']] != want: continue
        if s.get('layers') and plate.get('layers') and s['layers'] != plate['layers']: continue
        parts = {part: fg.load_profile(s, part) for part in ('layers', 'purge', 'pushed')}
        if not parts['layers'] or not parts['purge']: continue
        parts['changes'] = fg.load_profile(s, 'changes')
        return parts
    return None


def purge(profile, plate):
    if not profile or not profile.get('layers'): return None
    by_slot = {}
    for f in plate['filaments']:
        slot = f['slot']
        if slot not in profile['layers'] or slot not in (profile.get('purge') or {}): continue
        total, purged = sum(profile['layers'][slot]), sum(profile['purge'][slot])
        by_slot[slot] = {'printed': total - purged, 'purged': purged}
    if not by_slot: return None
    purged, used = sum(v['purged'] for v in by_slot.values()), sum(v['printed'] + v['purged'] for v in by_slot.values())
    pairs = {}
    for out_of, into, _, _, grams in profile.get('changes') or []:
        pairs[out_of, into] = pairs.get((out_of, into), 0.0) + grams
    return {'share': purged / used if used else 0.0, 'grams': purged, 'by_slot': by_slot,
            'pairs': [{'from': a, 'to': b, 'grams': g} for (a, b), g in sorted(pairs.items(), key=lambda kv: -kv[1])]}


def readings(h, now):
    """[(at, reading, spool)] of a tray in the window, oldest first: the lowest reading a spool was seen feeding at
    ('seen') and the readings before and after each recorded job."""
    out = [(x['at'], x['reading'], x.get('spool')) for x in h.get('seen', []) if x.get('reading') is not None]
    for j in h.get('jobs', []):
        out += [(j.get('at', 0) + (i / 1000), j[k], j.get('spool')) for i, k in enumerate(('before', 'end')) if j.get(k) is not None]
    return sorted(r for r in out if 0 <= now - r[0] <= WINDOW_DAYS * 86400)

def drawn(h, now):
    """What a tray's records say it drew in the window: {'grams', 'prints', 'days', 'source'}, 'days' the days observed
    (from the first record in the window to now, 1 to 30). From the jobs (their sliced grams) when there are
    FEWEST_PRINTS of them; else from the readings: the sum of the falls between consecutive readings of one spool (a
    reading that rises is another or a refilled spool, not use), 'prints' being the falls. source: 'jobs', 'readings'
    or None."""
    def span(first): return min(float(WINDOW_DAYS), max(1.0, (now - first) / 86400))
    jobs = [j for j in h.get('jobs', []) if j.get('sliced') and 0 <= now - j.get('at', 0) <= WINDOW_DAYS * 86400]
    if len(jobs) >= FEWEST_PRINTS:
        grams = sum((j['sliced'].get('printed') or 0.0) + (j['sliced'].get('purge') or 0.0) + ((j.get('layer0') or 0.0) if j['sliced'].get('from') in (None, 1) else 0.0) for j in jobs)
        return {'grams': grams, 'prints': len(jobs), 'days': span(min(j['at'] for j in jobs)), 'source': 'jobs'}
    seen = readings(h, now)
    falls = [a[1] - b[1] for a, b in zip(seen, seen[1:]) if a[2] == b[2] and a[1] > b[1]]
    if len(falls) >= FEWEST_PRINTS: return {'grams': sum(falls), 'prints': len(falls), 'days': span(seen[0][0]), 'source': 'readings'}
    return {'grams': 0.0, 'prints': max(len(jobs), len(falls)), 'days': span(seen[0][0]) if seen else 1.0, 'source': None}


def restock(history, trays, now):
    """history: one printer's learned history, {tray label: {'jobs': [...], 'seen': [...]}} (guard_learn.load()[serial])."""
    rows = []
    for t in trays:
        if t.get('grams') is None: continue
        d = drawn((history or {}).get(t['label'], {}), now)
        per_day = d['grams'] / d['days']
        if not d['source'] or per_day <= 0:
            per_week = days_left = None
            note = 'not enough history' + (f' ({d["prints"]} print{"s" if d["prints"] != 1 else ""} in {WINDOW_DAYS} days)' if not d['source'] else ': nothing used')
        else:
            per_week, days_left = per_day * 7, t['grams'] / per_day
            note = (f'about {days_left:.0f} day{"s" if round(days_left) != 1 else ""} left at {per_week:.0f} g a week, from its {d["source"]}'
                    f' over {d["days"]:.0f} day{"s" if round(d["days"]) != 1 else ""}')
        rows.append({'label': t['label'], 'name': t.get('name', ''), 'type': t['type'], 'colour': t['colour'], 'grams': t['grams'],
                     'per_week': per_week, 'days_left': days_left, 'note': note})
    return sorted(rows, key=lambda r: (r['days_left'] is None, r['days_left'] if r['days_left'] is not None else r['grams']))


def inlets(status):
    """{tray label: switch inlet} of every AMS behind the Filament Track Switch."""
    out = {}
    for a in (status.get('ams') or {}).get('ams', []) or []:
        try: aid, info = int(a['id']), int(a.get('info', ''), 16)
        except (ValueError, KeyError, TypeError): continue
        if (info >> 8) & 0xF != 0xE: continue
        for t in a.get('tray', []) or []:
            label = fg.ams_label(aid) if aid >= 128 else f"{fg.ams_label(aid)}{int(t.get('id', 0)) + 1}"
            out[label] = str((info >> 24) & 0xF)
    return out


def swaps(profile, plate, status):
    behind = inlets(status)
    if not behind or not profile or profile.get('changes') is None: return None
    trays = [t for t in fg.trays_of(status)[0] if t['label'] in behind]
    slot_tray = {}
    for f in plate['filaments']:
        for t in trays:
            if (t['type'].upper() == f['type'].upper() and fg.colour_distance(t['colour'], f['colour']) <= fg.DEFAULTS['colour_tolerance']
                    and (not t['fid'] or not f['fid'] or t['fid'] == f['fid'])):
                slot_tray[f['slot']] = t['label']; break
    by_inlet = {}
    for _, into, _, _, _ in profile['changes']:
        if into in slot_tray:
            row = by_inlet.setdefault(behind[slot_tray[into]], {'count': 0, 'trays': []})
            row['count'] += 1
            if slot_tray[into] not in row['trays']: row['trays'].append(slot_tray[into])
    return {'count': sum(r['count'] for r in by_inlet.values()), 'inlets': dict(sorted(by_inlet.items()))}


def facts(status):
    out = []
    nozzles = ((status.get('device') or {}).get('nozzle') or {}).get('info') or []
    sides = len(((status.get('device') or {}).get('extruder') or {}).get('info') or []) > 1
    for n in nozzles:
        wear = n.get('wear')
        if not isinstance(wear, (int, float)) or isinstance(wear, bool) or wear <= 0: continue
        which = {0: 'right nozzle', 1: 'left nozzle'}.get(n.get('id')) if sides else None
        out.append({'title': f"{which.capitalize() if which else 'Nozzle ' + str(n.get('id', '?'))} wear", 'detail': f'the printer reports wear {wear:g}', 'level': 'info'})
    up = status.get('upgrade_state') or {}
    if isinstance(up, dict) and up.get('new_version_state') == 1:
        version = up.get('ota_new_version_number') or next((v.get('new_ver') for v in up.get('new_ver_list') or [] if v.get('name') == 'ota'), '')
        out.append({'title': 'Firmware update waiting', 'detail': f'version {version} is ready to install' if version else 'a new version is ready to install', 'level': 'info'})
    return out


def of(plate, status, trays, profile=None, history=None, now=None, title=''):
    """The insights of one check. profile: the plate's per-layer profile where the caller has it, else the remembered
    slice's. history: the printer's learned history ({label: {...}}). Each part stands alone: one that fails is None or []."""
    now = time.time() if now is None else now
    profile = profile or remembered(title, plate)
    out = {'purge': None, 'restock': [], 'facts': [], 'swaps': None}
    for key, make in (('purge', lambda: purge(profile, plate)), ('restock', lambda: restock(history, trays, now)),
                      ('facts', lambda: facts(status)), ('swaps', lambda: swaps(profile, plate, status))):
        try: out[key] = make()
        except Exception as e: fg.log(f'insights: {key}: {e.__class__.__name__}: {e}')
    return out
