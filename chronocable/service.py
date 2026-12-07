from . import bundle, captures, drill_store, drills, evidence, gaps, reports, runs
from .canonical import fingerprint
from .compare import compare
from .filtering import source_view
from .indexing import RecordingIndex
from .policy import policy
from .quorum import decide
from .recording import recording
from .timeline import ticks
from .values import fields, integer


class Service:
    def __init__(self, store):
        self.store = store

    def ingest(self, raw):
        capture = recording(raw)
        with self.store.connect() as db:
            return {'id': captures.save_capture(db, capture), 'recording': capture}

    def list(self):
        with self.store.connect() as db:
            return captures.list_captures(db)

    def capture(self, key):
        with self.store.connect() as db:
            return captures.read_capture(db, fingerprint(key, '录制 ID'))

    def exchange(self, key, exchange):
        return RecordingIndex(self.capture(key)).exchange(exchange)

    def source(self, key, peer, at, raw_policy):
        index, at, parsed = self._at(key, at, raw_policy)
        return source_view(index, peer, at, parsed)

    def decision(self, key, at, raw_policy):
        index, at, parsed = self._at(key, at, raw_policy)
        return decide(index, at, parsed)

    def _at(self, key, at, raw_policy):
        capture = self.capture(key)
        at = integer(at, 0, capture['horizon'], '观测刻度')
        return RecordingIndex(capture), at, policy(raw_policy)

    def replay(self, key, raw_ticks, raw_policy):
        capture = self.capture(key)
        result = runs.assemble(key, RecordingIndex(capture), ticks(raw_ticks, capture['horizon']), policy(raw_policy))
        with self.store.connect() as db:
            runs.save_run(db, result)
        return result

    def compare(self, key, raw_ticks, left_policy, right_policy):
        capture = self.capture(key)
        index = RecordingIndex(capture)
        timeline = ticks(raw_ticks, capture['horizon'])
        left = runs.assemble(key, index, timeline, policy(left_policy))
        right = runs.assemble(key, index, timeline, policy(right_policy))
        with self.store.connect() as db:
            runs.save_run(db, left)
            runs.save_run(db, right)
        return {'left': left['id'], 'right': right['id'], 'frames': compare(left['frames'], right['frames'])}

    def drill(self, key, raw_ticks, raw_policy, raw_plan):
        capture = self.capture(key)
        result, drill_capture, base_run, drill_run = drills.run_drill(
            capture, raw_ticks, raw_policy, raw_plan)
        with self.store.connect() as db:
            captures.save_capture(db, drill_capture)
            runs.save_run(db, base_run)
            runs.save_run(db, drill_run)
            drill_store.save_drill(db, result)
        return result

    def drill_run(self, key):
        with self.store.connect() as db:
            return drill_store.read_drill(db, fingerprint(key, '演练 ID'))

    def run(self, key):
        with self.store.connect() as db:
            return runs.read_run(db, fingerprint(key, '回放 ID'))

    def evidence(self, key, at):
        run = self.run(key)
        return evidence.explain(RecordingIndex(self.capture(run['capture'])), run, at)

    def gaps(self, key):
        return gaps.gaps(self.run(key)['frames'])

    def seal(self, key):
        run = self.run(key)
        return bundle.freeze(self.capture(run['capture']), run)

    def restore(self, raw):
        capture, run = bundle.verify(raw)
        with self.store.connect() as db:
            captures.save_capture(db, capture)
            runs.save_run(db, run)
        return {'capture': run['capture'], 'replay': run['id'], 'result_digest': run['result_digest']}

    def report(self, key):
        return reports.timeline_csv(self.run(key))
