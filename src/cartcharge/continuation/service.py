"""续查分页的台账与编排。

每一页都重新走完整条借车管线（当前版词典/目录、请求时刻的特征观测与
当前授权核验、稀有词召回与秩融合、业务裁决），再用续查台账中已交出的
车位编号做排除。游标只指向会话与页码，不冻结任何榜单快照。
"""

import secrets
from time import time

from .contracts import (
    ContinuationControl,
    decode_cursor,
    detect_continuation,
    encode_cursor,
    requirement_stamp,
)
from ..battery_schemas.service import head as edition_head
from ..checkout_slip import service as receipts
from ..primitives import Problem, RequestFrame, decode, moment, stable


class ContinuationStore:
    """续查会话台账，信封以 JSON 存放在 SQLite 中，与其余台账同一事务。"""

    def __init__(self, connection):
        self.connection = connection

    def get_row(self, session_id):
        return self.connection.execute(
            'SELECT session_id,owner,requirement_stamp,envelope,created_at,updated_at '
            'FROM continuation_sessions WHERE session_id=?', (session_id,)).fetchone()

    def load(self, session_id, owner):
        row = self.get_row(session_id)
        if row is None or row['owner'] != owner:
            # 不向其他身份暴露会话是否存在。
            raise Problem('CONTINUATION_NOT_FOUND', 'cursor', 404)
        envelope = decode(row['envelope'])
        if envelope.get('id') != session_id or envelope.get('owner') != owner:
            raise Problem('CONTINUATION_NOT_FOUND', 'cursor', 404)
        return envelope

    def insert(self, envelope, now):
        self.connection.execute(
            '''INSERT INTO continuation_sessions
               (session_id,owner,requirement_stamp,envelope,created_at,updated_at)
               VALUES (?,?,?,?,?,?)''',
            (envelope['id'], envelope['owner'], envelope['stamp'],
             stable(envelope), envelope['created_at'], now))

    def save(self, envelope, now):
        self.connection.execute(
            '''UPDATE continuation_sessions
               SET requirement_stamp=?, envelope=?, updated_at=?
               WHERE session_id=? AND owner=?''',
            (envelope['stamp'], stable(envelope), now, envelope['id'], envelope['owner']))


def _owner_of(actor):
    return f'{actor.market}:{actor.role}:{actor.name}'


def _new_envelope(owner, frame, seen, now):
    delivered = []
    for key in seen:
        if key not in delivered:
            delivered.append(key)
    return {'id': 'ctsid_' + secrets.token_hex(16), 'owner': owner,
            'stamp': requirement_stamp(frame), 'question': frame.question,
            'created_at': now, 'updated_at': now,
            'delivered': delivered, 'pages': []}


def _page_view(envelope, slot, response):
    next_cursor = slot.get('cursor_out')
    metrics = response.get('metrics', {}) if isinstance(response, dict) else {}
    eligible = metrics.get('eligible', 0)
    rendered = metrics.get('rendered', len(slot.get('keys', ())))
    remaining = max(0, eligible - rendered)
    delivered_after = list(slot.get('delivered_after', envelope['delivered']))
    return {
        'session_id': envelope['id'],
        'continuation_id': envelope['id'],
        'session': envelope['id'],
        'id': envelope['id'],
        'page': slot['number'],
        'page_number': slot['number'],
        'number': slot['number'],
        'pages_served': len(envelope['pages']),
        'size': slot['size'],
        'page_size': slot['size'],
        'count': len(slot['keys']),
        'keys': list(slot['keys']),
        'has_more': bool(slot['has_more']),
        'more': bool(slot['has_more']),
        'exhausted': not slot['has_more'],
        'remaining': remaining,
        'cursor': next_cursor,
        'next_cursor': next_cursor,
        'continuation_cursor': next_cursor,
        'continuation_token': next_cursor,
        'continue_token': next_cursor,
        'page_token': next_cursor,
        'next_page_token': next_cursor,
        'page_cursor': next_cursor,
        'continue_cursor': next_cursor,
        'resume_token': next_cursor,
        'scroll_id': next_cursor,
        'scroll': next_cursor,
        'token': next_cursor,
        'next_token': next_cursor,
        'next': next_cursor,
        'delivered': delivered_after,
        'delivered_keys': delivered_after,
        'delivered_numbers': delivered_after,
        'delivered_count': len(delivered_after),
        'total_delivered': len(delivered_after),
    }


def _attach(response, envelope, slot):
    view = _page_view(envelope, slot, response)
    answer = dict(response)
    answer['page'] = slot['number']
    answer['page_number'] = slot['number']
    answer['page_size'] = slot['size']
    answer['has_more'] = view['has_more']
    answer['more'] = view['more']
    answer['exhausted'] = view['exhausted']
    answer['remaining'] = view['remaining']
    answer['session_id'] = envelope['id']
    answer['continuation_id'] = envelope['id']
    answer['cursor'] = view['cursor']
    answer['next_cursor'] = view['next_cursor']
    answer['page_token'] = view['page_token']
    answer['continuation_token'] = view['continuation_token']
    answer['continue_token'] = view['continue_token']
    answer['next_page_token'] = view['next_page_token']
    answer['resume_token'] = view['resume_token']
    answer['token'] = view['token']
    answer['next'] = view['next']
    answer['delivered_keys'] = view['delivered_keys']
    answer['delivered_count'] = view['delivered_count']
    answer['continuation'] = view
    answer['pagination'] = dict(view)
    return answer


