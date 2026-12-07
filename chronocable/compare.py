"""对照复核视图。

``compare`` 是原有的同一份录制、同一组刻度、两套策略的逐点对照。

``align_two_sides`` 扩展到机房两侧的两份录制：每侧各自在自己的原生回放刻度上
推进授时状态，公共检查刻度只负责对齐展示。对齐时在同一采集段内借用检查位置
之前最近一个已经发生的原生帧；年龄超限、检查点落入已知缺口或借帧跨过缺口都
记为不可比，避免把迟到的观测当成更早的状态转变。
"""

from .values import InputError, array, fields, integer

# 公共时间轴坐标与原生刻度使用同一整数单位：common = native + shift。
SHIFT_LIMIT = 10**7
CHECK_LIMIT = 10**7
MAX_AGE_LIMIT = 10**7
GAP_LIMIT = 64

REASON_LABELS = {
    'outside_domain': '检查位置超出该侧录制的原生刻度范围',
    'no_reference': '同一采集段内此前没有已发生的原生帧',
    'in_gap': '公共检查映射到的原生刻度落入已知采集缺口',
    'crosses_gap': '最近的已发生原生帧位于缺口另一侧，借帧将跨过缺口',
    'too_old': '引用原生帧的年龄超过给定最大引用年龄',
}


def compare(left, right):
    changes = []
    for first, second in zip(left, right, strict=True):
        candidate_changed = any(first['candidate'][key] != second['candidate'][key]
                                for key in ('status', 'interval_x2', 'votes', 'peaks_x2'))
        state_changed = first['state'] != second['state']
        output_changed = first['interval_x2'] != second['interval_x2']
        changes.append({'at': first['at'], 'left': first, 'right': second,
                        'candidate_changed': candidate_changed, 'state_changed': state_changed,
                        'output_changed': output_changed})
    return changes


def parse_checks(raw):
    """校验公共检查刻度：1–400 个、范围内、严格递增的整数。"""
    rows = array(raw, 1, 400, '公共检查刻度')
    checks = [integer(value, -CHECK_LIMIT, CHECK_LIMIT, '公共检查刻度') for value in rows]
    if any(before >= after for before, after in zip(checks, checks[1:])):
        raise InputError('公共检查刻度必须严格递增')
    return checks


def normalize_gaps(raw, horizon):
    """校验并归并已知采集缺口。

    缺口是原生刻度上的闭整数区间 ``[start, end]``，表示该段刻度没有采集。
    重叠或首尾相接的缺口归并为同一个阻塞区间。
    """
    rows = array(raw, 0, GAP_LIMIT, '已知采集缺口')
    gaps = []
    for item in rows:
        if not isinstance(item, dict) or set(item) != {'start', 'end'}:
            raise InputError('每个采集缺口需包含且仅包含整数 start、end')
        start = integer(item['start'], 0, horizon, '缺口起点')
        end = integer(item['end'], 0, horizon, '缺口终点')
        if start > end:
            raise InputError('缺口起点不能晚于终点')
        gaps.append([start, end])
    gaps.sort()
    merged = []
    for start, end in gaps:
        if merged and start <= merged[-1]['end'] + 1:
            merged[-1]['end'] = max(merged[-1]['end'], end)
        else:
            merged.append({'start': start, 'end': end})
    return merged


def acquisition_segments(horizon, gaps):
    """把原生刻度域按缺口切成若干采集段（闭区间）。"""
    segments = []
    cursor = 0
    for gap in gaps:
        if cursor <= gap['start'] - 1:
            segments.append({'start': cursor, 'end': gap['start'] - 1})
        cursor = max(cursor, gap['end'] + 1)
    if cursor <= horizon:
        segments.append({'start': cursor, 'end': horizon})
    return segments


def gap_at(gaps, at):
    for gap in gaps:
        if gap['start'] <= at <= gap['end']:
            return gap
        if gap['start'] > at:
            break
    return None


def segment_at(segments, at):
    for segment in segments:
        if segment['start'] <= at <= segment['end']:
            return segment
        if segment['start'] > at:
            break
    return None


