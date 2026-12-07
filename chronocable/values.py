import re


class InputError(ValueError):
    """Input does not meet the published recording or policy contract."""


class Missing(LookupError):
    """Requested recording, replay, or evidence does not exist."""


def fields(obj, required, label):
    if not isinstance(obj, dict) or set(obj) != set(required.split()):
        raise InputError(f'{label}需包含且仅包含：{required}')
    return obj


def integer(value, low, high, label):
    if type(value) is not int or not low <= value <= high:
        raise InputError(f'{label}应是 {low} 至 {high} 的整数')
    return value


def identifier(value, label):
    if not isinstance(value, str) or not re.fullmatch(r'[a-z][a-z0-9_-]{0,31}', value):
        raise InputError(f'{label}应以英文小写字母开头，最长 32 字符')
    return value


def batch_identifier(value, label):
    """Probe batch association on an exchange.

    Batch ids share the slug convention of other identities but may be supplied
    as any short non-empty token; the canonical ordering tie-break is the
    lexicographic order of the normalized id.
    """
    if not isinstance(value, str):
        raise InputError(f'{label}应为批次 ID 字符串')
    value = value.strip()
    if not 1 <= len(value) <= 64 or any(ord(char) < 32 for char in value):
        raise InputError(f'{label}需要 1 至 64 个非控制字符')
    return value


def text(value, label):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 80:
        raise InputError(f'{label}需要 1 至 80 个字符')
    if any(ord(char) < 32 for char in value):
        raise InputError(f'{label}包含控制字符')
    return value.strip()


def array(value, low, high, label):
    if not isinstance(value, list) or not low <= len(value) <= high:
        raise InputError(f'{label}需要 {low} 至 {high} 条')
    return value


def unique(items, label):
    indexed = {}
    for item in items:
        key = item['id']
        if key in indexed:
            raise InputError(f'{label} ID 重复：{key}')
        indexed[key] = item
    return indexed
