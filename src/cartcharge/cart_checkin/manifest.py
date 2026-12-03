from collections import defaultdict

from .contracts import Listing
from ..primitives import Problem, fingerprint, integer, key, real, text, vector, words


from dataclasses import dataclass

@dataclass(frozen=True)
class CartCheckinAttributes:
    capacity_wh: float
    nominal_percent: float
    cycles: int
    wh_km: float
    connector: str
    guaranteed_km: float
    battery_epoch: int

    @classmethod
    def read(cls, attributes):
        unknown = sorted(set(attributes) - {'capacity_wh', 'nominal_percent', 'cycles', 'wh_km', 'connector', 'guaranteed_km', 'battery_epoch'})
        if unknown:
            raise Problem('UNRECOGNIZED_ATTRIBUTE', unknown[0])
        if 'capacity_wh' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'capacity_wh')
        capacity_wh = real(attributes['capacity_wh'], 'capacity_wh', 0, 5000)
        if 'nominal_percent' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'nominal_percent')
        nominal_percent = real(attributes['nominal_percent'], 'nominal_percent', 0, 100)
        if 'cycles' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'cycles')
        cycles = integer(attributes['cycles'], 'cycles', 0, 20000)
        if 'wh_km' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'wh_km')
        wh_km = real(attributes['wh_km'], 'wh_km', 0, 2500)
        if 'connector' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'connector')
        connector = text(attributes['connector'], 'connector', 96)
        if connector not in ('mag', 'plug', 'dock'):
            raise Problem('ATTRIBUTE_OUT_OF_DOMAIN', 'connector')
        if 'guaranteed_km' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'guaranteed_km')
        guaranteed_km = real(attributes['guaranteed_km'], 'guaranteed_km', 0, 200)
        if 'battery_epoch' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'battery_epoch')
        battery_epoch = integer(attributes['battery_epoch'], 'battery_epoch')
        return cls(
            capacity_wh=capacity_wh,
            nominal_percent=nominal_percent,
            cycles=cycles,
            wh_km=wh_km,
            connector=connector,
            guaranteed_km=guaranteed_km,
            battery_epoch=battery_epoch,
        )

    def export(self):
        return {
            'capacity_wh': self.capacity_wh,
            'nominal_percent': self.nominal_percent,
            'cycles': self.cycles,
            'wh_km': self.wh_km,
            'connector': self.connector,
            'guaranteed_km': self.guaranteed_km,
            'battery_epoch': self.battery_epoch,
        }


def charge_plate(fields):
    if fields['capacity_wh'] == 0 and fields['guaranteed_km'] > 0:
        raise Problem('UNVERIFIABLE_FLOOR_RANGE')


def validate_fields(fields, schema):
    verified = CartCheckinAttributes.read(fields).export()
    charge_plate(verified)
    return verified


def review_rows(stream, policy, market):
    versions = defaultdict(list)
    rejected = []
    for line, raw in enumerate(stream, 1):
        try:
            listing = Listing.read(raw, market)
            row = listing.envelope()
            if not listing.withdraw:
                row['fields'] = validate_fields(listing.fields, policy)
        except Problem as error:
            rejected.append({'line': line, **error.response()})
            continue
        versions[listing.key].append((line, row))
    ordered = []
    for identity, changes in versions.items():
        revisions = defaultdict(list)
        for file_line, content in changes:
            revisions[content['revision']].append((file_line, content))
        latest_revision = max(revisions)
        for revision in sorted(revisions, reverse=True):
            entries = revisions[revision]
            contents = {fingerprint(body) for _,body in entries}
            if revision < latest_revision:
                discarded = entries
                reason = 'SUPERSEDED_INGEST_VERSION'
            elif len(contents) > 1:
                discarded = entries
                reason = 'HEAD_REQUIRES_RECONCILIATION'
            else:
                ordered.append(entries[0][1])
                discarded = entries[1:]
                reason = 'DUPLICATED_INGEST_VERSION'
            rejected.extend(dict(line=line,error=reason,key=identity) for line,_ in discarded)
    ordered.sort(key=lambda item: item['key'])
    return ordered, sorted(rejected, key=lambda issue: issue['line'])
