import {api} from './http.js';
import {node, table} from './format.js';

const $ = id => document.getElementById(id);

const DEMO_REQUEST = {
  handover_at: 0,
  applied_us: 0,
  max_step_us: 1,
  frames: [
    {at: 1, interval_us: [0, 2], state: 'locked', frame_kind: 'example_frame'},
    {at: 2, interval_us: [3, 4], state: 'locked', frame_kind: 'example_frame'},
  ],
};

const KIND_LABEL = {
  consensus_refresh: '本轮共识刷新锚点',
  hold_anchor: '保持帧 · 沿用原锚点',
  locked_anchor: '锁定帧 · 锚点',
  example_frame: '示例帧',
};

let lastPlan = null;
let busy = false;

function notice(message, error = false) {
  const box = $('trajectory-notice');
  box.textContent = message;
  box.classList.toggle('error', error);
}

function us(value) {
  return value === null || value === undefined ? '—' : `${value}`;
}

function intervalText(pair) {
  return pair ? `[${us(pair[0])}, ${us(pair[1])}] μs` : '—';
}

function banner(plan) {
  const box = node('div', '', `tr-banner ${plan.status === 'executable' ? 'ok' : 'blocked'}`);
  if (plan.status === 'executable') {
    const end = plan.segment.terminator
      ? `段止于刻度 ${plan.segment.last_planned_tick}；刻度 ${plan.segment.terminator.tick}（${plan.segment.terminator.state}）结束本段。`
      : `已覆盖移交段全部 ${plan.trajectory.points.length} 个路点，轨迹可执行。`;
    box.append(node('strong', '可执行轨迹已导出'), node('span',
      `接手刻度 ${plan.input.handover_at}，起值 ${us(plan.input.applied_us)} μs，速率上限 ${us(plan.input.max_step_us_per_tick)} μs/刻。${end}`));
  } else {
    const bp = plan.breakpoint;
    box.append(node('strong', `首个无可达校正的刻度：${plan.first_unreachable_tick}`),
      node('span', bp.message));
  }
  return box;
}

function breakpointDetail(plan) {
  const bp = plan.breakpoint;
  if (!bp || bp.reason === 'applied_outside_handover_frame') return null;
  const pa = bp.pairwise_adjacent;
  const box = node('div', '', 'tr-breakpoint');
  const lines = [
    `断点帧区间：${intervalText(bp.frame.interval_us)}（x2 ${JSON.stringify(bp.frame.interval_x2)}）`,
    `从固定起值在前一刻度的可达走廊：[${us(bp.previous_reachable_us[0])}, ${us(bp.previous_reachable_us[1])}] μs`,
    `再经 ${bp.gap_ticks} 刻、预算 ${us(bp.rate_budget_x2 / 2)} μs 后可达窗口：[${us(bp.reachable_window_us[0])}, ${us(bp.reachable_window_us[1])}] μs`,
  ];
  if (pa) {
    lines.push(pa.pairwise_connectable
      ? `相邻两帧逐对可接：最小间距 ${us(pa.minimum_distance_x2 / 2)} μs ≤ 预算 ${us(pa.rate_budget_x2 / 2)} μs；桥接端点 ${pa.bridge.from_us}→${pa.bridge.to_us} μs。但该桥接值不在从起值出发的可达走廊内，整链不可接。`
      : '相邻两帧的区间在单段速率预算下也不能相接。');
  }
  for (const line of lines) box.append(node('p', line));
  return box;
}

function renderFrames(plan) {
  const rows = plan.frames_used.map(f => [
    String(f.tick),
    f.role === 'breakpoint_frame' ? '断点帧' : (f.role === 'handover_frame' ? '接手帧' : '约束帧'),
    KIND_LABEL[f.frame_kind] || f.frame_kind || '—',
    intervalText(f.interval_us),
    f.anchor_tick === null || f.anchor_tick === undefined ? '—' : String(f.anchor_tick),
    (f.anchor_sources || []).join('、') || '—',
  ]);
  return table('使用的授时帧（含锚点来源谱系）',
    ['刻度', '角色', '帧类型', '当刻闭区间', '锚点刻度', '原锚点来源'], rows);
}

function renderPoints(plan) {
  const rows = plan.trajectory.points.map(p => [
    String(p.tick),
    `${us(p.correction_us)} μs`,
    intervalText(p.interval_us),
    p.reachable_us ? `[${us(p.reachable_us[0])}, ${us(p.reachable_us[1])}] μs` : '—',
    p.delta_x2 === 0 ? '0' : `${p.delta_x2 / 2} μs`,
    `${us(p.peak_rate_us_per_tick)} μs/刻`,
    p.leg_rule === 'origin' ? '起值衔接' : (p.leg_rule === 'hold' ? '保持' : '均衡慢调'),
    p.within_frame ? '是' : '否',
  ]);
  return table('断点前可执行轨迹 · 路点校正',
    ['刻度', '校正量', '当刻区间', '可达走廊', '较上点变化', '峰值速率', '取值规则', '区间内'], rows);
}

