from . import bundle, captures, evidence, gaps, reports, runs
from .canonical import decode, fingerprint
from .compare import (acquisition_segments, align_two_sides, normalize_gaps,
                      parse_cross_body, compare)
from .filtering import source_view
from .indexing import RecordingIndex
from .paths import SIDE_EXAMPLES, TWO_SIDE_SCENARIO
from .policy import policy
from .quorum import decide
from .recording import recording
from .timeline import ticks
from .values import integer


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

    def compare_sides(self, raw):
        """两份录制的跨机房对照。

        每侧只用自己的原生回放刻度推进状态机；公共检查刻度仅进入对齐层，
        因此补充检查刻度不会改变任何一侧的回放结论或其内容地址。
        """
        request = parse_cross_body(raw)
        sides = {}
        for name in ('left', 'right'):
            spec = request['sides'][name]
            capture = self.capture(spec['capture'])
            index = RecordingIndex(capture)
            native_ticks = ticks(spec['ticks'], capture['horizon'])
            side_policy = policy(spec['policy'])
            gaps = normalize_gaps(spec['gaps'], capture['horizon'])
            run = runs.assemble(spec['capture'], index, native_ticks, side_policy)
            with self.store.connect() as db:
                runs.save_run(db, run)
            sides[name] = {
                'capture': spec['capture'],
                'run': run['id'],
                'label': capture['label'],
                'horizon': capture['horizon'],
                'ticks': native_ticks,
                'policy': side_policy,
                'shift': spec['shift'],
                'gaps': gaps,
                'segments': acquisition_segments(capture['horizon'], gaps),
                'frames': run['frames'],
            }
        alignment = align_two_sides(request['checks'], request['max_age'], sides)
        return {
            'checks': request['checks'],
            'max_age': request['max_age'],
            'sides': {
                name: {
                    'capture': side['capture'], 'run': side['run'], 'label': side['label'],
                    'horizon': side['horizon'], 'ticks': side['ticks'], 'policy': side['policy'],
                    'shift': side['shift'], 'gaps': side['gaps'], 'segments': side['segments'],
                    'frame_marks': [{'at': frame['at'], 'common_at': frame['at'] + side['shift'],
                                     'state': frame['state'], 'interval_x2': frame['interval_x2']}
                                    for frame in side['frames']],
                }
                for name, side in sides.items()
            },
            **alignment,
        }

    def two_side_example(self):
        scenario = decode(TWO_SIDE_SCENARIO.read_bytes())
        recordings = {name: decode(path.read_bytes()) for name, path in SIDE_EXAMPLES.items()}
        return {'scenario': scenario, 'recordings': recordings}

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
