import unicodedata
from ..primitives import integer, key, real
import re

from .contracts import Span, normalize_with_offsets, normalized
from ..primitives import Problem


WORDS = re.compile(r'[\u3400-\u9fff]+|[a-z0-9]+(?:[.:-][a-z0-9]+)*|[^\W_\u3400-\u9fff]+', re.UNICODE)
FILLERS = frozenset({'找', '查', '问', '看', '借', '办', '调', '配', '约', '还有呢', '同前', '呢', 'where', 'please'})


def tokens(value):
    return tuple(dict.fromkeys(word.group(0) for word in WORDS.finditer(normalized(value))
                               if word.group(0) not in FILLERS))


def literal_matches(query, aliases, locale, at):
    seen = set()
    for alias in aliases:
        if not alias['from'] <= at < alias['until'] or alias['locale'] not in ('any', locale):
            continue
        surface = normalized(alias['term'])
        if not surface.strip():
            continue
        left = r'(?<![a-z0-9])' if 'a' <= surface[0] <= 'z' or surface[0].isdigit() else ''
        right = r'(?![a-z0-9])' if 'a' <= surface[-1] <= 'z' or surface[-1].isdigit() else ''
        for match in re.finditer(left + re.escape(surface) + right, query):
            rank = alias['priority'] * 2 + int(alias['locale'] == locale and locale != 'any')
            candidate = (match.start(), match.end(), normalized(alias['target']), rank)
            if candidate not in seen:
                seen.add(candidate)
                yield candidate


def select_matches(options):
    best_per_output = {}
    for window in options:
        left, end, target, rank = window
        group = (left,target)
        if group not in best_per_output or (rank,end) > (best_per_output[group][3],best_per_output[group][1]):
            best_per_output[group] = window
    ordered = sorted(best_per_output.values(),key=lambda match:(match[0],-match[3],-match[1],match[2]))
    selected, last = [], -1
    for phrase in ordered:
        if phrase[0] < last:
            continue
        selected.append(phrase)
        last = phrase[1]
    return selected


def expand(raw, aliases, locale, at):
    query, positions = normalize_with_offsets(raw)
    negative = [item.span() for item in re.finditer(r'(?<!\S)(?:[-!]|排除:)[^；;,，、\s]+', query)]
    allowed = (item for item in literal_matches(query, aliases, locale, at)
               if not any(item[0]<end and start<item[1] for start,end in negative))
    selected = select_matches(tuple(allowed))
    replacements, chunks = [], []
    cursor = 0
    for start, finish, target, priority in selected:
        left, right = positions[start][0], positions[finish - 1][1]
        if replacements and left < replacements[-1].stop:
            continue
        chunks.extend((raw[cursor:left], ' ', target, ' '))
        replacements.append(Span(left, right, raw[left:right], target, priority))
        cursor = right
    chunks.append(raw[cursor:])
    changed = ' '.join(''.join(chunks).split())
    if len(changed) > 640:
        raise Problem('QUERY_EXPANSION_TOO_LARGE')
    return changed, tuple(replacements)


def signed_terms(line):
    active, suppressed = [], []
    translated = line.translate(str.maketrans({each:' ' for each in '；;,，、'}))
    for term in translated.split():
        if term.startswith('排除:'):
            suppressed.extend(tokens(term[3:]))
        elif term.startswith(('!','-')):
            suppressed.extend(tokens(term.lstrip('!-')))
        else:
            active.extend(tokens(term))
    return tuple(dict.fromkeys(active)),tuple(dict.fromkeys(suppressed))

INLINE_FOCUS = re.compile(r'(?<!\S)接口=([^，；、,;\s]+)')


def extract_focus(body, facts):
    qualifier = None
    filtered = dict(facts)
    for occurrence in INLINE_FOCUS.finditer(body):
        value = unicodedata.normalize('NFKC',occurrence[1])
        try:
            parsed = key(value, 'connector')
        except (ValueError, OverflowError):
            raise Problem('INVALID_INLINE_CONNECTOR', 'connector') from None
        if qualifier is not None and qualifier != parsed:
            raise Problem('CONFLICTING_INLINE_CONNECTOR', 'connector')
        qualifier = parsed
    if qualifier is not None:
        if 'connector' in filtered and filtered['connector'] != qualifier:
            raise Problem('CONFLICTING_INLINE_CONNECTOR', 'connector')
        filtered['connector'] = qualifier
    masked = INLINE_FOCUS.sub(lambda match: ' '*len(match[0]),body)
    return masked, filtered