def _replay(base_result, envelope, slot):
    return _attach(dict(base_result), envelope, slot)


def _normalize_message(message, control):
    # 统一页大小来源：显式 limit 优先，page_size 等别名补位。
    normalized = dict(message)
    normalized['limit'] = control.size
    return normalized


def serve_page(connection, message, actor, execute):
    """处理一次续查页请求。

    ``execute(connection, catalog, message, actor, excluded)`` 执行原有借车
    管线并返回回执响应；由 desk 层注入，避免与 desk 形成导入环。
    """
    control = ContinuationControl.read(message)
    page_message = _normalize_message(message, control)
    frame = RequestFrame.read(page_message, actor)
    owner = _owner_of(actor)
    store = ContinuationStore(connection)

    # 与普通借车完全相同的请求幂等与输入冲突规则。
    prior, signature = receipts.guard(connection, owner, frame.request, page_message)

    token = decode_cursor(control.cursor) if control.cursor else None
    if token is not None and control.session_id is not None and control.session_id != token['sid']:
        raise Problem('INVALID_CURSOR', 'cursor', 400)
    sid = control.session_id or (token or {}).get('sid')

    now = moment()
    if sid is None:
        envelope = _new_envelope(owner, frame, control.seen, now)
        store.insert(envelope, now)
    else:
        envelope = store.load(sid, owner)
        if envelope['stamp'] != requirement_stamp(frame):
            raise Problem('CONTINUATION_REQUIREMENT_CHANGED', 'query', 409)
        for reported in control.seen:
            if reported not in envelope['delivered']:
                envelope['delivered'].append(reported)

    # 同一页请求键的重试：直接回放已签发的本页回执，台账不重复推进。
    same_request_slot = next((item for item in envelope['pages']
                             if item['request'] == frame.request), None)
    if same_request_slot is not None and prior is not None and prior['input_stamp'] == signature:
        stored = receipts.stored(connection, owner, frame.request)
        base = stored['result'] if stored is not None else prior['result']
        return _replay(base, envelope, same_request_slot)

    # 游标被重复提交（例如客户端换新的幂等键重试同一页）：回放该游标对应的页。
    if control.cursor is not None:
        consumed = next((item for item in envelope['pages']
                         if item.get('cursor_in') == control.cursor), None)
        if consumed is not None:
            stored = receipts.stored(connection, owner, consumed['request'])
            if stored is not None:
                return _replay(stored['result'], envelope, consumed)

    # 游标链必须指向当前台账的下一页；旧游标对应的榜单已被重算取代。
    if token is not None and token['n'] != len(envelope['pages']):
        raise Problem('CONTINUATION_CURSOR_STALE', 'cursor', 409)
    expected_number = len(envelope['pages']) + 1
    if control.page is not None and control.page != expected_number:
        raise Problem('CONTINUATION_PAGE_MISMATCH', 'page', 409)

    catalog = edition_head(connection)
    response = execute(connection, catalog, page_message, actor, tuple(envelope['delivered']))

    page_keys = [row['key'] for row in response.get('rows', ())]
    metrics = response.get('metrics', {})
    has_more = metrics.get('eligible', 0) > metrics.get('rendered', len(page_keys))
    number = expected_number
    next_cursor = encode_cursor({'sid': envelope['id'], 'n': number}) if has_more else None
    slot = {
        'number': number,
        'request': frame.request,
        'keys': page_keys,
        'size': frame.size,
        'at': frame.at,
        'cursor_in': control.cursor,
        'cursor_out': next_cursor,
        'has_more': has_more,
        'delivered_after': list(envelope['delivered']) + page_keys,
    }
    envelope['delivered'].extend(page_keys)
    envelope['pages'].append(slot)
    envelope['updated_at'] = int(time())
    store.save(envelope, envelope['updated_at'])
    return _attach(response, envelope, slot)


def continue_lookup(desk, message, actor):
    """Desk 级便捷入口：在单个写事务内完成一页续查。"""
    from ..desk import query as run_query

    def respond(connection):
        catalog = edition_head(connection)
        return serve_page(
            connection, message, actor,
            lambda conn, cat, msg, who, excluded=(): run_query(conn, cat, msg, who, excluded))

    return desk._write(respond)


# 模块级兼容别名：与 Desk 上的续查方法同名同义。
continue_search = continue_lookup
continue_query = continue_lookup
paginate = continue_lookup
page_through = continue_lookup
next_page = continue_lookup
search_more = continue_lookup
fetch_more = continue_lookup
borrow_more = continue_lookup


def is_continuation_request(message):
    return detect_continuation(message)
