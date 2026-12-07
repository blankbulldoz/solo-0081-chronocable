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
        # Batch-aware peers are those carrying at least one probe batch
        # association. Each batch keeps one window slot; batches are ordered by
        # their first observed collection tick and then the deterministic batch
        # id order. An exchange without a batch inside such a peer is its own
        # singleton batch, so unbatched sources on mixed recordings keep the
        # per-exchange slot behaviour.
        self.batch_peers = set()
        self.batches = {}
        self.batch_of = {}
        for peer, items in self.by_peer.items():
            if not any(item['exchange'].get('batch') for item in items):
                continue
            self.batch_peers.add(peer)
            groups = {}
            for item in items:
                exchange = item['exchange']
                batch_id = exchange.get('batch') or exchange['id']
                batch = groups.get(batch_id)
                if batch is None:
                    batch = {'id': batch_id, 'first_at': exchange['at'], 'items': []}
                    groups[batch_id] = batch
                batch['items'].append(item)
                if exchange['at'] < batch['first_at']:
                    batch['first_at'] = exchange['at']
                self.batch_of[(peer, exchange['id'])] = batch_id
            self.batches[peer] = sorted(groups.values(),
                                        key=lambda batch: (batch['first_at'], batch['id']))

    def exchange(self, key):
        try:
            item = self.by_id[key]
        except KeyError as exc:
            raise Missing('录制内没有该交换') from exc
        return {**item, 'peer': self.peers[item['exchange']['source']]}

    def window(self, peer, at, limit):
        """Legacy exchange-count window: the last ``limit`` collected exchanges
        whose collection tick is at or before ``at``, in (at, id) order."""
        if peer not in self.peers:
            raise Missing('录制内没有该来源')
        end = bisect_right(self.ticks.get(peer, ()), at)
        return self.by_peer[peer][max(0, end - limit):end]

    def batch_window(self, peer, at, limit):
        """Batch-slot window at tick ``at``.

        Returns ``(selected, evicted)`` batch descriptors in canonical batch
        order. Only batches whose first observation tick is at or before ``at``
        are visible; the newest ``limit`` batches occupy the window. Batch order
        is anchored to the first observed tick, so a later supplementary report
        never refreshes a batch's position and an evicted batch cannot jump back
        into the window.
        """
        if peer not in self.peers:
            raise Missing('录制内没有该来源')
        ordered = self.batches[peer]
        visible = [batch for batch in ordered if batch['first_at'] <= at]
        cut = max(0, len(visible) - limit)
        return visible[cut:], visible[:cut]
