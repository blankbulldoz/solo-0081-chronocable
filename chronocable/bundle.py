from .canonical import digest, fingerprint
from .indexing import RecordingIndex
from .policy import policy
from .recording import recording
from .runs import assemble
from .timeline import ticks
from .values import InputError, fields, integer


def freeze(capture, run):
    body = {'format': 1, 'capture': capture, 'replay': run}
    return {**body, 'digest': digest(body)}


def verify(raw):
    fields(raw, 'format capture replay digest', '复核件')
    integer(raw['format'], 1, 1, '复核件版本')
    supplied = fingerprint(raw['digest'], '复核件摘要')
    body = {key: raw[key] for key in ('format', 'capture', 'replay')}
    if digest(body) != supplied:
        raise InputError('复核件摘要不符')
    capture = recording(raw['capture'])
    claimed = fields(raw['replay'], 'id capture ticks policy frames result_digest', '复核件回放')
    normalized = assemble(digest(capture), RecordingIndex(capture).windows(),
                          ticks(claimed['ticks'], capture['horizon']), policy(claimed['policy']))
    if freeze(capture, normalized)['digest'] != supplied:
        raise InputError('规范化录制或实际回放与复核件不符')
    return capture, normalized
