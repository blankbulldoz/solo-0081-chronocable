"""Minimal JSON-over-HTTP helper shared by the verification modules."""

import json
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


def request(base, path, params=None, body=None, expected_status=200, raw=False):
    """Call one API endpoint and decode the response.

    A non-2xx status is an assertion failure, not a silent decode of the error
    body.  ``expected_status`` marks the statuses a check expects to see.
    """
    url = f'{base}/api/{path}'
    if params:
        url += '?' + urlencode(params)
    req = Request(url, data=None if body is None else json.dumps(body).encode('utf-8'),
                  headers={'Content-Type': 'application/json'})
    try:
        response = urlopen(req, timeout=5)
    except HTTPError as exc:
        response = exc
    with response:
        text = response.read().decode('utf-8')
        if response.status != expected_status:
            raise AssertionError(f'{path} returned {response.status}, '
                                 f'expected {expected_status}: {text[:300]}')
        return text if raw else json.loads(text)
