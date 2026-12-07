"""生成跨机房两侧对照示例：examples/side-west.json、side-east.json
和 examples/two-side-scenario.json。

场景刻意让两侧采样间距不同：
- 西甲侧（left）每 4 个原生刻度一个采样，默认策略 acquire=2，刻度 4 即锁定；
- 东乙侧（right）每 10 个原生刻度一个采样，策略 acquire=3，第 20 刻度才锁定，
  名义上的第 30 刻度采样在锁定附近漏采，记为原生缺口 [26, 34]，下一样本在 40。
东乙侧原生刻度整体平移 +6 映射到公共时间轴，于是它的锁定帧落在公共刻度 26，
缺口映射到公共 [32, 40]。

运行：python3 tools/make_two_side_example.py
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / 'examples'


def reply(exchange_id, source, at):
    # 所有回复的相对四时间戳相同：2RTT=20 μs、两倍偏移=0、上游误差=1，
    # 因此每侧各帧的候选闭区间都是 x2 单位 [-22, 22]（即 μs [-11, 11]）。
    t1 = 2_000_000 + at * 10_000
    return {'id': exchange_id, 'source': source, 'at': at, 'status': 'reply',
            't1': t1, 't2': t1 + 10, 't3': t1 + 12, 't4': t1 + 22,
            'upstream_error': 1}


def build_recording(label, horizon, peers, samples):
    exchanges = []
    for at in samples:
        for pid, _plabel, _upstream, _link in peers:
            exchanges.append(reply(f'{pid}-{at}', pid, at))
    return {'format': 1, 'label': label, 'horizon': horizon,
            'peers': [
                {'id': pid, 'label': plabel, 'upstream': upstream, 'link': link}
                for pid, plabel, upstream, link in peers
            ],
            'exchanges': exchanges}


def main():
    west_peers = [
        ('wreed', '西甲·芦湾', 'dom-delta', 'west'),
        ('wford', '西甲·浅滩', 'dom-delta', 'west'),
        ('wmole', '西甲·石堤', 'dom-ridge', 'west'),
    ]
    west_ticks = list(range(0, 53, 4))  # 0,4,...,52，间距 4
    west = build_recording('西机房甲侧切换录制（密采样）', 56, west_peers, west_ticks)

    east_peers = [
        ('ereed', '东乙·芦湾', 'dom-delta', 'east'),
        ('eford', '东乙·浅滩', 'dom-delta', 'east'),
        ('emole', '东乙·石堤', 'dom-ridge', 'east'),
    ]
    east_ticks = [0, 10, 20, 40, 50]  # 名义槽位 30 漏采（缺口 26–34）
    east = build_recording('东机房乙侧切换录制（疏采样且锁定附近漏采）', 60,
                           east_peers, east_ticks)

    checks = list(range(0, 57, 2))  # 补充后的密集公共检查刻度
    scenario = {
        'label': '两侧切换对照：采样间距不同，东乙侧锁定附近漏采',
        'max_age': 12,
        'checks': checks,
        'sides': {
            'left': {
                'recording': 'side-west.json',
                'ticks': west_ticks,
                'policy': {'window': 4, 'fresh': 9, 'quorum': 2,
                           'acquire': 2, 'hold': 10, 'drift': 1},
                'shift': 0,
                'gaps': [],
            },
            'right': {
                'recording': 'side-east.json',
                'ticks': east_ticks,
                'policy': {'window': 4, 'fresh': 9, 'quorum': 2,
                           'acquire': 3, 'hold': 10, 'drift': 1},
                'shift': 6,
                'gaps': [{'start': 26, 'end': 34}],
            },
        },
    }

    (EXAMPLES / 'side-west.json').write_text(
        json.dumps(west, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    (EXAMPLES / 'side-east.json').write_text(
        json.dumps(east, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    (EXAMPLES / 'two-side-scenario.json').write_text(
        json.dumps(scenario, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(f'wrote {EXAMPLES / "side-west.json"} ({len(west["exchanges"])} exchanges)')
    print(f'wrote {EXAMPLES / "side-east.json"} ({len(east["exchanges"])} exchanges)')
    print(f'wrote {EXAMPLES / "two-side-scenario.json"} ({len(checks)} checks)')


if __name__ == '__main__':
    main()
