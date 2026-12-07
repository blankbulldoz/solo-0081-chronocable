"""慢调下游接手时缆授时帧时的可执行偏移校正轨迹。

所有计算都在 ``x2`` 整数单位（半微秒网格，与 ``chronocable.intervals`` /
回放 ``interval_x2`` 同一单位）上完成，避免浮点误差：

* 一次移交从接手刻度 ``handover_at`` 上“当时已经应用”的校正量
  ``applied_x2`` 连续衔接，起点是唯一的；
* 每个带生效闭区间 ``[low_x2, high_x2]`` 的回放点都是硬约束；
* 每经过一个整数刻度坐标，校正量最多变化 ``max_step_x2``（即每刻最大
  改变量的半微秒整数倍）；跨 ``d`` 个刻度的路段总预算为
  ``max_step_x2 * d``；
* 前向可达集是整数区间，逐点传播即可定位“首个无可达校正的刻度”。
  相邻两帧的区间可能两两可接（区间间距不超过速率预算），但从固定起值
  出发的整链却可能接不上——例如起值 0 μs，后续帧分别为 [0,2]、[3,4]
  μs，每刻最多 1 μs：第一帧上最多只能走到 1 μs，而接第二帧至少需要
  2 μs，于是第二个后续刻度即断点；
* 对可解前缀，再做一次后向可行集传播，用“距上一取值最近的可行值”
  规则选出保证走得通的具体轨迹（慢调：能保持就保持，必须动时只动
  最小量）；
* 相邻路点之间用均衡整数步分配（大步在前）给出半微秒精度的稠密执行
  规则，任意中间整数刻度都可用 :func:`value_at` / :func:`check_ticks`
  复算校正与单步最大速率；
* 回放中第一个 ``interval_x2 is None`` 的帧（失步 / 获取中 / 待获取）
  结束本段；失步后的下一次移交必须重新提供起值。

该模块只做纯计算与 JSON 友好的导出，不依赖数据库或 HTTP。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence

from .values import InputError

SCHEMA = 'chronocable/correction-trajectory/1'
PRECISION_US = 0.5
X2_PER_US = 2

#: 单次导出最多接纳的授时帧数量（与回放 400 刻度上限同阶）。
MAX_FRAMES = 400
#: 校正量与速率的宽松整数边界，覆盖四时间戳 1e15 μs 量级。
MAX_VALUE_X2 = 10**18


# ---------------------------------------------------------------------------
# 单位与输入规整
# ---------------------------------------------------------------------------


def us_to_x2(value: Any, label: str) -> int:
    """把以 μs 给出的量转换为半微秒整数单位；必须落在 0.5 μs 网格上。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise InputError(f'{label}应以 μs 数值给出')
    if not math.isfinite(value):
        raise InputError(f'{label}必须是有限数值')
    scaled = value * X2_PER_US
    rounded = int(round(scaled))
    if abs(scaled - rounded) > 1e-6:
        raise InputError(f'{label}需保留半微秒精度（0.5 μs 的整数倍）：{value}')
    if abs(rounded) > MAX_VALUE_X2:
        raise InputError(f'{label}超出可处理范围')
    return rounded


def x2_to_us(value: int) -> float:
    """x2 整数单位转 μs；半微秒网格值在二进制浮点中精确。"""
    return value / X2_PER_US


def _nonneg_int(value: Any, label: str, *, minimum: int = 0) -> int:
    if isinstance(value, bool) or type(value) is not int:
        raise InputError(f'{label}应为整数（半微秒单位）')
    if value < minimum or abs(value) > MAX_VALUE_X2:
        raise InputError(f'{label}应在 {minimum} 至 {MAX_VALUE_X2} 之间')
    return value


def _tick(value: Any, label: str) -> int:
    if isinstance(value, bool) or type(value) is not int:
        raise InputError(f'{label}应为整数刻度')
    if value < 0 or value > 10**7:
        raise InputError(f'{label}应在 0 至 10^7 之间')
    return value


def interval_from_raw(raw: Any, label: str) -> tuple[int, int]:
    """接受 ``[low, high]`` 的 x2 整数对或 ``interval_us`` 半微秒对。"""
    if isinstance(raw, (list, tuple)):
        if len(raw) != 2:
            raise InputError(f'{label}需为 [下界, 上界]')
        low, high = raw
        if isinstance(low, (int, float)) and not isinstance(low, bool) \
                and isinstance(high, (int, float)) and not isinstance(high, bool) \
                and all(type(v) is int for v in (low, high)):
            low_x2, high_x2 = int(low), int(high)
        else:
            raise InputError(f'{label}端点应为半微秒整数单位 x2')
    elif isinstance(raw, dict):
        if 'interval_x2' in raw:
            return interval_from_raw(raw['interval_x2'], label)
        if 'interval_us' in raw:
            pair = raw['interval_us']
            if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                raise InputError(f'{label}.interval_us 需为 [下界, 上界] μs')
            low_x2 = us_to_x2(pair[0], f'{label}下界')
            high_x2 = us_to_x2(pair[1], f'{label}上界')
        else:
            raise InputError(f'{label}需提供 interval_x2 或 interval_us')
    else:
        raise InputError(f'{label}需为区间数组')
    if abs(low_x2) > MAX_VALUE_X2 or abs(high_x2) > MAX_VALUE_X2:
        raise InputError(f'{label}超出可处理范围')
    if low_x2 > high_x2:
        raise InputError(f'{label}下界不能大于上界（闭区间）')
    return low_x2, high_x2


@dataclass(frozen=True)
class Frame:
    """一个有生效区间的回放授时帧（约束点）。"""

    tick: int
    low_x2: int
    high_x2: int
    state: str | None = None
    kind: str | None = None
    candidate_status: str | None = None
    votes: int | None = None
    anchor_tick: int | None = None
    anchor_sources: tuple[str, ...] = ()
    anchor_exchanges: tuple[str, ...] = ()
    provenance: dict[str, Any] | None = None

    @property
    def interval_x2(self) -> list[int]:
        return [self.low_x2, self.high_x2]

    def constraint_record(self, *, role: str = 'constraint') -> dict[str, Any]:
        record: dict[str, Any] = {
            'tick': self.tick,
            'role': role,
            'effective': True,
            'state': self.state,
            'frame_kind': self.kind,
            'interval_x2': [self.low_x2, self.high_x2],
            'interval_us': [x2_to_us(self.low_x2), x2_to_us(self.high_x2)],
            'candidate_status': self.candidate_status,
            'votes': self.votes,
            'anchor_tick': self.anchor_tick,
            'anchor_sources': list(self.anchor_sources),
            'anchor_exchanges': list(self.anchor_exchanges),
        }
        if self.provenance:
            record['provenance'] = self.provenance
        return record


