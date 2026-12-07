from bisect import bisect_right
from collections import defaultdict

from .filtering import source_view
from .measurement import measure
from .values import Missing


class RecordingIndex:
    """Immutable recording-scoped ordering for exchanges and source windows.

    The index owns the recorded order only: peers are visited in recording
    roster order, each source keeps its exchanges in ``(at, id)`` order, and
    measurements are computed once.  It holds no replay or policy state, so a
    single index can back any number of independent readers and replays.
    """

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

    def window_end(self, peer, at, lower=0):
        """Position just past every exchange of ``peer`` collected by ``at``.

        ``lower`` is a previously observed end position.  A caller walking
        strictly increasing ticks may pass it to reuse the ordering prefix
        instead of searching from zero again.
        """
        if peer not in self.peers:
            raise Missing('录制内没有该来源')
        return bisect_right(self.ticks.get(peer, ()), at, lo=lower)

    def window_slice(self, peer, end, limit):
        """The last ``limit`` exchanges ending at a known window position."""
        return self.by_peer.get(peer, ())[max(0, end - limit):end]

    def window(self, peer, at, limit):
        return self.window_slice(peer, self.window_end(peer, at), limit)

    def windows(self):
        """Create an independent source-window access layer for this index."""
        return SourceWindows(self)


class SourceWindows:
    """Source-window access layer shared by ordered and arbitrary readers.

    Random lookups (``view`` and ``views``) are pure: they read the immutable
    index and a caller-supplied policy, so out-of-order, repeated, or
    cross-policy requests at a target tick return the same evidence as the
    matching tick of an ordered replay.  ``walk`` returns a separate mutable
    cursor whose state is owned by one ordered consumer; two replays over the
    same index never share it.
    """

    def __init__(self, index):
        self.index = index

    def view(self, peer, at, policy):
        end = self.index.window_end(peer, at)
        return source_view(self.index.peers[peer], at,
                           self.index.window_slice(peer, end, policy['window']), policy)

    def views(self, at, policy):
        return [self.view(peer, at, policy) for peer in self.index.peers]

    def walk(self, policy):
        return WindowWalk(self.index, policy)


class WindowWalk:
    """Sequential source-window cursor for one ordered replay.

    Each source keeps the end position reached at the previously observed
    tick.  Because replay ticks increase strictly, the next search starts at
    that position, reusing the recording order prefix.  The cursor is created
    by ``SourceWindows.walk`` and discarded with the replay that owns it; it
    is not stored in the replay result and is never shared between replays.
    A backwards lookup falls back to a pure read without moving the cursor,
    so even mixed use still answers the requested tick exactly.
    """

    def __init__(self, index, policy):
        self.index = index
        self.policy = policy
        self._ends = {peer: 0 for peer in index.peers}
        self._latest = None

    def view(self, peer, at):
        if self._latest is None or at >= self._latest:
            self._latest = at
            return self._advance(peer, at)
        return self._read(peer, at)

    def views(self, at):
        if self._latest is None or at >= self._latest:
            self._latest = at
            return [self._advance(peer, at) for peer in self.index.peers]
        return [self._read(peer, at) for peer in self.index.peers]

    def _advance(self, peer, at):
        end = self.index.window_end(peer, at, self._ends.get(peer, 0))
        if peer in self._ends:
            self._ends[peer] = end
        return self._window(peer, at, end)

    def _read(self, peer, at):
        return self._window(peer, at, self.index.window_end(peer, at))

    def _window(self, peer, at, end):
        return source_view(self.index.peers[peer], at,
                           self.index.window_slice(peer, end, self.policy['window']), self.policy)
