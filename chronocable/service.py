from . import bundle, captures, evidence, gaps, reports, runs, trajectory
from .canonical import fingerprint
from .compare import compare
from .filtering import source_view
from .indexing import RecordingIndex
from .policy import policy
from .quorum import decide
from .recording import recording
from .timeline import ticks
from .values import InputError, integer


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

    def trajectory(self, raw):
        """导出慢调下游可执行的偏移校正轨迹。

        带 ``run`` 时从已封存回放的授时帧与原锚点谱系构造；否则按请求中
        显式给出的帧区间直接计算（题目三刻度反例走这条路径）。
        """
        if not isinstance(raw, dict):
            raise InputError('轨迹请求需为 JSON 对象')
        if raw.get('run') is not None:
            run = self.run(raw['run'])
            return trajectory.plan_from_run(
                run, raw.get('handover_at'),
                applied_x2=raw.get('applied_x2'), applied_us=raw.get('applied_us'),
                max_step_x2=raw.get('max_step_x2'), max_step_us=raw.get('max_step_us'))
        return trajectory.request_to_plan(raw)

    def trajectory_verify(self, raw):
        """对已导出轨迹核对调用方指定的任意中间刻度。"""
        if not isinstance(raw, dict) or not isinstance(raw.get('plan'), dict):
            raise InputError('核对请求需包含导出的 plan 对象')
        plan = raw['plan']
        if plan.get('schema') != trajectory.SCHEMA:
            raise InputError('plan 不是 chronocable 校正轨迹导出件')
        requested = raw.get('ticks', [])
        if not isinstance(requested, list) or len(requested) > 10000:
            raise InputError('ticks 需为至多 10000 个整数刻度的数组')
        try:
            verification = trajectory.verify_plan(plan)
            ticks = trajectory.check_ticks(plan, requested)
        except (KeyError, TypeError, IndexError) as exc:
            raise InputError(f'plan 结构不完整，无法复算：{exc}') from exc
        return {'verification': verification, 'ticks': ticks}
