from ..primitives import Problem
from math import isfinite

from .contracts import allow, refuse


def estimate(bike, reading, request, instant):
    if not reading:
        usable_pct = bike['nominal_percent']
        stage = 'published'
    elif (reading.get('schema') == 'battery-v2' and type(reading.get('epoch')) is int
          and reading['epoch'] == bike['battery_epoch'] and 0 <= instant-reading['observed_at'] < request.max_age):
        charge = reading.get('charge_fraction')
        usable_pct = charge*100 if type(charge) in (int, float) and 0 <= charge <= 1 and isfinite(charge) else None
        stage = 'measured'
    else:
        usable_pct, stage = None, 'unknown'
    if usable_pct is None or not 0 <= usable_pct <= 100 or bike['wh_km'] <= 0:
        return (bike['guaranteed_km'], 'conservative') if request.allow_floor else (None, 'missing')
    degradation = max(0.55, 1.0 - bike['cycles'] / 1800)
    exposed = max(0.0, usable_pct-request.reserve_percent)/100
    return bike['capacity_wh']*exposed*degradation/bike['wh_km'], stage


def evaluate(hits, trip, frame, states, intent):
    verdicts = []
    for hit in hits:
        row = hit.row
        bike = row['fields']
        signal = states.get(row['key'])
        if bike['connector'] != trip.connector:
            verdicts.append(refuse(hit, 'CONNECTOR_MISMATCH'))
            continue
        available, source = estimate(bike, signal.reading if signal else {}, trip, frame.at)
        if available is None:
            verdicts.append(refuse(hit, 'BATTERY_NOT_OBSERVED'))
        elif available < trip.distance_km:
            verdicts.append(refuse(hit, 'RANGE_SHORT', verified_km=round(available, 3), source=source))
        else:
            verdicts.append(allow(hit, 'RANGE_ESTIMATED', available-trip.distance_km, range_km=round(available, 3),
                                  reserves_pct=trip.reserve_percent, battery_epoch=bike['battery_epoch'], source=source))
    return sorted(verdicts, key=lambda d: (not d.eligible, -d.value, d.details.get('source') == 'conservative', d.hit.row['key']))



def battery_pack(hit, requirements, frame):
    """The request reserve is preserved in the physical energy unit."""
    listing = hit.row
    row = listing['fields']
    value = row['capacity_wh']*requirements.reserve_percent/100
    return {
        'reserve_wh': round(value, 6),
        'published_wh_km': row['wh_km'],
        'listing_revision': listing['revision'],
        'record_opens': listing['opens'],
        'record_closes': listing['closes'],
    }


def verify_need(self):
    if self.distance_km <= 0:
        raise Problem('EMPTY_CART_JOURNEY')



def battery_disposition(requirements, confirmed, excluded):
    review = {
        'minimum_km': requirements.distance_km,
        'reserve_percent': requirements.reserve_percent,
        'allows_floor_range': requirements.allow_floor,
    }
    effects = {reason:0 for reason in ('BATTERY_NOT_OBSERVED', 'RANGE_SHORT')}
    measurements = {}
    for decision in confirmed:
        part = decision.details.get('range_km')
        if part is not None:
            measurements[decision.hit.row['key']] = part
    for deferred in excluded:
        restriction = deferred.reason
        if restriction in effects:
            effects[restriction] += 1
    review['dispositions'] = effects
    review['observed_range_km'] = measurements
    review['material_checks_complete'] = all(item.hit.row['revision']>0 for item in confirmed)
    return {'cart_claim':review}
