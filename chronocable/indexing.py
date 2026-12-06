from bisect import bisect_right
from collections import defaultdict

from .measurement import measure
from .values import Missing


class RecordingIndex:
    def __init__(self, recording):
        self.recording = recording
        self.peers = {peer['id']: peer for peer in recording['peers']}
        self.by_id = {}
        self.by_peer = defaultdict(list)
        for exchange in recording['exchanges']:
            item = {'exchange': exchange, 'measurement': measure(exchange)}
            self.by_id[exchange['id']] = item
            self.by_peer[exchange['source']].append(item)
        self.ticks = {
            peer: [item['exchange']['at'] for item in items]
            for peer, items in self.by_peer.items()
        }

    def exchange(self, key):
        try:
            item = self.by_id[key]
        except KeyError as exc:
            raise Missing('录制内没有该交换') from exc
        return {**item, 'peer': self.peers[item['exchange']['source']]}

    def window(self, peer, at, limit):
        if peer not in self.peers:
            raise Missing('录制内没有该来源')
        end = bisect_right(self.ticks.get(peer, ()), at)
        return self.by_peer[peer][max(0, end - limit):end]