def _frame_view(frame):
    return {
        'ref_at': frame['at'],
        'state': frame['state'],
        'streak': frame['streak'],
        'interval_x2': frame['interval_x2'],
        'anchor': frame['anchor'],
        'anchor_age': frame['anchor_age'],
        'candidate': frame['candidate'],
    }


def resolve_reference(side, check_at, max_age):
    """为单个公共检查点解析一侧可借用的原生帧。

    返回的引用对象在可比时携带被引用帧的状态、生效区间、候选、原生刻度、
    映射后的公共位置和年龄；不可比时携带稳定的原因码与定位信息。
    """
    frames = side['frames']
    gaps = side['gaps']
    segments = side['segments']
    shift = side['shift']
    horizon = side['horizon']
    mapped = check_at - shift
    result = {'mapped_at': mapped, 'shift': shift}

    if mapped < 0 or mapped > horizon:
        return {**result, 'ok': False, 'reason': 'outside_domain'}

    gap = gap_at(gaps, mapped)
    if gap is not None:
        return {**result, 'ok': False, 'reason': 'in_gap', 'gap': dict(gap)}

    segment = segment_at(segments, mapped)
    result['segment'] = segment
    in_segment = [frame for frame in frames
                  if segment['start'] <= frame['at'] <= mapped]
    if in_segment:
        ref = in_segment[-1]  # 回放刻度严格递增，最后一个即最近已发生帧
        age = mapped - ref['at']
        view = _frame_view(ref)
        result.update(view)
        result.update({
            'common_at': ref['at'] + shift,
            'age': age,
            'max_age': max_age,
        })
        if age > max_age:
            return {**result, 'ok': False, 'reason': 'too_old'}
        result['ok'] = True
        return result

    past = [frame for frame in frames if frame['at'] <= mapped]
    if past:
        latest = past[-1]
        latest_segment = segment_at(segments, latest['at'])
        if latest_segment is not segment:
            # 最近的已发生帧不在检查点所在采集段：借用必然跨过缺口。
            crossed = next((dict(gap) for gap in gaps
                            if gap['end'] >= latest['at'] and gap['start'] <= mapped), None)
            return {**result, 'ok': False, 'reason': 'crosses_gap',
                    'ref_at': latest['at'], 'common_at': latest['at'] + shift,
                    'age': mapped - latest['at'], 'crossed_gap': crossed}
    return {**result, 'ok': False, 'reason': 'no_reference'}


def interval_diff(left, right):
    """两侧生效授时区间的差异（半微秒整数单位）；相等返回 None。"""
    if left is None and right is None:
        return None
    if left is None or right is None:
        return {'left': left, 'right': right, 'delta_low_x2': None, 'delta_high_x2': None,
                'one_sided': True}
    if left == right:
        return None
    return {'left': list(left), 'right': list(right),
            'delta_low_x2': left[0] - right[0], 'delta_high_x2': left[1] - right[1],
            'one_sided': False}


def merge_ranges(rows, predicate):
    """把检查序列中连续满足谓词的行归并为区间（端点是公共检查刻度）。

    每个区间附带 ``rows``，便于调用方聚合区间内的原因与侧别。
    """
    ranges = []
    current = None
    for row in rows:
        if predicate(row):
            if current is None:
                current = {'start_at': row['at'], 'end_at': row['at'], 'count': 1,
                           'indexes': [row['index']], 'rows': [row]}
            else:
                current['end_at'] = row['at']
                current['count'] += 1
                current['indexes'].append(row['index'])
                current['rows'].append(row)
        elif current is not None:
            ranges.append(current)
            current = None
    if current is not None:
        ranges.append(current)
    return ranges


def _first_divergence(row):
    def view(ref):
        return {'ref_at': ref.get('ref_at'), 'common_at': ref.get('common_at'),
                'age': ref.get('age'), 'state': ref.get('state'),
                'interval_x2': ref.get('interval_x2')}
    return {
        'at': row['at'], 'index': row['index'],
        'kinds': [kind for kind, flag in (('state', row['state_diverged']),
                                         ('interval', row['interval_diverged'])) if flag],
        'left': view(row['left']), 'right': view(row['right']),
    }


