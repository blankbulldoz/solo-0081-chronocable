from mimetypes import guess_type

from .paths import WEB
from .routes import Reply
from .values import Missing


def page(path):
    resource = 'index.html' if path == '/' else path.removeprefix('/assets/')
    if path != '/' and not path.startswith('/assets/'):
        raise Missing('页面不存在')
    if not resource or '/' in resource or '\\' in resource or resource.startswith('.'):
        raise Missing('页面资源不存在')
    media, _ = guess_type(resource)
    if not media or not resource.endswith(('.css', '.js', '.html')):
        raise Missing('页面资源不存在')
    try:
        data = (WEB / resource).read_bytes()
    except FileNotFoundError as exc:
        raise Missing('页面资源不存在') from exc
    return Reply(data, f'{media}; charset=utf-8')
