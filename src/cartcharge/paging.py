"""续查翻页的兼容入口（等价于 :mod:`cartcharge.pagination`）。"""

from .pagination import (
    ContinuationControl,
    ContinuationStore,
    continue_lookup,
    continue_search,
    decode_cursor,
    detect_continuation,
    encode_cursor,
    fetch_more,
    next_page,
    paginate,
    page_through,
    requirement_stamp,
    serve_page,
)

__all__ = (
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
