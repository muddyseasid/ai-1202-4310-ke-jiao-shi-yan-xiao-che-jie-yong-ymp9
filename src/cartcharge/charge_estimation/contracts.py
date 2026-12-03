from dataclasses import dataclass, field
from typing import Mapping

from ..primitives import Problem, integer, real, text, words


@dataclass(frozen=True)
class Decision:
    hit: object
    eligible: bool
    reason: str
    value: float = 0.0
    details: Mapping = field(default_factory=dict)

    def alternatives(self):
        return self.hit.row['key'], self.reason


def allow(hit, reason, value, **evidence):
    return Decision(hit, True, reason, value, evidence)


def refuse(hit, reason, **evidence):
    return Decision(hit, False, reason, 0.0, evidence)


@dataclass(frozen=True)
class TripRequirements:
    distance_km: float
    reserve_percent: float
    connector: str
    max_age: int
    allow_floor: bool

    @classmethod
    def read(cls, values):
        supported = {'allow_floor', 'connector', 'distance_km', 'locale', 'max_age', 'reserve_percent'}
        unknown = sorted(values.keys() - supported)
        if unknown:
            raise Problem('UNKNOWN_QUERY_FACT', unknown[0])
        allow_floor = values.get('allow_floor')
        if type(allow_floor) is not bool:
            raise Problem('QUERY_BOOLEAN_REQUIRED', 'allow_floor')
        parsed = cls(
            distance_km=real(values.get('distance_km'), 'distance_km', 0.1, 100),
            reserve_percent=real(values.get('reserve_percent'), 'reserve_percent', 0, 95),
            connector=text(values.get('connector'), 'connector'),
            max_age=integer(values.get('max_age'), 'max_age', 1, 86400),
            allow_floor=allow_floor,
        )
        return parsed
