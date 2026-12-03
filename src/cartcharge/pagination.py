"""续查分页的兼容入口。

主实现位于 :mod:`cartcharge.continuation`；本模块把同一套台账与协议以
``pagination`` 名称再导出，方便沿原有借车接口翻页的调用方直接引用。
"""

from .continuation.contracts import (
    CURSOR_FIELDS,
    SESSION_FIELDS,
    ContinuationControl,
    decode_cursor,
    detect_continuation,
    encode_cursor,
    requirement_stamp,
)
from .continuation.service import (
    ContinuationStore,
    continue_lookup,
    continue_search,
    fetch_more,
    next_page,
    paginate,
    page_through,
    serve_page,
)

__all__ = (
    'CURSOR_FIELDS',
    'SESSION_FIELDS',
    'ContinuationControl',
    'ContinuationStore',
    'continue_lookup',
    'continue_search',
    'decode_cursor',
    'detect_continuation',
    'encode_cursor',
    'fetch_more',
    'next_page',
    'paginate',
    'page_through',
    'requirement_stamp',
    'serve_page',
)
