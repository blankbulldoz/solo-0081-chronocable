"""慢调偏移校正轨迹导出的契约与性质测试。

运行：``python3 -m unittest discover -s tests -v`` 或
``python3 tests/test_trajectory.py``。
"""

from __future__ import annotations

import json
import random
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from chronocable import trajectory as tt  # noqa: E402
from chronocable.policy import DEFAULT  # noqa: E402
from chronocable.service import Service  # noqa: E402
from chronocable.store import Store  # noqa: E402


def demo_plan():
    return tt.demo_case()


class CanonicalThreeTickExample(unittest.TestCase):
    """题目指定的三相邻刻度：逐对能接上、全段接不上。"""

    def setUp(self):
        self.plan = demo_plan()

    def test_top_level_discriminators(self):
        plan = self.plan
        self.assertEqual(plan['schema'], tt.SCHEMA)
        self.assertEqual(plan['status'], 'blocked')
        self.assertEqual(plan['first_unreachable_tick'], 2)
        self.assertEqual(plan['breakpoint']['tick'], 2)
        self.assertEqual(plan['breakpoint']['reason'], 'no_reachable_correction')

    def test_prefix_trajectory_before_breakpoint(self):
        points = self.plan['trajectory']['points']
        self.assertEqual([p['tick'] for p in points], [0, 1])
        self.assertEqual([p['correction_x2'] for p in points], [0, 0])
        self.assertEqual([p['correction_us'] for p in points], [0.0, 0.0])
        # 断点前的轨迹仍然全部合法。
        self.assertTrue(self.plan['verification']['ok'])
        self.assertTrue(points[1]['within_frame'])
        self.assertEqual(points[1]['interval_x2'], [0, 4])
        self.assertEqual(points[1]['reachable_x2'], [0, 2])

    def test_pairwise_connectable_but_chain_not(self):
        pa = self.plan['breakpoint']['pairwise_adjacent']
        self.assertTrue(pa['pairwise_connectable'])
        self.assertEqual(pa['minimum_distance_x2'], 2)  # 2 μs -> 3 μs
        self.assertEqual(pa['bridge'], {
            'from_x2': 4, 'to_x2': 6, 'from_us': 2.0, 'to_us': 3.0,
            'step_x2': 2, 'within_budget_x2': 2})
        # 从固定起值传播到刻度 1 的可达走廊只有 [0,1] μs。
        self.assertEqual(self.plan['breakpoint']['previous_reachable_x2'], [0, 2])
        # 再扩一步只能到 x2=4（2 μs），够不到 [6,8]。
        self.assertEqual(self.plan['breakpoint']['reachable_window_x2'], [-2, 4])

    def test_frames_used_listing(self):
        ticks = [f['tick'] for f in self.plan['frames_used']]
        self.assertEqual(ticks, [1, 2])
        self.assertEqual(self.plan['frames_used'][1]['role'], 'breakpoint_frame')

    def test_verify_endpoint_style_ticks(self):
        rows = tt.check_ticks(self.plan, [0, 1])
        self.assertEqual([r['correction_x2'] for r in rows], [0, 0])
        self.assertTrue(all(r['rate_ok'] for r in rows))
        with self.assertRaises(tt.InputError):
            tt.value_at(self.plan, 2)  # 断点刻度不在可执行轨迹内


class SolvableAnticipation(unittest.TestCase):
    def test_minimal_viable_move_is_chosen(self):
        # 起 0；刻度1 允许 [0,10] μs；刻度2 必须恰为 10 μs；每刻 5 μs。
        plan = tt.request_to_plan({
            'handover_at': 0, 'applied_us': 0, 'max_step_us': 5,
            'frames': [{'at': 1, 'interval_us': [0, 10]},
                       {'at': 2, 'interval_us': [10, 10]}]})
        self.assertEqual(plan['status'], 'executable')
        self.assertEqual([p['correction_us'] for p in plan['trajectory']['points']],
                         [0.0, 5.0, 10.0])
        self.assertTrue(plan['verification']['ok'])
        legs = plan['trajectory']['legs']
        self.assertEqual([l['rule'] for l in legs],
                         ['balanced_quantized_ramp', 'balanced_quantized_ramp'])
        self.assertTrue(all(l['rate_ok'] for l in legs))
        # 任意中间整数刻度可复算。
        self.assertEqual(tt.value_at(plan, 1), 10)

    def test_hold_when_start_already_inside(self):
        plan = tt.plan_trajectory(
            handover_at=3, applied_x2=-2, max_step_x2=4,
            frames=[tt.Frame(tick=4, low_x2=-10, high_x2=10),
                    tt.Frame(tick=5, low_x2=0, high_x2=20)])
        # 起值 -1 μs 在帧@4 [-5,5] 内 -> 保持；帧@5 [0,10] 需要最小移动 2 x2。
        self.assertEqual(plan['status'], 'executable')
        self.assertEqual([p['correction_x2'] for p in plan['trajectory']['points']],
                         [-2, -2, 0])
        self.assertEqual(plan['trajectory']['segments'][-1]['kind'], 'move')


