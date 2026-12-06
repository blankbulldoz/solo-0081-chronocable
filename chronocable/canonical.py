import hashlib
import json
import re

from .values import InputError


def json_bytes(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')


def digest(value):
    return hashlib.sha256(json_bytes(value)).hexdigest()


def fingerprint(value, label):
    if not isinstance(value, str) or not re.fullmatch(r'[0-9a-f]{64}', value):
        raise InputError(f'{label}必须为 64 位十六进制摘要')
    return value


def decode(data):
    def object_pairs(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise InputError('JSON 含重复字段')
            result[key] = value
        return result

    def reject(_):
        raise InputError('JSON 含非有限数值')

    return json.loads(data, object_pairs_hook=object_pairs, parse_constant=reject)