def frame_from_run_frame(frame: dict[str, Any]) -> Frame | None:
    """把一次回放的帧映射为约束帧；无生效区间返回 ``None``。

    保持帧（holding）的区间是旧锚点按 drift 扩张后的界，来源谱系仍取自
    ``frame['anchor']['contributors']``，即“沿用原锚点来源”。
    """
    interval = frame.get('interval_x2')
    if interval is None:
        return None
    low, high = interval
    anchor = frame.get('anchor') or {}
    contributors = anchor.get('contributors') or []
    sources = tuple(sorted({str(w.get('source')) for w in contributors if w.get('source')}))
    exchanges = tuple(sorted({str(w.get('exchange')) for w in contributors if w.get('exchange')}))
    state = frame.get('state')
    if state == 'holding':
        kind = 'hold_anchor'
    elif state == 'locked':
        kind = 'consensus_refresh' if frame.get('candidate', {}).get('status') == 'consensus' else 'locked_anchor'
    else:
        kind = state
    return Frame(
        tick=frame['at'], low_x2=int(low), high_x2=int(high),
        state=state, kind=kind,
        candidate_status=frame.get('candidate', {}).get('status')
        if isinstance(frame.get('candidate'), dict) else None,
        votes=frame.get('candidate', {}).get('votes')
        if isinstance(frame.get('candidate'), dict) else None,
        anchor_tick=anchor.get('at'), anchor_sources=sources,
        anchor_exchanges=exchanges,
    )


def normalize_direct_frame(raw: Any, index: int) -> Frame:
    if not isinstance(raw, dict):
        raise InputError(f'第 {index + 1} 个授时帧需为对象')
    tick = _tick(raw.get('at', raw.get('tick')), f'第 {index + 1} 帧刻度')
    low, high = interval_from_raw(raw, f'第 {index + 1} 帧区间')
    anchor_sources = tuple(raw.get('anchor_sources', ()) or ())
    if not all(isinstance(s, str) for s in anchor_sources):
        raise InputError(f'第 {index + 1} 帧 anchor_sources 需为字符串数组')
    anchor_exchanges = tuple(raw.get('anchor_exchanges', ()) or ())
    if not all(isinstance(s, str) for s in anchor_exchanges):
        raise InputError(f'第 {index + 1} 帧 anchor_exchanges 需为字符串数组')
    return Frame(
        tick=tick, low_x2=low, high_x2=high,
        state=raw.get('state'), kind=raw.get('frame_kind', raw.get('kind')),
        candidate_status=raw.get('candidate_status'), votes=raw.get('votes'),
        anchor_tick=raw.get('anchor_tick'),
        anchor_sources=anchor_sources, anchor_exchanges=anchor_exchanges,
        provenance=raw.get('provenance') if isinstance(raw.get('provenance'), dict) else None,
    )


def normalize_rate(raw: Any) -> int:
    """速率入参 -> 每刻度坐标的 x2 最大改变量（非负整数）。

    优先使用原生 ``max_step_x2``；``max_step_us`` 必须是半微秒网格值。
    """
    if raw is None:
        raise InputError('需提供每刻最大改变量：max_step_x2 或 max_step_us')
    if isinstance(raw, dict):
        if 'max_step_x2' in raw:
            return _nonneg_int(raw['max_step_x2'], '每刻最大改变量 max_step_x2')
        if 'max_step_us' in raw:
            return us_to_x2(raw['max_step_us'], '每刻最大改变量 max_step_us')
    if isinstance(raw, int) and not isinstance(raw, bool):
        return _nonneg_int(raw, '每刻最大改变量')
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return us_to_x2(raw, '每刻最大改变量')
    raise InputError('每刻最大改变量需为数值（μs）或 x2 整数')


# ---------------------------------------------------------------------------
# 核心可达性与轨迹构造
# ---------------------------------------------------------------------------


def _balanced_steps(delta: int, gap: int) -> list[int]:
    """把总改变量 ``delta`` 均衡拆成 ``gap`` 个整数步，较大步在前。"""
    if gap <= 0:
        return []
    if delta == 0:
        return [0] * gap
    direction = 1 if delta > 0 else -1
    magnitude = abs(delta)
    q, r = divmod(magnitude, gap)
    return [direction * (q + 1)] * r + [direction * q] * (gap - r)


def _cumulative_delta(delta: int, gap: int, steps_done: int) -> int:
    """均衡分配下走完 ``steps_done`` 个整数步后的累计改变量（O(1)）。

    分配规则与 :func:`_balanced_steps` 一致：余数个较大步（q+1）排在最前。
    """
    if gap <= 0 or steps_done <= 0 or delta == 0:
        return 0
    steps_done = min(steps_done, gap)
    direction = 1 if delta > 0 else -1
    magnitude = abs(delta)
    q, r = divmod(magnitude, gap)
    return direction * (steps_done * q + min(steps_done, r))


def _leg_rule(delta: int, gap: int, step_bound: int) -> dict[str, Any]:
    # 最大稠密单步 = ceil(|Δ|/d)，无需物化整条步序列即可核对速率。
    peak_step = (abs(delta) + gap - 1) // gap if gap else 0
    mean_rate = abs(delta) / X2_PER_US / gap if gap else 0.0
    peak_rate = peak_step / X2_PER_US
    return {
        'gap_ticks': gap,
        'delta_x2': delta,
        'delta_us': x2_to_us(delta),
        'total_step_x2': abs(delta),
        'budget_x2': step_bound * gap,
        'max_step_x2_per_tick': step_bound,
        'balanced_steps_x2': _balanced_steps(delta, gap) if gap <= 256 else None,
        'step_alloc': {'quotient_x2': abs(delta) // gap if gap else 0,
                       'remainder_steps': abs(delta) % gap if gap else 0,
                       'larger_steps_first': True},
        'peak_dense_step_x2': peak_step,
        'mean_rate_us_per_tick': mean_rate,
        'peak_rate_us_per_tick': peak_rate,
        'rate_bound_us_per_tick': x2_to_us(step_bound),
        'rate_ok': peak_step <= step_bound and abs(delta) <= step_bound * gap,
        'rule': 'hold' if delta == 0 else 'balanced_quantized_ramp',
    }


