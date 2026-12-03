from collections import defaultdict
from decimal import Decimal
from ..primitives import Problem


def apply_changes(previous, incoming):
    latest_rows = dict(previous.rows)
    removed = previous.tombstones.copy()
    audiences = previous.scoped.copy()
    compatibility = {identifier:max(row['revision'],removed.get(identifier,0)) for identifier,row in latest_rows.items()}
    compatibility.update({identifier:version for identifier,version in removed.items() if identifier not in compatibility})
    accepted, skipped = set(), set()
    for addition in incoming:
        ident = addition['key']
        old = compatibility.get(ident,0)
        rev = addition['revision']
        if rev == old:
            if not (latest_rows.get(ident) == addition or (addition['withdraw'] and removed.get(ident) == rev)):
                raise Problem('EDITION_RECORD_CONFLICT',ident,409)
            skipped.add(ident)
            continue
        if rev < old:
            raise Problem('STALE_SOURCE_REVISION',ident,409)
        accepted.add(ident)
        if addition['withdraw']:
            removed[ident] = rev
            latest_rows.pop(ident,None)
            audiences.pop(ident,None)
        else:
            latest_rows[ident] = addition
            audiences[ident] = list(addition['audience'])
    return latest_rows,removed,audiences,sorted(accepted),sorted(skipped)


def recover_rows(active, archive):
    precedence = sorted(archive.rows.values(),key=lambda entry:(entry['revision'],entry['key']))
    view = {}
    for entry in precedence:
        ref = entry['key']
        if entry['revision'] <= active.tombstones.get(ref,0):
            continue
        values = entry['audience']
        latest = active.scoped.get(ref,values)
        intersection = set(values).intersection(latest)
        if 'all' in values:
            intersection.update(latest)
        if 'all' in latest:
            intersection.update(values)
        view[ref] = dict(entry,audience=sorted(intersection))
    return view,active.tombstones.copy(),active.scoped.copy()


def charger_range(metadata):
    efficiency = Decimal(str(metadata['wh_km']))
    stored = Decimal(str(metadata['capacity_wh']))*Decimal(str(metadata['nominal_percent']))/100
    if efficiency <= 0 or stored <= 0:
        return None
    return round(float(stored/efficiency), 3)


def summarize_change(before, after):
    plugs, migrations = defaultdict(dict), []
    suspect = []
    for cart_id, registration in sorted(after.items()):
        battery = registration['fields']
        claimed = charger_range(battery)
        if claimed is None or claimed < battery['guaranteed_km']:
            suspect.append({'identifier': cart_id, 'rated_km': claimed, 'floor_km': battery['guaranteed_km']})
        plugs[battery['connector']].setdefault(battery['battery_epoch'], []).append(cart_id)
        if cart_id not in before:
            continue
        previous = before[cart_id]['fields']
        compatible = (previous['battery_epoch'], previous['connector']) == (battery['battery_epoch'], battery['connector'])
        if not compatible:
            migrations.append({'cart': cart_id, 'resync_required': True, 'previous_epoch': previous['battery_epoch'],
                               'target_epoch': battery['battery_epoch'], 'dock_connector': battery['connector']})
    review = [{'connector': hardware, 'calibration_groups': [{'epoch': v, 'carts': ids} for v, ids in sorted(variants.items())]}
              for hardware, variants in sorted(plugs.items())]
    return {'charger_coverage': review, 'stale_calibrations': migrations, 'inconsistent_floor_range': suspect}