class DenseRateRule(unittest.TestCase):
    def test_balanced_steps_across_sparse_gap(self):
        plan = tt.plan_trajectory(
            handover_at=0, applied_x2=0, max_step_x2=2,
            frames=[{'at': 4, 'interval_x2': [8, 8]}])
        leg = plan['trajectory']['legs'][0]
        self.assertEqual(leg['balanced_steps_x2'], [2, 2, 2, 2])
        self.assertEqual([tt.value_at(plan, t) for t in range(5)], [0, 2, 4, 6, 8])
        rows = tt.check_ticks(plan, range(5))
        self.assertTrue(all(r['rate_ok'] for r in rows))
        self.assertEqual(leg['peak_rate_us_per_tick'], 1.0)

    def test_unbalanced_allocation_never_exceeds_bound(self):
        # D=5 x2, gap=3, S=2：均衡步 [2,2,1]，峰值 2 == 上限。
        steps = tt._balanced_steps(5, 3)
        self.assertEqual(steps, [2, 2, 1])
        self.assertLessEqual(max(map(abs, steps)), 2)
        self.assertEqual(sum(steps), 5)

    def test_cumulative_formula_matches_materialized_steps(self):
        rng = random.Random(20261207)
        for _ in range(200):
            delta = rng.randint(-50, 50)
            gap = rng.randint(1, 20)
            steps = tt._balanced_steps(delta, gap)
            self.assertEqual(sum(steps), delta)
            for k in range(gap + 1):
                self.assertEqual(tt._cumulative_delta(delta, gap, k), sum(steps[:k]))

    def test_large_gap_uses_math_rule_not_dense_list(self):
        plan = tt.plan_trajectory(
            handover_at=0, applied_x2=0, max_step_x2=1,
            frames=[{'at': 10_000_000, 'interval_x2': [2_000_000, 2_000_000]}])
        self.assertEqual(plan['status'], 'executable')
        leg = plan['trajectory']['legs'][0]
        self.assertIsNone(leg['balanced_steps_x2'])  # 大跨度不物化步序列
        self.assertEqual(leg['peak_dense_step_x2'], 1)
        self.assertEqual(tt.value_at(plan, 1_000_000), 1_000_000)
        self.assertEqual(tt.value_at(plan, 3_000_000), 2_000_000)
        self.assertEqual(tt.value_at(plan, 10_000_000), 2_000_000)
        self.assertTrue(plan['verification']['ok'])

    def test_rate_zero_freezes(self):
        plan = tt.request_to_plan({
            'handover_at': 0, 'applied_us': 0, 'max_step_us': 0,
            'frames': [{'at': 1, 'interval_us': [0.5, 1]}]})
        self.assertEqual(plan['status'], 'blocked')
        self.assertEqual(plan['first_unreachable_tick'], 1)
        self.assertEqual([p['tick'] for p in plan['trajectory']['points']], [0])

    def test_negative_direction(self):
        plan = tt.plan_trajectory(
            handover_at=10, applied_x2=10, max_step_x2=3,
            frames=[{'at': 12, 'interval_x2': [-4, -4]}])
        # 总 delta=-14，gap=2，预算 6 -> 不可达（-10-6=-16 < -4? 实际窗口
        # [4,16]? 从 10 扩 ±6 => [4,16]，与 {-4} 不交）。
        self.assertEqual(plan['status'], 'blocked')
        plan2 = tt.plan_trajectory(
            handover_at=10, applied_x2=10, max_step_x2=8,
            frames=[{'at': 12, 'interval_x2': [-4, -4]}])
        self.assertEqual(plan2['status'], 'executable')
        self.assertEqual(plan2['trajectory']['points'][-1]['correction_x2'], -4)
        self.assertEqual([tt.value_at(plan2, t) for t in (10, 11, 12)], [10, 3, -4])


