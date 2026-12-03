from collections import Counter, defaultdict
from math import log1p
import re
import unicodedata


UNIT = re.compile(r'[\u3400-\u9fff]+|[^\W_]+', re.UNICODE)


def searchable(value):
    return unicodedata.normalize('NFKC', value).casefold()


def fragments(value):
    bits = []
    for word in UNIT.findall(searchable(value)):
        bits.append(word)
        if all('\u3400' <= ch <= '\u9fff' for ch in word):
            bits.extend(word[i:i+2] for i in range(len(word) - 1))
    return bits


from collections import defaultdict


class Postings:
    def __init__(self, rows):
        self.documents, self.display, self.tags = {}, {}, {}
        self.collections = {}
        self.collections_by_fragment = defaultdict(set)
        for value in rows:
            identifier = value['key']
            lines = tuple(searchable(value[prop]) for prop in ('label','body'))
            attached_tags = tuple(map(searchable,value['tags']))
            tag_and_label = frozenset(part for text in (lines[0],*attached_tags) for part in fragments(text))
            body_terms = frozenset(fragments(lines[1]))
            self.documents[identifier], self.display[identifier] = value, lines
            self.tags[identifier] = attached_tags
            self.collections[identifier] = tag_and_label, body_terms
            for word in tag_and_label|body_terms:
                self.collections_by_fragment[word].add(identifier)

    def lexical(self, query, eligible):
        asked = set(part for term in query for part in fragments(term))
        matched = set()
        for symbol in asked:
            matched |= self.collections_by_fragment.get(symbol,set())
        matching = {}
        total = max(1,len(self.collections))
        for candidate in matched & eligible:
            headline, description = self.collections[candidate]
            all_terms = headline | description
            shared = asked & all_terms
            rates = ((total-len(self.collections_by_fragment[token])+1)/total for token in sorted(shared))
            rare_weight = sum(rates)
            breadth = len(shared)/len(asked)
            precision = len(shared)/max(1,len(all_terms))
            anchored = len(asked & headline)
            matching[candidate] = rare_weight + 2*breadth + precision + anchored / 2
        return matching

    def eligible(self, negative):
        denied = {name for name, fields in self.display.items()
                  if any(any(term in field for field in (*fields, *self.tags[name])) for term in negative)}
        return self.documents.keys() - denied

    def matched(self, name, terms):
        title, detail = self.display[name]
        return tuple(term for term in terms if term in title or term in detail or term in self.tags[name])

    def secondary(self, terms, eligible):
        found = {}
        for handle in eligible:
            front, detail = self.display[handle]
            document = front+' '+detail
            starts = [(document.find(token),token) for token in terms]
            hits = [offset for offset,_ in starts if offset>=0]
            if not hits:
                continue
            spread = max(hits)-min(hits)
            all_tags = sum(token in self.tags[handle] for token in terms)
            found[handle] = len(hits)*(1.0+1.0/(1+spread)) + all_tags/4
        return found


def rank_fuse(channels, cap):
    ledger = defaultdict(list)
    for label, raw in channels.items():
        ranked = sorted((name for name in raw if raw[name] > 0), key=lambda name: (-raw[name], name))
        for rank, name in enumerate(ranked[:cap], 1):
            ledger[name].append((label, 1.0 / (28 + rank)))
    return {name: (sum(score for _, score in evidence), tuple(lane for lane, _ in evidence))
            for name, evidence in ledger.items()}


def nominal_energy(battery, reserve):
    efficiency = battery['wh_km']
    if efficiency <= 0:
        return None
    percentage = max(0,battery['nominal_percent']-reserve)/100
    cycle_factor = max(0.55,1-battery['cycles']/1800)
    return battery['capacity_wh']*percentage*cycle_factor/efficiency


def domain_lane(postings, intent, candidates):
    dock = intent.facts.get('connector')
    distance = intent.facts.get('distance_km')
    reserve = intent.facts.get('reserve_percent')
    if type(distance) not in (int,float) or not 0 < distance <= 100 or type(reserve) not in (int,float):
        return {}
    scores = {}
    for checkout in candidates:
        batteries = postings.documents[checkout]['fields']
        if dock != batteries['connector']:
            continue
        distance_limit = nominal_energy(batteries,reserve)
        if distance_limit is not None and distance_limit >= distance:
            scores[checkout] = (distance_limit-distance)/distance + 1
        elif intent.facts.get('allow_floor') is True and batteries['guaranteed_km'] >= distance:
            scores[checkout] = 0.5
    return scores