function renderSegments(plan) {
  if (!plan.trajectory.segments.length) return node('p', '无路段（轨迹只有起值点）。', 'muted');
  const rows = plan.trajectory.segments.map(s => [
    `${s.from_tick} → ${s.to_tick}`,
    s.kind === 'hold' ? '保持段' : '移动段',
    `${us(s.from_correction_us)} → ${us(s.to_correction_us)} μs`,
    `${s.gap_ticks} 刻`,
    `${us(s.max_rate_us_per_tick)} μs/刻`,
    s.legs.every(l => l.rate_ok) ? '满足上限' : '违规',
  ]);
  return table('各段交界与取值规则（可按规则复算任意中间刻度）',
    ['段交界', '类型', '起止校正', '跨度', '段内最大单步速率', '速率核对'], rows);
}

function render(plan) {
  lastPlan = plan;
  const result = $('trajectory-result');
  result.replaceChildren(
    banner(plan),
    ...[breakpointDetail(plan)].filter(Boolean),
    renderPoints(plan),
    renderSegments(plan),
    renderFrames(plan),
  );
  $('tr-download').disabled = false;
  const checkForm = $('tr-check-form');
  checkForm.hidden = false;
  const ticks = plan.trajectory.points.map(p => p.tick);
  $('tr-check-ticks').value = ticks.join(', ');
  $('tr-check-result').replaceChildren();
}

async function runPlan(body) {
  if (busy) return;
  busy = true;
  $('trajectory-form').querySelector('button[type=submit]').disabled = true;
  notice('正在计算可达轨迹…');
  try {
    const plan = await api('trajectory', body);
    render(plan);
    notice(plan.status === 'executable'
      ? `导出完成：${plan.verification.point_count} 个路点，全部不变量核对通过。`
      : `已导出断点前轨迹；首个无可达校正刻度为 ${plan.first_unreachable_tick}。`);
  } catch (error) {
    lastPlan = null;
    $('trajectory-result').replaceChildren();
    $('tr-check-form').hidden = true;
    $('tr-download').disabled = true;
    notice(error.message, true);
  } finally {
    busy = false;
    $('trajectory-form').querySelector('button[type=submit]').disabled = false;
  }
}

export function prefillTrajectory(run) {
  const frame = (run?.frames || []).find(f => f.interval_x2 !== null);
  if (!frame) return;
  $('tr-at').value = frame.at;
  // 以接手帧闭区间下界作为建议起值（必在当刻区间内）；调用方应改成实际已应用校正。
  $('tr-applied').value = frame.interval_x2[0] / 2;
}

export function initTrajectory(getRun) {
  $('trajectory-form').addEventListener('submit', event => {
    event.preventDefault();
    const current = getRun();
    if (!current) {
      notice('请先在上方载入示例并计算回放；或点击“载入三刻度反例”直接体验断点判别。', true);
      return;
    }
    const at = Number($('tr-at').value);
    const applied = Number($('tr-applied').value);
    const rate = Number($('tr-rate').value);
    if (![at, applied, rate].every(Number.isFinite) || rate < 0) {
      notice('请填写有效的接手刻度、校正量与非负速率。', true);
      return;
    }
    runPlan({run: current.id, handover_at: at, applied_us: applied, max_step_us: rate});
  });

  $('tr-demo').addEventListener('click', () => {
    $('tr-at').value = DEMO_REQUEST.handover_at;
    $('tr-applied').value = DEMO_REQUEST.applied_us;
    $('tr-rate').value = DEMO_REQUEST.max_step_us;
    runPlan(DEMO_REQUEST);
  });

  $('tr-download').addEventListener('click', () => {
    if (!lastPlan) return;
    const blob = new Blob([JSON.stringify(lastPlan, null, 2)], {type: 'application/json'});
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = `correction-trajectory-t${lastPlan.input.handover_at}.json`;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(url);
  });

  $('tr-check-form').addEventListener('submit', async event => {
    event.preventDefault();
    if (!lastPlan) return;
    const ticks = $('tr-check-ticks').value.split(/[\s,，;；]+/).filter(Boolean)
      .map(value => Number(value));
    if (!ticks.length || ticks.some(t => !Number.isInteger(t))) {
      $('tr-check-result').replaceChildren(node('p', '请输入整数刻度，用逗号分隔。', 'notice error'));
      return;
    }
    try {
      const data = await api('trajectory/verify', {plan: lastPlan, ticks});
      const rows = data.ticks.map(r => [
        String(r.tick), `${r.correction_us} μs`,
        `${r.step_rate_us_per_tick} μs`, `${r.rate_bound_us_per_tick} μs`,
        r.rate_ok ? '未超限' : '超限',
        r.at_frame_tick ? '授时帧刻度' : '中间刻度',
      ]);
      $('tr-check-result').replaceChildren(
        table('任意中间刻度复核（均衡步规则）',
          ['刻度', '校正量', '本刻单步变化', '速率上限', '速率核对', '刻度类型'], rows));
    } catch (error) {
      $('tr-check-result').replaceChildren(node('p', error.message, 'notice error'));
    }
  });
}
