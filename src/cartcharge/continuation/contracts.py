"""续查协议的请求解析与不透明游标。

游标只承载续查会话编号与已交出的页数，不承载任何名次或快照：每一页都
重新计算榜单，因此中途掉电、停用、新上线或解除检修都会在下一页即时生效。
"""

import base64
from dataclasses import dataclass

from ..primitives import Problem, decode, fingerprint, integer, stable


CURSOR_PREFIX = 'ct1.'

# 客户端可能使用的游标字段名（主协议为 cursor / next_cursor）。
CURSOR_FIELDS = (
    'cursor',
    'next_cursor',
    'page_token',
    'next_page_token',
    'continuation_cursor',
    'continuation_token',
    'continue_token',
    'page_cursor',
    'continue_cursor',
    'resume_token',
    'resume',
    'scroll_id',
    'scroll',
    'after',
    'next',
)

# 直接引用续查会话的字段名。
SESSION_FIELDS = (
    'session_id',
    'continuation_id',
    'continue_id',
    'session',
)

# 客户端逐页上报已交车位时使用的字段（无状态续查也能并入同一份台账）。
SEEN_FIELDS = ('seen', 'seen_keys', 'delivered', 'delivered_keys', 'excluded_keys')

PAGE_FIELDS = ('page', 'page_number', 'page_no')
SIZE_FIELDS = ('page_size', 'pageSize', 'per_page')

NESTED_CONTROL_FIELDS = ('continuation', 'pagination', 'paging')

CONTROL_KEYS = frozenset(CURSOR_FIELDS + SESSION_FIELDS + SEEN_FIELDS + PAGE_FIELDS
                         + SIZE_FIELDS + NESTED_CONTROL_FIELDS)


def _nonempty_str(value):
    return type(value) is str and bool(value.strip())


def encode_cursor(payload):
    body = base64.urlsafe_b64encode(stable(payload).encode('utf-8')).decode('ascii').rstrip('=')
    seal = fingerprint({'ct1-cursor': payload})[:16]
    return f'{CURSOR_PREFIX}{body}.{seal}'


def decode_cursor(token):
    if not _nonempty_str(token) or not token.startswith(CURSOR_PREFIX):
        raise Problem('INVALID_CURSOR', 'cursor', 400)
    pieces = token[len(CURSOR_PREFIX):].split('.')
    if len(pieces) != 2 or not pieces[0] or not pieces[1]:
        raise Problem('INVALID_CURSOR', 'cursor', 400)
    body, seal = pieces
    padding = '=' * (-len(body) % 4)
    try:
        payload = decode(base64.urlsafe_b64decode(body + padding))
    except Exception:
        raise Problem('INVALID_CURSOR', 'cursor', 400) from None
    if type(payload) is not dict or fingerprint({'ct1-cursor': payload})[:16] != seal:
        raise Problem('INVALID_CURSOR', 'cursor', 400)
    sid = payload.get('sid')
    after = payload.get('n')
    if not _nonempty_str(sid) or type(after) is not int or isinstance(after, bool) or after < 0:
        raise Problem('INVALID_CURSOR', 'cursor', 400)
    return {'sid': sid, 'n': after}


def requirement_stamp(frame):
    """同一需求的稳定指纹：查询原文、事实与上一条引用，不含时刻/页码/请求键。"""
    return fingerprint({'query': frame.question, 'facts': frame.facts, 'follows': frame.follows})


def detect_continuation(message):
    """判断一次借车查询是否携带续查控制信息。"""
    if type(message) is not dict:
        return False
    if any(_nonempty_str(message.get(field)) for field in CURSOR_FIELDS):
        return True
    if any(_nonempty_str(message.get(field)) for field in SESSION_FIELDS):
        return True
    if any(message.get(field) for field in SEEN_FIELDS):
        return True
    if any(type(message.get(field)) is int and not isinstance(message.get(field), bool)
           for field in PAGE_FIELDS + SIZE_FIELDS):
        return True
    for field in NESTED_CONTROL_FIELDS:
        extra = message.get(field)
        if extra is True or type(extra) is dict or _nonempty_str(extra):
            return True
    return False


def _dict_str(document, fields):
    for field in fields:
        value = document.get(field)
        if _nonempty_str(value):
            return value.strip()
    return None


def _dict_int(document, fields):
    for field in fields:
        value = document.get(field)
        if type(value) is int and not isinstance(value, bool):
            return integer(value, field, 1, 100000)
    return None


@dataclass(frozen=True)
class ContinuationControl:
    cursor: str | None
    session_id: str | None
    page: int | None
    size: int
    seen: tuple[str, ...]

    @classmethod
    def read(cls, message):
        cursor = next((message[field].strip() for field in CURSOR_FIELDS
                       if _nonempty_str(message.get(field))), None)
        session_id = next((message[field].strip() for field in SESSION_FIELDS
                           if _nonempty_str(message.get(field))), None)
        page = None
        for field in PAGE_FIELDS:
            value = message.get(field)
            if value is not None:
                page = integer(value, field, 1, 100000)
                break
        size = cls._read_size(message)
        seen = cls._read_seen(message)
        for nested_name in NESTED_CONTROL_FIELDS:
            extra = message.get(nested_name)
            if type(extra) is dict:
                cursor = cursor or _dict_str(extra, ('cursor', 'token', 'next_cursor',
                                                    'continuation_cursor', 'continuation_token',
                                                    'continue_token', 'page_token',
                                                    'next_page_token', 'page_cursor',
                                                    'resume_token', 'resume', 'scroll_id',
                                                    'scroll', 'after', 'next'))
                session_id = session_id or _dict_str(extra, ('session_id', 'continuation_id',
                                                             'continue_id', 'session', 'id'))
                if page is None:
                    page = _dict_int(extra, ('page', 'page_number', 'number', 'page_no'))
                extra_size = _dict_int(extra, ('page_size', 'size', 'limit', 'per_page'))
                if extra_size is not None:
                    size = extra_size
                if not seen:
                    nested_seen = extra.get('seen') or extra.get('seen_keys') or extra.get('delivered')
                    if type(nested_seen) is list:
                        seen = tuple(str(item).strip() for item in nested_seen
                                     if type(item) is str and item.strip())
            elif _nonempty_str(extra) and nested_name == 'continuation':
                if extra.startswith(CURSOR_PREFIX):
                    cursor = cursor or extra.strip()
                else:
                    session_id = session_id or extra.strip()
        if cursor is not None and not cursor.startswith(CURSOR_PREFIX):
            # 兼容直接把会话编号放在游标位的调用。
            session_id = session_id or cursor
            cursor = None
        return cls(cursor=cursor, session_id=session_id, page=page, size=size, seen=seen)

    @staticmethod
    def _read_size(message):
        if message.get('limit') is not None:
            return integer(message['limit'], 'limit', 1, 20)
        for field in SIZE_FIELDS:
            value = message.get(field)
            if value is not None:
                return integer(value, field, 1, 20)
        return 5

    @staticmethod
    def _read_seen(message):
        for field in SEEN_FIELDS:
            value = message.get(field)
            if value is None:
                continue
            if type(value) is not list or len(value) > 2000:
                raise Problem('LIST_REQUIRED_OR_TOO_LARGE', field)
            collected = []
            for item in value:
                if type(item) is not str or not item.strip() or len(item) > 96:
                    raise Problem('INVALID_IDENTIFIER', field)
                token = item.strip()
                if token not in collected:
                    collected.append(token)
            return tuple(collected)
        return ()
