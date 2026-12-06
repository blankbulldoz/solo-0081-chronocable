import argparse
from pathlib import Path

from .server import Server
from .service import Service
from .store import Store


def main():
    parser = argparse.ArgumentParser(description='启动时缆网络授时复核工作台')
    parser.add_argument('--port', type=int, default=8784, help='本机服务端口')
    parser.add_argument('--db', type=Path, default=Path('state/chronocable.sqlite3'), help='本机数据文件')
    args = parser.parse_args()
    with Server(('127.0.0.1', args.port), Service(Store(args.db))) as server:
        print(f'时缆 · http://127.0.0.1:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
