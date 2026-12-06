from .exchanges import exchanges
from .peers import peers
from .values import fields, integer, text


def recording(raw):
    fields(raw, 'format label horizon peers exchanges', '录制')
    integer(raw['format'], 1, 1, '录制版本')
    label = text(raw['label'], '录制名称')
    horizon = integer(raw['horizon'], 0, 10**7, '观测上限')
    sources = peers(raw['peers'])
    return {
        'format': 1,
        'label': label,
        'horizon': horizon,
        'peers': list(sources.values()),
        'exchanges': exchanges(raw['exchanges'], sources, horizon),
    }