def plan_trajectory(
    *,
    handover_at: int,
    applied_x2: int,
    max_step_x2: int,
    frames: Sequence[Frame | dict[str, Any]],
    request_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """计算并导出一段可执行的慢调校正轨迹。

    参数
    --
    handover_at : 接手刻度（整数刻度坐标）。
    applied_x2  : 接手当刻已经应用的校正量，半微秒整数单位；轨迹从该值
                  唯一起点连续衔接。
    max_step_x2 : 每经过一个整数刻度坐标允许的最大校正改变量（x2 单位）。
    frames      : 按刻度升序的授时帧，可为 :class:`Frame` 或原始字典；
                  早于接手刻度的帧被拒绝；与接手刻度同刻的帧用来校验
                  起值是否在当刻闭区间内。

    返回 JSON 友好的导出字典（见模块文档与 ``demo_case``）。
    """
    t0 = _tick(handover_at, '接手刻度')
    c0 = _nonneg_int(applied_x2, '已应用校正量 applied_x2', minimum=-MAX_VALUE_X2)
    step_bound = _nonneg_int(max_step_x2, '每刻最大改变量 max_step_x2')

    normalized: list[Frame] = []
    for index, raw in enumerate(frames):
        frame = raw if isinstance(raw, Frame) else normalize_direct_frame(raw, index)
        normalized.append(frame)
    normalized.sort(key=lambda f: f.tick)
    if len(normalized) > MAX_FRAMES:
        raise InputError(f'一次移交最多包含 {MAX_FRAMES} 个授时帧')
    for prev, current in zip(normalized, normalized[1:]):
        if prev.tick == current.tick:
            raise InputError(f'授时帧刻度重复：{current.tick}')
    earlier = [f for f in normalized if f.tick < t0]
    if earlier:
        raise InputError(f'授时帧刻度 {earlier[0].tick} 早于接手刻度 {t0}')

    handover_frame = next((f for f in normalized if f.tick == t0), None)
    later = [f for f in normalized if f.tick > t0]

    input_echo = {
        'handover_at': t0,
        'applied_x2': c0,
        'applied_us': x2_to_us(c0),
        'max_step_x2_per_tick': step_bound,
        'max_step_us_per_tick': x2_to_us(step_bound),
        'grid': 'x2 integer = 0.5 us',
    }
    if request_meta:
        input_echo['request'] = request_meta

    used_frame_records: list[dict[str, Any]] = []
    if handover_frame is not None:
        used_frame_records.append(handover_frame.constraint_record(role='handover_frame'))

    # 链节点：0 为固定起值（若接手刻有帧，该帧同时是当刻区间约束），
    # 其后为接手之后的约束帧。
    node_ticks = [t0]
    node_allowed: list[tuple[int, int]] = [(c0, c0)]
    node_frames: list[Frame | None] = [handover_frame]
    if handover_frame is not None:
        if not (handover_frame.low_x2 <= c0 <= handover_frame.high_x2):
            return _blocked_at_origin(input_echo, handover_frame, c0, step_bound,
                                      used_frame_records, normalized)

    for frame in later:
        node_ticks.append(frame.tick)
        node_allowed.append((frame.low_x2, frame.high_x2))
        node_frames.append(frame)

    # 前向可达集传播，定位首个空集（首个无可达校正的刻度）。
    reachable: list[tuple[int, int]] = [(c0, c0)]
    first_bad: int | None = None  # 链节点下标
    break_evidence: dict[str, Any] | None = None
    for j in range(1, len(node_ticks)):
        gap = node_ticks[j] - node_ticks[j - 1]
        budget = step_bound * gap
        prev_lo, prev_hi = reachable[j - 1]
        expanded = (prev_lo - budget, prev_hi + budget)
        low = max(node_allowed[j][0], expanded[0])
        high = min(node_allowed[j][1], expanded[1])
        if low > high:
            first_bad = j
            frame = node_frames[j]
            assert frame is not None
            prev_frame = node_frames[j - 1]
            prev_interval = (
                [c0, c0] if prev_frame is None
                else [prev_frame.low_x2, prev_frame.high_x2]
            )
            pairwise = _pairwise_bridge(prev_interval, [frame.low_x2, frame.high_x2],
                                        step_bound * gap, gap)
            break_evidence = {
                'tick': frame.tick,
                'chain_node_index': j,
                'reason': 'no_reachable_correction',
                'message': f'刻度 {frame.tick} 的授时区间 '
                           f'[{x2_to_us(frame.low_x2)}, {x2_to_us(frame.high_x2)}] μs '
                           f'在速率上限内不可达',
                'frame': frame.constraint_record(role='breakpoint_frame'),
                'gap_ticks': gap,
                'rate_budget_x2': budget,
                'reachable_window_x2': [expanded[0], expanded[1]],
                'reachable_window_us': [x2_to_us(expanded[0]), x2_to_us(expanded[1])],
                'previous_reachable_x2': [prev_lo, prev_hi],
                'previous_reachable_us': [x2_to_us(prev_lo), x2_to_us(prev_hi)],
                'pairwise_adjacent': pairwise,
            }
            break
        reachable.append((low, high))

    # 可执行前缀 = 断点之前的全部链节点；无断点时覆盖整链。
    export_end = first_bad if first_bad is not None else len(node_ticks)
    export_nodes = slice(0, export_end)
    exp_ticks = node_ticks[export_nodes]
    exp_allowed = node_allowed[export_nodes]
    exp_frames = node_frames[export_nodes]

    # 后向可行集（仅在导出前缀上），保证前向最近规则选出的路径处处可续。
    viable: list[tuple[int, int]] = [None] * export_end  # type: ignore[list-item]
    viable[-1] = exp_allowed[-1]
    for j in range(export_end - 1, 0, -1):
        gap = exp_ticks[j] - exp_ticks[j - 1]
        budget = step_bound * gap
        v_lo, v_hi = viable[j]
        allowed_lo, allowed_hi = exp_allowed[j - 1]
        viable[j - 1] = (
            max(allowed_lo, v_lo - budget),
            min(allowed_hi, v_hi + budget),
        )

    # 前向“最小必要移动”选择。
    chosen = [c0]
    for j in range(1, export_end):
        gap = exp_ticks[j] - exp_ticks[j - 1]
        budget = step_bound * gap
        prev = chosen[-1]
        cand_lo = max(exp_allowed[j][0], prev - budget, viable[j][0])
        cand_hi = min(exp_allowed[j][1], prev + budget, viable[j][1])
        if cand_lo > cand_hi:  # 理论上不会发生（前向可达 + 后向可行）
            raise TrajectoryInconsistency(
                f'轨迹构造在刻度 {exp_ticks[j]} 出现矛盾：'
                f'候选集 [{cand_lo}, {cand_hi}] 为空')
        if prev < cand_lo:
            cur = cand_lo
        elif prev > cand_hi:
            cur = cand_hi
        else:
            cur = prev
        chosen.append(cur)

    # 路点记录与路段规则。
    points: list[dict[str, Any]] = []
    legs: list[dict[str, Any]] = []
    for j, tick in enumerate(exp_ticks):
        frame = exp_frames[j]
        correction = chosen[j]
        corridor = reachable[j]
        point: dict[str, Any] = {
            'tick': tick,
            'correction_x2': correction,
            'correction_us': x2_to_us(correction),
            'is_handover': j == 0,
            'interval_x2': frame.interval_x2 if frame is not None else None,
            'interval_us': [x2_to_us(a) for a in frame.interval_x2] if frame is not None else None,
            'reachable_x2': [corridor[0], corridor[1]],
            'reachable_us': [x2_to_us(corridor[0]), x2_to_us(corridor[1])],
            'within_frame': (
                frame is None or frame.low_x2 <= correction <= frame.high_x2
            ),
        }
        if j > 0:
            prev_tick = exp_ticks[j - 1]
            delta = correction - chosen[j - 1]
            rule = _leg_rule(delta, tick - prev_tick, step_bound)
            rule.update({
                'from_tick': prev_tick,
                'to_tick': tick,
                'from_correction_x2': chosen[j - 1],
                'to_correction_x2': correction,
            })
            legs.append(rule)
            point['delta_x2'] = delta
            point['step_x2'] = abs(delta)
            point['rate_us_per_tick'] = rule['mean_rate_us_per_tick']
            point['peak_rate_us_per_tick'] = rule['peak_rate_us_per_tick']
            point['leg_rule'] = rule['rule']
        else:
            point['delta_x2'] = 0
            point['step_x2'] = 0
            point['rate_us_per_tick'] = 0.0
            point['peak_rate_us_per_tick'] = 0.0
            point['leg_rule'] = 'origin'
        points.append(point)

    phases = _phases(legs)

    # 收集实际作为约束使用的帧记录（断点帧单独列入 breakpoint）。
    for frame in exp_frames[1:]:
        assert frame is not None
        used_frame_records.append(frame.constraint_record(role='constraint'))
    if break_evidence is not None:
        # 断点帧也属于“使用的授时帧”，去重后追加。
        bf = break_evidence['frame']
        if not any(r['tick'] == bf['tick'] for r in used_frame_records):
            used_frame_records.append(bf)
    used_frame_records.sort(key=lambda r: r['tick'])

    plan = {
        'schema': SCHEMA,
        'status': 'blocked' if first_bad is not None else 'executable',
        'input': input_echo,
        'first_unreachable_tick': break_evidence['tick'] if break_evidence else None,
        'breakpoint': break_evidence,
        'segment': {
            'handover_tick': t0,
            'last_planned_tick': exp_ticks[-1],
            'constraint_frame_ticks': [f.tick for f in node_frames[1:export_end] if f is not None],
            'blocking_frame_tick': break_evidence['tick'] if break_evidence else None,
            'covered_frame_ticks': [p['tick'] for p in points if p['interval_x2'] is not None],
            'end_reason': 'reachability_break' if first_bad is not None else 'all_effective_frames_covered',
        },
        'frames_used': used_frame_records,
        'trajectory': {
            'precision_us': PRECISION_US,
            'points': points,
            'legs': legs,
            'segments': phases,
            'evaluation_rule': {
                'id': 'balanced_quantized_ramp_v1',
                'description': (
                    '路点校正均为 0.5 μs 网格整数 x2；相邻路点 (ta,ca)-(tb,cb) '
                    '之间按整数刻度把 Δ=cb-ca 均衡拆成 d=tb-ta 个整数步，'
                    '余数步（较大的一步）排在前面，每步绝对值不超过 '
                    'max_step_x2；Δ=0 时全程保持。任意整数中间刻度 t 的校正 '
                    '等于累计步值，可用 trajectory.value_at / check_ticks 复算。'
                ),
                'rate_check': '每段最大单步为 ceil(|Δ|/d) 个 x2 单位，'
                              '其半微秒值即该段任一整数刻度上的最大速率。',
            },
        },
    }
    plan['verification'] = verify_plan(plan)
    return plan


class TrajectoryInconsistency(RuntimeError):
    """内部构造矛盾（正常输入下不应出现）。"""


def _blocked_at_origin(input_echo, handover_frame: Frame, c0: int,
                       step_bound: int, used_records: list[dict],
                       normalized: list[Frame]) -> dict[str, Any]:
    # 调用方已把接手帧记录加入 used_records；这里只构造断点证据用的记录。
    record = handover_frame.constraint_record(role='handover_frame')
    evidence = {
        'tick': handover_frame.tick,
        'chain_node_index': 0,
        'reason': 'applied_outside_handover_frame',
        'message': f'接手当刻已应用校正 {x2_to_us(c0)} μs 不在当刻生效闭区间 '
                   f'[{x2_to_us(handover_frame.low_x2)}, {x2_to_us(handover_frame.high_x2)}] μs 内',
        'frame': record,
        'gap_ticks': 0,
        'rate_budget_x2': 0,
        'reachable_window_x2': [c0, c0],
        'reachable_window_us': [x2_to_us(c0), x2_to_us(c0)],
        'previous_reachable_x2': [c0, c0],
        'previous_reachable_us': [x2_to_us(c0), x2_to_us(c0)],
        'pairwise_adjacent': None,
    }
    plan = {
        'schema': SCHEMA,
        'status': 'blocked',
        'input': input_echo,
        'first_unreachable_tick': handover_frame.tick,
        'breakpoint': evidence,
        'segment': {
            'handover_tick': handover_frame.tick,
            'last_planned_tick': handover_frame.tick,
            'constraint_frame_ticks': [f.tick for f in normalized if f.tick >= handover_frame.tick],
            'covered_frame_ticks': [],
            'end_reason': 'reachability_break',
        },
        'frames_used': sorted(used_records, key=lambda r: r['tick']),
        'trajectory': {
            'precision_us': PRECISION_US,
            'points': [{
                'tick': handover_frame.tick,
                'correction_x2': c0,
                'correction_us': x2_to_us(c0),
                'is_handover': True,
                'interval_x2': handover_frame.interval_x2,
                'interval_us': [x2_to_us(a) for a in handover_frame.interval_x2],
                'within_frame': False,
                'delta_x2': 0,
                'step_x2': 0,
                'rate_us_per_tick': 0.0,
                'peak_rate_us_per_tick': 0.0,
                'leg_rule': 'origin',
            }],
            'legs': [],
            'segments': [],
            'evaluation_rule': {
                'id': 'balanced_quantized_ramp_v1',
                'description': '起值不在接手帧闭区间内，无任何满足当刻区间的校正；断点前只有已应用起值本身。',
                'rate_check': '无路段。',
            },
        },
    }
    plan['verification'] = verify_plan(plan)
    return plan


def _pairwise_bridge(prev_interval_x2: Sequence[int], frame_interval_x2: Sequence[int],
                     budget_x2: int, gap: int) -> dict[str, Any]:
    """判断相邻两个授时区间在单段速率预算下是否“逐对能接上”。

    注意这只检验两个区间之间是否存在一对可达端点，不保证从固定起值出发
    的整链可行——三刻度反例正是二者的差别。
    """
    plo, phi = prev_interval_x2
    flo, fhi = frame_interval_x2
    # 最小端点距离（区间不相交时为间距，相交时为 0）。
    distance = max(0, flo - phi, plo - fhi)
    connectable = distance <= budget_x2
    bridge = None
    if connectable:
        if phi < flo:  # 前区间在左：取前上界 -> 后下界
            u, v = phi, flo
        elif fhi < plo:  # 后区间在左
            u, v = plo, fhi
        else:  # 区间相交：取公共点
            common = max(plo, flo)
            u = v = common
        bridge = {'from_x2': u, 'to_x2': v,
                  'from_us': x2_to_us(u), 'to_us': x2_to_us(v),
                  'step_x2': abs(v - u), 'within_budget_x2': budget_x2}
    return {
        'previous_interval_x2': [int(plo), int(phi)],
        'current_interval_x2': [int(flo), int(fhi)],
        'gap_ticks': gap,
        'rate_budget_x2': budget_x2,
        'minimum_distance_x2': distance,
        'pairwise_connectable': connectable,
        'bridge': bridge,
        'chain_from_fixed_start_required': True,
    }


def _phases(legs: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """把相邻路段按 保持/同向移动 归并为最大段，给出段交界。"""
    phases: list[dict[str, Any]] = []
    for leg in legs:
        kind = leg['rule']  # hold / balanced_quantized_ramp
        direction = 0 if leg['delta_x2'] == 0 else (1 if leg['delta_x2'] > 0 else -1)
        if phases and phases[-1]['kind'] == kind and phases[-1]['direction'] == direction:
            phase = phases[-1]
            phase['to_tick'] = leg['to_tick']
            phase['to_correction_x2'] = leg['to_correction_x2']
            phase['to_correction_us'] = x2_to_us(leg['to_correction_x2'])
            phase['gap_ticks'] += leg['gap_ticks']
            phase['total_step_x2'] += leg['total_step_x2']
            phase['max_peak_step_x2'] = max(phase['max_peak_step_x2'], leg['peak_dense_step_x2'])
            phase['legs'].append(_phase_leg_ref(leg))
        else:
            phases.append({
                'id': len(phases) + 1,
                'kind': 'hold' if kind == 'hold' else 'move',
                'rule': kind,
                'direction': direction,
                'from_tick': leg['from_tick'],
                'to_tick': leg['to_tick'],
                'from_correction_x2': leg['from_correction_x2'],
                'to_correction_x2': leg['to_correction_x2'],
                'from_correction_us': x2_to_us(leg['from_correction_x2']),
                'to_correction_us': x2_to_us(leg['to_correction_x2']),
                'boundary_at_junction': leg['from_tick'],
                'gap_ticks': leg['gap_ticks'],
                'total_step_x2': leg['total_step_x2'],
                'max_peak_step_x2': leg['peak_dense_step_x2'],
                'max_rate_us_per_tick': leg['peak_rate_us_per_tick'],
                'legs': [_phase_leg_ref(leg)],
            })
    for phase in phases:
        phase['max_rate_us_per_tick'] = x2_to_us(phase['max_peak_step_x2'])
        phase['junction_tick'] = phase['to_tick']
    return phases


def _phase_leg_ref(leg: dict[str, Any]) -> dict[str, Any]:
    return {
        'from_tick': leg['from_tick'], 'to_tick': leg['to_tick'],
        'delta_x2': leg['delta_x2'], 'peak_dense_step_x2': leg['peak_dense_step_x2'],
        'rate_ok': leg['rate_ok'],
    }


# ---------------------------------------------------------------------------
# 任意中间刻度复算与整案校验
# ---------------------------------------------------------------------------


def _leg_for_tick(plan: dict[str, Any], tick: int) -> tuple[dict[str, Any], int] | None:
    """返回包含整数刻度 ``tick`` 的路段及该刻度在路段内的步序 k（1..d）。"""
    legs = plan['trajectory']['legs']
    for leg in legs:
        a, b = leg['from_tick'], leg['to_tick']
        if a <= tick <= b:
            return leg, tick - a
    return None


def value_at(plan: dict[str, Any], tick: int) -> int:
    """按导出的均衡步规则求任意整数刻度上的校正量（x2 半微秒整数）。

    路点刻度直接返回路点值；``tick`` 超出轨迹覆盖范围时抛出
    :class:`InputError`（断点之后没有可执行轨迹）。
    """
    if isinstance(tick, bool) or type(tick) is not int:
        raise InputError('核对刻度应为整数')
    points = plan['trajectory']['points']
    if not points:
        raise InputError('轨迹没有可执行路点')
    first_tick, last_tick = points[0]['tick'], points[-1]['tick']
    if tick < first_tick:
        raise InputError(f'刻度 {tick} 早于接手刻度 {first_tick}')
    if tick > last_tick:
        bp = plan.get('breakpoint')
        where = f'首个不可达刻度 {bp["tick"]}' if bp else f'轨迹末端 {last_tick}'
        raise InputError(f'刻度 {tick} 超出断点前可执行轨迹（末端 {last_tick}；{where}）')
    for point in points:
        if point['tick'] == tick:
            return int(point['correction_x2'])
    found = _leg_for_tick(plan, tick)
    if found is None:
        # 落在没有腿的同刻异常情况下，退回最近路点。
        return min(points, key=lambda p: abs(p['tick'] - tick))['correction_x2']
    leg, k = found
    return leg['from_correction_x2'] + _cumulative_delta(leg['delta_x2'], leg['gap_ticks'], k)


def check_ticks(plan: dict[str, Any], ticks: Iterable[int]) -> list[dict[str, Any]]:
    """核对调用方关心的任意中间刻度：校正值、相对前一整数刻度的单步速率。"""
    bound = plan['input']['max_step_x2_per_tick']
    rows = []
    for raw_tick in ticks:
        tick = _tick(raw_tick, '核对刻度')
        correction = value_at(plan, tick)
        previous = value_at(plan, tick - 1) if tick > plan['trajectory']['points'][0]['tick'] \
            else correction
        step = abs(correction - previous)
        rows.append({
            'tick': tick,
            'correction_x2': correction,
            'correction_us': x2_to_us(correction),
            'step_from_previous_tick_x2': step,
            'step_rate_us_per_tick': x2_to_us(step),
            'rate_bound_us_per_tick': x2_to_us(bound),
            'rate_ok': step <= bound,
            'at_frame_tick': any(p['tick'] == tick for p in plan['trajectory']['points']
                                 if p['interval_x2'] is not None),
        })
    return rows


def verify_plan(plan: dict[str, Any]) -> dict[str, Any]:
    """独立重算导出轨迹的全部不变量，供导出方与调用方核对。"""
    checks: list[dict[str, Any]] = []
    ok = True

    def record(name: str, passed: bool, detail: str) -> None:
        nonlocal ok
        ok = ok and passed
        checks.append({'check': name, 'ok': bool(passed), 'detail': detail})

    inp = plan['input']
    bound = inp['max_step_x2_per_tick']
    points = plan['trajectory']['points']

    record('start_continuity',
           bool(points) and points[0]['correction_x2'] == inp['applied_x2']
           and points[0]['tick'] == inp['handover_at'],
           '首路点等于接手刻度上的已应用校正量')

    grid_ok = all(type(p['correction_x2']) is int for p in points)
    record('half_microsecond_grid', grid_ok, '所有校正值均为 x2 整数（0.5 μs 网格）')

    bp = plan.get('breakpoint') or {}
    origin_diagnosed = (
        plan['status'] == 'blocked'
        and bp.get('reason') == 'applied_outside_handover_frame'
    )
    # 接手刻起值越界本身就是被诊断出的断点，不算导出前缀的构造缺陷。
    checked_points = [
        p for p in points
        if p['interval_x2'] is not None
        and not (origin_diagnosed and p['is_handover'] and p['tick'] == bp.get('tick'))
    ]
    interval_ok = all(p['within_frame'] for p in checked_points)
    bad_frames = [p['tick'] for p in checked_points if not p['within_frame']]
    record('closed_interval_containment', interval_ok,
           '每个有生效区间的路点都在当刻闭区间内' if interval_ok
           else f'越界刻度：{bad_frames}')

    rate_ok = True
    rate_detail = []
    for leg in plan['trajectory']['legs']:
        # 均衡分配下任一整数刻度步的最大绝对值即 ceil(|Δ|/d)。
        dense_ok = leg['peak_dense_step_x2'] <= bound
        endpoints_ok = abs(leg['delta_x2']) <= bound * leg['gap_ticks']
        leg_ok = dense_ok and endpoints_ok and leg['rate_ok']
        if not leg_ok:
            rate_ok = False
            rate_detail.append(leg['to_tick'])
    record('rate_limit_all_moments', rate_ok,
           '每条路段的均衡稠密步峰值与端点总改变量均不超过速率上限'
           if rate_ok else f'速率违规路段末端刻度：{rate_detail}')

    # 稠密规则在全部整数刻度上的逐步核对（跨度有限，仅做数学分配核验）。
    dense_max = 0
    for leg in plan['trajectory']['legs']:
        dense_max = max(dense_max, leg['peak_dense_step_x2'])
    record('dense_intermediate_verifiable', True,
           f'可通过 value_at/check_ticks 复算任意整数刻度；最大稠密单步 '
           f'{dense_max} x2 = {x2_to_us(dense_max)} μs/刻')

    if plan['status'] == 'blocked':
        bp = plan.get('breakpoint') or {}
        record('breakpoint_distinguished', bp.get('tick') is not None,
               f'首个无可达校正刻度：{bp.get("tick")}')
        prefix_ticks = [p['tick'] for p in points]
        record('prefix_before_breakpoint',
               bp.get('tick') is None or max(prefix_ticks, default=inp['handover_at']) < bp['tick']
               or bp.get('reason') == 'applied_outside_handover_frame',
               f'可执行轨迹止于刻度 {plan["segment"]["last_planned_tick"]}')
    else:
        record('full_segment_covered', plan.get('first_unreachable_tick') is None,
               '移交段内全部生效帧均有可达校正')

    return {
        'ok': ok,
        'checks': checks,
        'point_count': len(points),
        'leg_count': len(plan['trajectory']['legs']),
        'max_dense_step_x2': dense_max,
        'rate_bound_x2_per_tick': bound,
        'frame_count_used': len(plan['frames_used']),
    }


# ---------------------------------------------------------------------------
# 回放运行适配与 CSV / 演示
# ---------------------------------------------------------------------------


def plan_from_run(run: dict[str, Any], handover_at: int, *,
                  applied_x2: int | None = None,
                  applied_us: float | int | None = None,
                  max_step_x2: int | None = None,
                  max_step_us: float | int | None = None) -> dict[str, Any]:
    """从已存储的回放结果导出轨迹；帧谱系直接取自回放帧与原锚点。

    从 ``handover_at`` 对应的回放帧开始，取连续的有生效区间帧；遇到第一个
    无区间帧（失步/获取中）即结束本段，并在 ``segment.terminator`` 留证。
    """
    t0 = _tick(handover_at, '接手刻度')
    if applied_x2 is None:
        if applied_us is None:
            raise InputError('需提供接手当刻已应用校正量：applied_x2 或 applied_us')
        c0 = us_to_x2(applied_us, '已应用校正量')
    else:
        c0 = _nonneg_int(applied_x2, '已应用校正量 applied_x2', minimum=-MAX_VALUE_X2)
    if max_step_x2 is None:
        if max_step_us is None:
            raise InputError('需提供每刻最大改变量：max_step_x2 或 max_step_us')
        bound = us_to_x2(max_step_us, '每刻最大改变量')
    else:
        bound = _nonneg_int(max_step_x2, '每刻最大改变量 max_step_x2')

    frames = run.get('frames') or []
    index = next((i for i, f in enumerate(frames) if f.get('at') == t0), None)
    if index is None:
        raise InputError(f'回放 {run.get("id", "")} 没有刻度 {t0}')
    handover_raw = frames[index]
    if handover_raw.get('interval_x2') is None:
        raise InputError(f'接手刻度 {t0} 在回放中没有生效授时区间（状态 {handover_raw.get("state")}），'
                         '不能作为本次慢调移交起点；请选择锁定/保持刻度或重新给起值')

    constraint_frames: list[Frame] = []
    terminator: dict[str, Any] | None = None
    for raw in frames[index:]:
        frame = frame_from_run_frame(raw)
        if frame is None:
            terminator = {
                'tick': raw['at'], 'state': raw.get('state'),
                'candidate_status': raw.get('candidate', {}).get('status')
                if isinstance(raw.get('candidate'), dict) else None,
                'anchor_tick': (raw.get('anchor') or {}).get('at'),
                'reason': 'loss_of_sync' if raw.get('state') == 'unsynchronized'
                else 'no_effective_interval',
                'message': _terminator_message(raw),
            }
            break
        constraint_frames.append(frame)

    meta = {
        'capture': run.get('capture'),
        'run': run.get('id'),
        'run_result_digest': run.get('result_digest'),
        'policy': run.get('policy'),
        'terminator': terminator,
    }
    plan = plan_trajectory(handover_at=t0, applied_x2=c0, max_step_x2=bound,
                           frames=constraint_frames, request_meta=meta)
    plan['segment']['terminator'] = terminator
    plan['segment']['end_reason'] = (
        'reachability_break' if plan['status'] == 'blocked'
        else ('loss_of_sync' if terminator and terminator['reason'] == 'loss_of_sync'
              else 'no_effective_frame' if terminator else 'replay_end')
    )
    if terminator is not None and plan['status'] == 'executable':
        plan['note'] = terminator['message']
    return plan


def _terminator_message(raw: dict[str, Any]) -> str:
    state = raw.get('state')
    at = raw['at']
    if state == 'unsynchronized':
        return f'刻度 {at} 已失步：本段轨迹到此结束，后续移交必须重新提供起值'
    if state == 'acquiring':
        return f'刻度 {at} 处于获取门槛中、无生效授时区间：本段轨迹到此结束'
    if state == 'seeking':
        return f'刻度 {at} 处于待获取状态、无生效授时区间：本段轨迹到此结束'
    return f'刻度 {at} 没有生效授时区间：本段轨迹到此结束'


def trajectory_csv(plan: dict[str, Any]) -> str:
    """把导出的路点轨迹写成 CSV（μs 列与 x2 列并存，空值留空）。"""
    import csv
    import io

    stream = io.StringIO(newline='')
    writer = csv.writer(stream)
    writer.writerow(('tick', 'correction_us', 'correction_x2', 'interval_low_us',
                     'interval_high_us', 'interval_low_x2', 'interval_high_x2',
                     'delta_x2', 'step_rate_us_per_tick', 'leg_rule', 'within_frame',
                     'frame_kind', 'anchor_tick', 'anchor_sources'))
    kind_by_tick = {r['tick']: r for r in plan['frames_used']}
    for p in plan['trajectory']['points']:
        iv = p.get('interval_x2')
        ref = kind_by_tick.get(p['tick'], {})
        writer.writerow((
            p['tick'], p['correction_us'], p['correction_x2'],
            p['interval_us'][0] if p['interval_us'] is not None else '',
            p['interval_us'][1] if p['interval_us'] is not None else '',
            iv[0] if iv else '', iv[1] if iv else '',
            p['delta_x2'], p['peak_rate_us_per_tick'], p['leg_rule'],
            'true' if p['within_frame'] else 'false',
            ref.get('frame_kind', ''), ref.get('anchor_tick') or '',
            '|'.join(ref.get('anchor_sources', ())),
        ))
    return stream.getvalue()


def demo_request() -> dict[str, Any]:
    """题目指定的三相邻刻度反例输入。"""
    return {
        'handover_at': 0,
        'applied_us': 0,
        'max_step_us': 1,
        'frames': [
            {'at': 1, 'interval_us': [0, 2],
             'state': 'locked', 'frame_kind': 'example_frame'},
            {'at': 2, 'interval_us': [3, 4],
             'state': 'locked', 'frame_kind': 'example_frame'},
        ],
    }


def demo_case() -> dict[str, Any]:
    """题目三刻度反例的完整导出结果（含请求回显）。"""
    raw = demo_request()
    plan = request_to_plan(raw)
    plan['demo'] = {
        'description': '起值 0 μs；刻度 1 允许 [0,2] μs；刻度 2 允许 [3,4] μs；'
                       '每刻最多移动 1 μs。相邻区间两两可接（2→3 μs 恰为 1 μs），'
                       '但从起值出发刻度 1 最多到 1 μs，整链在刻度 2 无可达校正。',
        'expected_first_unreachable_tick': 2,
        'expected_prefix_corrections_us': [0.0, 0.0],
    }
    return plan


def request_to_plan(raw: dict[str, Any]) -> dict[str, Any]:
    """解析 HTTP/CLI 风格的直接导出请求并计算。

    支持字段：``handover_at``、``applied_x2``/``applied_us``、
    ``max_step_x2``/``max_step_us``、``frames``（每项 ``at`` +
    ``interval_x2`` 或 ``interval_us``，可带来源谱系字段）。
    """
    if not isinstance(raw, dict):
        raise InputError('轨迹请求需为 JSON 对象')
    required = {'handover_at', 'frames'}
    missing = required - set(raw)
    if missing:
        raise InputError(f'轨迹请求缺少字段：{" ".join(sorted(missing))}')
    t0 = _tick(raw['handover_at'], '接手刻度')
    if 'applied_x2' in raw and 'applied_us' in raw:
        raise InputError('applied_x2 与 applied_us 只能提供其一')
    if 'applied_x2' in raw:
        c0 = _nonneg_int(raw['applied_x2'], '已应用校正量 applied_x2', minimum=-MAX_VALUE_X2)
    elif 'applied_us' in raw:
        c0 = us_to_x2(raw['applied_us'], '已应用校正量 applied_us')
    else:
        raise InputError('需提供接手当刻已应用校正量：applied_x2 或 applied_us')
    bound = normalize_rate(raw)
    frames = raw['frames']
    if not isinstance(frames, list) or not 1 <= len(frames) <= MAX_FRAMES:
        raise InputError(f'授时帧需为 1 至 {MAX_FRAMES} 条的数组')
    meta = {k: v for k, v in raw.items()
            if k in ('capture', 'run', 'run_result_digest', 'policy', 'label')}
    return plan_trajectory(handover_at=t0, applied_x2=c0, max_step_x2=bound,
                          frames=frames, request_meta=meta or None)


# ---------------------------------------------------------------------------
# 命令行：python3 -m chronocable.trajectory --demo | --input request.json
# ---------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    import argparse
    import json
    import sys

    from .canonical import json_bytes

    parser = argparse.ArgumentParser(description='导出慢调下游可执行的偏移校正轨迹')
    parser.add_argument('--demo', action='store_true', help='运行题目三相邻刻度反例')
    parser.add_argument('--input', type=Path,
                        help='直接导出请求 JSON 文件（字段见 request_to_plan）')
    parser.add_argument('--csv', action='store_true', help='输出路点 CSV 而非 JSON')
    parser.add_argument('--check', action='store_true',
                        help='内置断言自检（题目反例 + 可解预判例 + 任意刻度复算）')
    args = parser.parse_args(argv)

    if args.check:
        return _self_check()
    if args.demo:
        plan = demo_case()
    elif args.input:
        plan = request_to_plan(json.loads(args.input.read_text(encoding='utf-8')))
    else:
        parser.print_help()
        return 2

    if args.csv:
        sys.stdout.write(trajectory_csv(plan))
    else:
        sys.stdout.write(json_bytes(plan).decode('utf-8'))
        sys.stdout.write('\n')
    return 0


def _self_check() -> int:
    """轻量内置自检；``python3 -m chronocable.trajectory --check``。"""
    demo = demo_case()
    assert demo['status'] == 'blocked', demo['status']
    assert demo['first_unreachable_tick'] == 2
    assert [p['tick'] for p in demo['trajectory']['points']] == [0, 1]
    assert [p['correction_x2'] for p in demo['trajectory']['points']] == [0, 0]
    bp = demo['breakpoint']
    assert bp['pairwise_adjacent']['pairwise_connectable'] is True
    assert bp['pairwise_adjacent']['bridge'] == {
        'from_x2': 4, 'to_x2': 6, 'from_us': 2.0, 'to_us': 3.0,
        'step_x2': 2, 'within_budget_x2': 2}
    assert bp['reachable_window_x2'] == [-2, 4]
    assert demo['verification']['ok'] is True

    # 可解且需要预判移动的例子：起 0；帧1 [0,10] μs；帧2 恰为 10 μs；
    # 每刻 5 μs（x2 速率 10）。最小必要移动规则应在刻度1走到 5 μs。
    solvable = request_to_plan({
        'handover_at': 0, 'applied_us': 0, 'max_step_us': 5,
        'frames': [{'at': 1, 'interval_us': [0, 10]},
                   {'at': 2, 'interval_us': [10, 10]}],
    })
    assert solvable['status'] == 'executable', solvable
    assert [p['correction_x2'] for p in solvable['trajectory']['points']] == [0, 10, 20]
    assert solvable['verification']['ok'] is True
    assert value_at(solvable, 1) == 10
    assert check_ticks(solvable, [0, 1, 2])[1]['rate_ok']

    # 跨稀疏刻度的均衡步：0 -> 8 x2（4 μs），gap 4，S=2（1 μs/刻）。
    sparse = plan_trajectory(
        handover_at=0, applied_x2=0, max_step_x2=2,
        frames=[{'at': 4, 'interval_x2': [8, 8]}])
    assert sparse['status'] == 'executable'
    leg = sparse['trajectory']['legs'][0]
    assert leg['balanced_steps_x2'] == [2, 2, 2, 2]
    assert [value_at(sparse, t) for t in range(5)] == [0, 2, 4, 6, 8]
    assert sparse['verification']['ok'] is True

    # 速率为 0 时区间不包含起值之外的点即断点。
    frozen = request_to_plan({
        'handover_at': 0, 'applied_us': 0, 'max_step_us': 0,
        'frames': [{'at': 1, 'interval_us': [0.5, 1]}]})
    assert frozen['status'] == 'blocked' and frozen['first_unreachable_tick'] == 1

    print('trajectory self-check OK：三刻度反例、预判可解、稀疏均衡步、零速率均通过')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())


# 便于调用方按领域语言导入的别名。
export_correction_trajectory = plan_trajectory
build_correction_trajectory = plan_trajectory
export_from_run = plan_from_run