def align_two_sides(checks, max_age, sides):
    """对齐两侧回放，产出逐公共检查点的可比行、首歧位置与区间归并。

    ``sides`` 为 ``{'left': side, 'right': side}``，每个 side 含
    ``frames``（原生刻度回放帧）、``gaps``、``segments``、``shift``、``horizon``。
    本函数只读 frames，绝不把公共检查刻度写回任何一侧的状态机。
    """
    rows = []
    for index, at in enumerate(checks):
        left = resolve_reference(sides['left'], at, max_age)
        right = resolve_reference(sides['right'], at, max_age)
        row = {'index': index, 'at': at, 'left': left, 'right': right,
               'comparable': left['ok'] and right['ok']}
        if row['comparable']:
            state_diverged = left['state'] != right['state']
            interval_diverged = left['interval_x2'] != right['interval_x2']
            row['state_diverged'] = state_diverged
            row['interval_diverged'] = interval_diverged
            row['diverged'] = state_diverged or interval_diverged
            row['interval_diff_x2'] = interval_diff(left['interval_x2'], right['interval_x2'])
        else:
            row['state_diverged'] = False
            row['interval_diverged'] = False
            row['diverged'] = False
            row['interval_diff_x2'] = None
        row['reasons'] = [f'{name}:{ref["reason"]}'
                          for name, ref in (('left', left), ('right', right)) if not ref['ok']]
        rows.append(row)

    first_divergence = next((_first_divergence(row) for row in rows if row['diverged']), None)
    divergence_ranges = [
        {'start_at': span['start_at'], 'end_at': span['end_at'],
         'count': span['count'], 'indexes': span['indexes']}
        for span in merge_ranges(rows, lambda row: row['diverged'])
    ]

    incomparable_ranges = []
    for span in merge_ranges(rows, lambda row: not row['comparable']):
        spanned = span['rows']
        side_names = sorted({name for row in spanned for name in ('left', 'right')
                             if not row[name]['ok']})
        reasons = sorted({row[name]['reason'] for row in spanned
                          for name in ('left', 'right') if not row[name]['ok']})
        incomparable_ranges.append({
            'start_at': span['start_at'], 'end_at': span['end_at'],
            'count': span['count'], 'indexes': span['indexes'],
            'sides': side_names, 'reasons': reasons,
            'reason_labels': [REASON_LABELS[reason] for reason in reasons],
        })

    comparable_count = sum(row['comparable'] for row in rows)
    divergent_count = sum(row['diverged'] for row in rows)
    return {
        'rows': rows,
        'first_divergence': first_divergence,
        'divergence_ranges': divergence_ranges,
        'incomparable_ranges': incomparable_ranges,
        'summary': {'check_count': len(rows), 'comparable_count': comparable_count,
                    'incomparable_count': len(rows) - comparable_count,
                    'divergent_count': divergent_count},
    }


CROSS_SIDE_FIELDS = 'capture ticks policy shift gaps'


def parse_cross_body(raw):
    """解析 ``POST /api/compare-sides`` 请求。

    缺口边界与原生刻度范围相关，需在拿到录制 horizon 后由
    :func:`normalize_gaps` 复核；此处只做结构与平移量校验。
    """
    fields(raw, 'checks max_age sides', '两侧对照输入')
    checks = parse_checks(raw['checks'])
    max_age = integer(raw['max_age'], 0, MAX_AGE_LIMIT, '最大引用年龄')
    sides_raw = raw['sides']
    if not isinstance(sides_raw, dict) or set(sides_raw) != {'left', 'right'}:
        raise InputError('sides 需包含且仅包含 left 与 right 两侧')
    sides = {}
    for name in ('left', 'right'):
        side = sides_raw[name]
        fields(side, CROSS_SIDE_FIELDS, f'{name} 侧输入')
        if not isinstance(side['capture'], str) or not side['capture']:
            raise InputError(f'{name} 侧需提供录制 ID')
        shift = integer(side['shift'], -SHIFT_LIMIT, SHIFT_LIMIT, f'{name} 侧平移量')
        sides[name] = {
            'capture': side['capture'],
            'ticks': side['ticks'],
            'policy': side['policy'],
            'shift': shift,
            'gaps': side['gaps'],
        }
    return {'checks': checks, 'max_age': max_age, 'sides': sides}
