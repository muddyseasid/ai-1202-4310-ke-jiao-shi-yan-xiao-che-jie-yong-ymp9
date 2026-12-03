from collections import Counter

from .present import render
from ..primitives import Problem, decode, fingerprint, stable


def stored(connection, owner, request):
    item = connection.execute('SELECT * FROM served_requests WHERE owner=? AND request_id=?', (owner,request)).fetchone()
    if item is None:
        return None
    return {'edition':item['edition'],'signal_head':item['signal_head'],
            'question':item['question'],'input_stamp':item['input_stamp'],'result':decode(item['response'])}


def guard(connection, owner, request, message):
    key = fingerprint(message)
    old = stored(connection, owner, request)
    if old and old['input_stamp'] != key:
        raise Problem('REQUEST_ID_CONFLICT','request',409)
    return old,key


def issue(connection, original, owner, stamp, frame, terms, retrieval, policy):
    receipt = render(frame,terms,retrieval,policy)
    response = receipt.summary()
    payload = stable(response)
    if original and payload == stable(original['result']):
        return response
    connection.execute('''INSERT INTO served_requests VALUES (?,?,?,?,?,?,?)
                       ON CONFLICT(owner, request_id) DO UPDATE SET edition=excluded.edition,
                       signal_head=excluded.signal_head, question=excluded.question,response=excluded.response''',
                       (owner,frame.request,stamp,receipt.edition,receipt.signal_head,terms.original,payload))
    return response


def previous(connection, actor, follows):
    if follows is None:
        return None
    line = stored(connection, actor, follows)
    if line is None:
        return None
    return {'edition':line['edition'],'question':line['question']}


def reconcile(connection, capacity=150):
    recent = connection.execute("SELECT response FROM served_requests ORDER BY rowid DESC LIMIT ?",(capacity,))
    receipts = tuple(decode(row[0]) for row in recent)
    reasons = Counter()
    for receipt in receipts:
        counts = receipt['metrics']
        if counts['considered'] != counts['eligible'] + counts['withheld']:
            raise RuntimeError('stored disposition does not reconcile')
        reasons.update(receipt['filters'])
    return {'recent_receipts':len(receipts),'outcomes':dict(Counter(r['status'] for r in receipts)),
            'by_edition':dict(Counter(str(r['edition']) for r in receipts)),
            'observed_signal_head':max((r['signal_head'] for r in receipts),default=0),
            'uncovered':sum(not r['metrics']['query_coverage'] for r in receipts),
            'reason_totals':dict(reasons),'cart_dispatch':inspect_cart_readiness(receipts)}


def inspect_cart_readiness(receipts):
    from collections import defaultdict

    battery_calibrations = defaultdict(list)
    unmeasured, too_short = 0, 0
    for trip in receipts:
        unmeasured += trip['filters'].get('BATTERY_NOT_OBSERVED',0)
        too_short += trip['filters'].get('RANGE_SHORT',0)
        for reservation in trip['rows']:
            specification = reservation['details']
            battery_calibrations[specification['battery_epoch'], specification['source']].append(specification['range_km'])
    ranges = [{'battery_epoch': epoch, 'planning_source': source, 'low_km': min(kilometres),
               'high_km': max(kilometres), 'count': len(kilometres)}
              for (epoch,source),kilometres in sorted(battery_calibrations.items())]
    return {'range_by_calibration': ranges, 'battery_evidence_missing': unmeasured, 'short_range_refusals': too_short,'recalibrated_ranges':battery_floor_changes(receipts)}


def battery_floor_changes(receipts):
    cart_measurements = {}
    for answer in receipts:
        for candidate in answer['rows']:
            result = candidate['details']
            equipment = candidate['key'], result['battery_epoch']
            cart_measurements.setdefault(equipment,{})[answer['edition']] = (result['range_km'],result['source'])
    recalibration = []
    for (cart,epoch), observations in sorted(cart_measurements.items()):
        beginning, end = min(observations), max(observations)
        if beginning == end or observations[beginning] == observations[end]:
            continue
        earliest, earliest_basis = observations[beginning]
        final, final_basis = observations[end]
        recalibration.append({'cart':cart,'battery_epoch':epoch,'basis_before':earliest_basis,
                              'basis_after':final_basis,'delta_km':round(final-earliest,3)})
    return recalibration