class HandoverFrame(unittest.TestCase):
    def test_start_outside_handover_frame_is_origin_breakpoint(self):
        plan = tt.plan_trajectory(
            handover_at=5, applied_x2=0, max_step_x2=2,
            frames=[{'at': 5, 'interval_x2': [10, 20]},
                    {'at': 6, 'interval_x2': [10, 20]}])
        self.assertEqual(plan['status'], 'blocked')
        self.assertEqual(plan['first_unreachable_tick'], 5)
        self.assertEqual(plan['breakpoint']['reason'], 'applied_outside_handover_frame')
        self.assertTrue(plan['verification']['ok'])
        ticks_used = [f['tick'] for f in plan['frames_used']]
        self.assertEqual(ticks_used, [5])  # 断点即接手帧；后续帧未参与

    def test_start_inside_handover_frame(self):
        plan = tt.plan_trajectory(
            handover_at=5, applied_x2=12, max_step_x2=1,
            frames=[{'at': 5, 'interval_x2': [10, 20]},
                    {'at': 6, 'interval_x2': [10, 20]}])
        self.assertEqual(plan['status'], 'executable')
        self.assertEqual(plan['trajectory']['points'][0]['interval_x2'], [10, 20])
        self.assertTrue(plan['trajectory']['points'][0]['within_frame'])


class InputContract(unittest.TestCase):
    def test_us_must_be_half_microsecond_grid(self):
        with self.assertRaises(tt.InputError):
            tt.us_to_x2(0.25, '测试量')
        self.assertEqual(tt.us_to_x2(2.5, '测试量'), 5)
        with self.assertRaises(tt.InputError):
            tt.request_to_plan({'handover_at': 0, 'applied_us': 0.1,
                                'max_step_us': 1, 'frames': []})

    def test_missing_required_fields(self):
        with self.assertRaises(tt.InputError):
            tt.request_to_plan({'handover_at': 0})
        with self.assertRaises(tt.InputError):
            tt.request_to_plan({'handover_at': 0, 'applied_us': 0, 'max_step_us': 1,
                                'frames': 'nope'})

    def test_reject_earlier_frame_and_duplicate_tick(self):
        with self.assertRaises(tt.InputError):
            tt.plan_trajectory(handover_at=5, applied_x2=0, max_step_x2=1,
                               frames=[{'at': 4, 'interval_x2': [0, 1]}])
        with self.assertRaises(tt.InputError):
            tt.plan_trajectory(handover_at=0, applied_x2=0, max_step_x2=1,
                               frames=[{'at': 1, 'interval_x2': [0, 1]},
                                       {'at': 1, 'interval_x2': [2, 3]}])

    def test_interval_rejects_reversed(self):
        with self.assertRaises(tt.InputError):
            tt.interval_from_raw([4, 2], '区间')


class BruteForceOracle(unittest.TestCase):
    """对小规模随机链用独立的网格 BFS 核验断点刻度与可解性。"""

    def _oracle_first_bad(self, t0, c0, s, frames):
        # frames: [(t, lo, hi)]，含接手同刻帧可选；返回首个不可达帧下标(后期)
        reachable = {c0}
        prev_t = t0
        for i, (t, lo, hi) in enumerate(frames):
            budget = s * (t - prev_t)
            nxt = set()
            for x in reachable:
                for y in range(max(lo, x - budget), min(hi, x + budget) + 1):
                    nxt.add(y)
            if not nxt:
                return i, t
            reachable = nxt
            prev_t = t
        return None, None

    def test_random_chains_match_oracle(self):
        rng = random.Random(20261207)
        for case in range(300):
            t0 = rng.randint(0, 3)
            c0 = rng.randint(-6, 6)
            s = rng.choice([0, 1, 2, 3])
            n = rng.randint(1, 4)
            frames = []
            t = t0
            for _ in range(n):
                t += rng.randint(1, 3)
                a = rng.randint(-8, 8)
                b = a + rng.randint(0, 6)
                frames.append({'at': t, 'interval_x2': [a, b]})
            plan = tt.plan_trajectory(
                handover_at=t0, applied_x2=c0, max_step_x2=s, frames=frames)
            bad_i, bad_t = self._oracle_first_bad(t0, c0, s, [
                (f['at'], f['interval_x2'][0], f['interval_x2'][1]) for f in frames])
            if bad_t is None:
                self.assertEqual(plan['status'], 'executable', case)
                self.assertIsNone(plan['first_unreachable_tick'], case)
            else:
                self.assertEqual(plan['status'], 'blocked', case)
                self.assertEqual(plan['first_unreachable_tick'], bad_t,
                                 (case, bad_t, plan['first_unreachable_tick']))
            # 导出轨迹自身必须满足全部不变量。
            self.assertTrue(tt.verify_plan(plan)['ok'], case)
            for p in plan['trajectory']['points']:
                self.assertIsInstance(p['correction_x2'], int)
                if p['interval_x2'] is not None:
                    lo, hi = p['interval_x2']
                    self.assertTrue(lo <= p['correction_x2'] <= hi, case)
            # 稠密规则逐刻度速率核验（覆盖整个导出跨度）。
            if plan['trajectory']['points']:
                lo_t = plan['trajectory']['points'][0]['tick']
                hi_t = plan['trajectory']['points'][-1]['tick']
                rows = tt.check_ticks(plan, range(lo_t, hi_t + 1))
                self.assertTrue(all(r['rate_ok'] for r in rows), case)


class RunBackedIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.svc = Service(Store(Path(cls.tmp.name) / 't.sqlite3'))
        source = json.loads((ROOT / 'examples' / 'cutover.json').read_text(encoding='utf-8'))
        cls.capture = cls.svc.ingest(source)['id']
        cls.replay = cls.svc.replay(
            cls.capture, [1, 4, 8, 13, 17, 23, 24, 25, 29, 34, 40, 45], DEFAULT)

    def test_hold_handover_preserves_anchor_lineage_and_ends_at_loss(self):
        plan = self.svc.trajectory({
            'run': self.replay['id'], 'handover_at': 13,
            'applied_us': 0, 'max_step_us': 1})
        self.assertEqual(plan['status'], 'executable')
        self.assertEqual([p['tick'] for p in plan['trajectory']['points']], [13, 17])
        hold = next(f for f in plan['frames_used'] if f['tick'] == 13)
        self.assertEqual(hold['frame_kind'], 'hold_anchor')
        self.assertEqual(hold['anchor_tick'], 8)
        self.assertEqual(hold['anchor_sources'], ['ford', 'mole', 'reed'])
        self.assertEqual(plan['segment']['terminator']['tick'], 23)
        self.assertEqual(plan['segment']['end_reason'], 'loss_of_sync')
        self.assertIn('重新提供起值', plan['note'])

    def test_late_lock_segment_ends_at_final_unsync(self):
        plan = self.svc.trajectory({
            'run': self.replay['id'], 'handover_at': 25,
            'applied_x2': 0, 'max_step_x2': 2})
        self.assertEqual([p['tick'] for p in plan['trajectory']['points']], [25, 29, 34])
        self.assertEqual(plan['segment']['terminator']['tick'], 40)

    def test_handover_without_interval_is_rejected(self):
        with self.assertRaises(tt.InputError):
            self.svc.trajectory({'run': self.replay['id'], 'handover_at': 23,
                                 'applied_us': 0, 'max_step_us': 1})

    def test_unknown_run_is_missing(self):
        from chronocable.values import Missing
        with self.assertRaises(Missing):
            self.svc.trajectory({'run': '0' * 64, 'handover_at': 13,
                                 'applied_us': 0, 'max_step_us': 1})

    def test_verify_service(self):
        plan = self.svc.trajectory({'run': self.replay['id'], 'handover_at': 13,
                                    'applied_us': 0, 'max_step_us': 1})
        checked = self.svc.trajectory_verify({'plan': plan, 'ticks': [13, 15, 17]})
        self.assertTrue(checked['verification']['ok'])
        self.assertEqual([r['tick'] for r in checked['ticks']], [13, 15, 17])

    def test_csv_export(self):
        plan = self.svc.trajectory({'run': self.replay['id'], 'handover_at': 13,
                                    'applied_us': 0, 'max_step_us': 1})
        csv_text = tt.trajectory_csv(plan)
        self.assertIn('tick,correction_us,correction_x2', csv_text)
        self.assertIn('13,0.0,0,0.0,26.0,0,52', csv_text)
        self.assertIn('hold_anchor,8,ford|mole|reed', csv_text)


if __name__ == '__main__':
    unittest.main(verbosity=2)
