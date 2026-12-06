import json
import logging
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from . import routes
from .canonical import decode
from .pages import page
from .values import Missing

MAX_BODY = 24 * 1024 * 1024


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(15)

    def do_GET(self):
        self.handle_request(self.read)

    def do_POST(self):
        self.handle_request(self.write)

    def handle_request(self, action):
        try:
            reply = action()
            status = 200
        except Missing as exc:
            status, reply = 404, routes.json_reply({'error': str(exc)})
        except (json.JSONDecodeError, UnicodeError, RecursionError, TimeoutError):
            status, reply = 400, routes.json_reply({'error': '无法读取完整的 JSON 请求'})
        except ValueError as exc:
            status, reply = 400, routes.json_reply({'error': str(exc)})
        except Exception:
            logging.exception('请求执行失败')
            status, reply = 500, routes.json_reply({'error': '工作台暂时无法处理该请求'})
        self.send_response(status)
        self.send_header('Content-Type', reply.media)
        self.send_header('Content-Length', str(len(reply.data)))
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Security-Policy', "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        if reply.attachment:
            self.send_header('Content-Disposition', f'attachment; filename="{reply.attachment}"')
        self.end_headers()
        try:
            self.wfile.write(reply.data)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            pass

    def read(self):
        path = urlsplit(self.path).path
        if path.startswith('/api/'):
            return routes.get(self.server.service, self.path)
        return page(path)

    def write(self):
        if self.headers.get_content_type() != 'application/json':
            raise ValueError('请求必须使用 application/json')
        length = int(self.headers.get('Content-Length', '0'))
        if not 0 < length <= MAX_BODY:
            raise ValueError('请求体为空或超过 24 MiB')
        body = self.rfile.read(length)
        if len(body) != length:
            raise ValueError('请求体未上传完整')
        return routes.post(self.server.service, urlsplit(self.path).path, decode(body))


class Server(ThreadingHTTPServer):
    def __init__(self, address, service):
        super().__init__(address, Handler)
        self.service = service
