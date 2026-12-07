from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

from .canonical import decode, json_bytes
from .paths import EXAMPLE
from .policy import DEFAULT
from .values import InputError, Missing, fields


@dataclass(frozen=True)
class Reply:
    data: bytes
    media: str = 'application/json; charset=utf-8'
    attachment: str | None = None


def json_reply(value):
    return Reply(json_bytes(value))


def one(query, key):
    values = query.get(key, [])
    if len(values) != 1 or not values[0]:
        raise InputError(f'需提供一项查询参数：{key}')
    return values[0]


def tick(query):
    try:
        return int(one(query, 'at'))
    except ValueError as exc:
        raise InputError('at 需为整数观测刻度') from exc


def get(service, raw_url):
    url = urlsplit(raw_url)
    query = parse_qs(url.query, keep_blank_values=True, max_num_fields=8)
    path = url.path
    if path == '/api/captures':
        return json_reply(service.list())
    if path == '/api/example':
        return Reply(EXAMPLE.read_bytes())
    if path == '/api/defaults':
        return json_reply(DEFAULT)
    if path == '/api/capture':
        return json_reply(service.capture(one(query, 'id')))
    if path == '/api/exchange':
        return json_reply(service.exchange(one(query, 'capture'), one(query, 'exchange')))
    if path in ('/api/source', '/api/decision'):
        settings = decode(one(query, 'policy')) if 'policy' in query else DEFAULT
        capture = one(query, 'capture')
        at = tick(query)
        if path == '/api/source':
            return json_reply(service.source(capture, one(query, 'peer'), at, settings))
        return json_reply(service.decision(capture, at, settings))
    if path == '/api/run':
        return json_reply(service.run(one(query, 'id')))
    if path == '/api/evidence':
        return json_reply(service.evidence(one(query, 'run'), tick(query)))
    if path == '/api/gaps':
        return json_reply(service.gaps(one(query, 'run')))
    if path == '/api/bundle':
        return Reply(json_bytes(service.seal(one(query, 'run'))), attachment='timing-review.json')
    if path == '/api/report':
        return Reply(service.report(one(query, 'run')), 'text/csv; charset=utf-8', 'timing-trace.csv')
    raise Missing('接口不存在')


def post(service, path, raw):
    if path == '/api/captures':
        return json_reply(service.ingest(raw))
    if path == '/api/replay':
        keys = 'capture ticks policy'
        if isinstance(raw, dict) and 'calibrations' in raw:
            keys += ' calibrations'
        body = fields(raw, keys, '回放输入')
        return json_reply(service.replay(body['capture'], body['ticks'], body['policy'],
                                         body.get('calibrations')))
    if path == '/api/calibrate':
        body = fields(raw, 'capture ticks policy calibrations', '标定对照输入')
        return json_reply(service.calibrate(body['capture'], body['ticks'], body['policy'],
                                            body['calibrations']))
    if path == '/api/compare':
        body = fields(raw, 'capture ticks left right', '对照输入')
        return json_reply(service.compare(body['capture'], body['ticks'], body['left'], body['right']))
    if path == '/api/verify':
        return json_reply(service.restore(raw))
    raise Missing('接口不存在')
