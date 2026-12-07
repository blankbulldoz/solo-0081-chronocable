"""Start a throwaway service instance on loopback."""

import threading
from contextlib import contextmanager

from chronocable.server import Server
from chronocable.service import Service
from chronocable.store import Store


@contextmanager
def instance(database):
    with Server(('127.0.0.1', 0), Service(Store(database))) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f'http://127.0.0.1:{server.server_port}'
        finally:
            server.shutdown()
            thread.join()
