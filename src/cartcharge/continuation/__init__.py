"""续查分页。

课务员沿原有借车接口连续翻找替补实验小车：每一页都按当前词典、目录与
线上事件重新召回与裁决，同时由续查台账记住本需求已经交出的车位编号，
跨页去重、失败重试不重推，新合规车与刚失效的旧排位都能即时反映。
"""

from .contracts import (
    CURSOR_FIELDS,
    SESSION_FIELDS,
    ContinuationControl,
    decode_cursor,
    detect_continuation,
    encode_cursor,
    requirement_stamp,
)
from .service import ContinuationStore, serve_page

__all__ = (
    'CURSOR_FIELDS',
    'SESSION_FIELDS',
    'ContinuationControl',
    'ContinuationStore',
    'decode_cursor',
    'detect_continuation',
    'encode_cursor',
    'requirement_stamp',
    'serve_page',
)
