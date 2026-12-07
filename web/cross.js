import {node, range, stateClass, stateLabel} from './format.js';

// 与 chronocable/compare.py 的 REASON_LABELS 保持一致的短标签。
export const crossReasonLabel = {
  outside_domain: '超出录制刻度范围',
  no_reference: '同段内无已发生帧',
  in_gap: '检查点落入缺口',
  crosses_gap: '借帧跨过缺口',
  too_old: '引用年龄超上限',
};

const SIDE_NAME = {left: '甲侧', right: '乙侧'};
const STATE_COLOR = {locked: '#0a675d', holding: '#835b12'};
const SVG_NS = 'http://www.w3.org/2000/svg';

export function parseGapText(text) {
  const gaps = [];
  for (const token of text.trim().split(/[\s,，;；、]+/).filter(Boolean)) {
    const match = /^(\d+)(?:\s*[-–—~]\s*(\d+))?$/.exec(token);
    if (!match) throw new Error(`采集缺口格式无法识别：${token}（示例：26-34）`);
    const start = Number(match[1]);
    const end = match[2] === undefined ? start : Number(match[2]);
    if (start > end) throw new Error(`采集缺口起点晚于终点：${token}`);
    gaps.push({start, end});
  }
  return gaps;
}

export function formatGaps(gaps) {
  return (gaps || []).map(g => (g.start === g.end ? String(g.start) : `${g.start}-${g.end}`)).join(', ');
}

function parseCheckText(text) {
  const values = text.trim().split(/[\s,，;；]+/).filter(Boolean);
  if (!values.length || values.some(value => !/^-?\d+$/.test(value))) {
    throw new Error('请输入以逗号分隔的整数公共检查刻度（可为负）');
  }
  const checks = values.map(Number);
  if (checks.some((value, i) => i > 0 && value <= checks[i - 1])) {
    throw new Error('公共检查刻度必须严格递增');
  }
  return checks;
}

export {parseCheckText as parseCrossChecks};

function svgElement(tag, attrs) {
  const element = document.createElementNS(SVG_NS, tag);
  for (const [key, value] of Object.entries(attrs)) element.setAttribute(key, value);
  return element;
}

function svgText(x, y, text, attrs = {}) {
  const element = svgElement('text', {x, y, ...attrs});
  element.textContent = text;
  return element;
}

function renderAxis(data) {
  const width = 940;
  const height = 176;
  const laneY = {left: 58, right: 126};
  const coordinates = [...data.checks];
  for (const side of Object.values(data.sides)) {
    for (const mark of side.frame_marks) coordinates.push(mark.common_at);
    for (const gap of side.gaps) coordinates.push(gap.start + side.shift, gap.end + side.shift);
  }
  for (const span of data.incomparable_ranges) coordinates.push(span.start_at, span.end_at);
  if (data.first_divergence) coordinates.push(data.first_divergence.at);
  let low = Math.min(...coordinates);
  let high = Math.max(...coordinates);
  if (high === low) { low -= 1; high += 1; }
  const padding = Math.max(1, (high - low) * 0.05);
  low -= padding;
  high += padding;
  const x = value => 30 + (value - low) * (width - 60) / (high - low);

  const svg = svgElement('svg', {viewBox: `0 0 ${width} ${height}`, class: 'cross-axis',
    role: 'img', 'aria-label': '两侧原生帧映射到公共时间轴的对齐图'});

  for (const span of data.incomparable_ranges) {
    svg.append(svgElement('rect', {x: x(span.start_at), y: 10,
      width: Math.max(2, x(span.end_at) - x(span.start_at)), height: height - 26,
      fill: '#f2d9b8', opacity: 0.5}));
  }
  for (const check of data.checks) {
    svg.append(svgElement('line', {x1: x(check), y1: 22, x2: x(check), y2: height - 22,
      stroke: '#d3dee7', 'stroke-width': 1, 'stroke-dasharray': '2 4'}));
  }

  for (const name of ['left', 'right']) {
    const side = data.sides[name];
    const y = laneY[name];
    svg.append(svgText(8, y - 16, SIDE_NAME[name], {class: 'axis-lane-label'}));
    for (const gap of side.gaps) {
      const a = gap.start + side.shift;
      const b = gap.end + side.shift;
      const rect = svgElement('rect', {x: x(a), y: y - 14, width: Math.max(4, x(b) - x(a)),
        height: 28, rx: 3, fill: '#e7b3ae', opacity: 0.85});
      const title = svgElement('title', {});
      title.textContent = `${SIDE_NAME[name]}已知采集缺口：原生 ${gap.start}–${gap.end} → 公共 ${a}–${b}`;
      rect.append(title);
      svg.append(rect);
      if (x(b) - x(a) > 34) {
        svg.append(svgText(x(a) + 4, y + 5, `缺口 ${gap.start}-${gap.end}`, {class: 'axis-gap-label'}));
      }
    }
    if (side.frame_marks.length > 1) {
      svg.append(svgElement('polyline', {
        points: side.frame_marks.map(mark => `${x(mark.common_at)},${y}`).join(' '),
        fill: 'none', stroke: '#a9c2d4', 'stroke-width': 1.5}));
    }
    for (const mark of side.frame_marks) {
      const circle = svgElement('circle', {cx: x(mark.common_at), cy: y, r: 5.5,
        fill: STATE_COLOR[mark.state] || '#566c83', stroke: '#ffffff', 'stroke-width': 1.5});
      const title = svgElement('title', {});
      title.textContent = `${SIDE_NAME[name]}原生刻度 ${mark.at} → 公共 ${mark.common_at} · ${stateLabel[mark.state]}` +
        (mark.interval_x2 ? ` · 生效界 ${range(mark.interval_x2)}` : ' · 尚无有效界');
      circle.append(title);
      svg.append(circle);
    }
  }

  if (data.first_divergence) {
    const at = data.first_divergence.at;
    svg.append(svgElement('line', {x1: x(at), y1: 10, x2: x(at), y2: height - 20,
      stroke: '#b3261e', 'stroke-width': 2}));
    svg.append(svgText(Math.min(x(at) + 5, width - 64), 24, `首歧检查 ${at}`, {class: 'axis-first'}));
  }

  const tickCount = 8;
  for (let i = 0; i <= tickCount; i += 1) {
    const value = low + (high - low) * i / tickCount;
    const label = String(Math.round(value * 100) / 100);
    svg.append(svgElement('line', {x1: x(value), y1: height - 18, x2: x(value), y2: height - 13,
      stroke: '#4e6477', 'stroke-width': 1}));
    svg.append(svgText(x(value), height - 4, label, {class: 'axis-tick', 'text-anchor': 'middle'}));
  }
  const caption = node('figcaption', '公共时间轴（刻度单位与平移量一致）；红点为首歧检查，琥珀带为不可比较检查区间，红块为已知缺口。', 'muted axis-caption');
  const figure = node('figure', '', 'cross-axis-figure');
  figure.append(svg, caption);
  return figure;
}

function refCell(ref, sideName, data, openRun) {
  const cell = node('td', '', 'cross-ref-cell');
  const wrap = node('div', '', ref.ok ? 'ref-stack' : 'ref-stack ref-incomparable');
  if (ref.ok) {
    wrap.append(node('span', stateLabel[ref.state], `state-badge ${stateClass(ref.state)}`));
    wrap.append(node('span', range(ref.interval_x2), 'stamp'));
    const button = node('button', `原生帧 ${ref.ref_at}`, 'token-button ref-tick');
    button.type = 'button';
    button.title = `引用${SIDE_NAME[sideName]}原生刻度 ${ref.ref_at}（映射公共 ${ref.common_at}），引用年龄 ${ref.age} 刻度；点击查看该侧回放证据`;
    button.addEventListener('click', () => openRun(data.sides[sideName].run, ref.ref_at));
    wrap.append(button);
    wrap.append(node('span', `公共 ${ref.common_at} · 年龄 ${ref.age}`, 'stamp'));
  } else {
    wrap.append(node('span', crossReasonLabel[ref.reason] || ref.reason, 'inc-badge'));
    const details = [];
    if (Number.isInteger(ref.mapped_at)) details.push(`映射原生 ${ref.mapped_at}`);
    if (ref.gap) details.push(`缺口 ${ref.gap.start}–${ref.gap.end}`);
    if (ref.crossed_gap) details.push(`跨过 ${ref.crossed_gap.start}–${ref.crossed_gap.end}`);
    if (Number.isInteger(ref.ref_at)) details.push(`最近帧 ${ref.ref_at}`);
    if (Number.isInteger(ref.age)) details.push(`年龄 ${ref.age}`);
    wrap.append(node('span', details.join(' · ') || '无可用引用帧', 'stamp'));
  }
  cell.append(wrap);
  return cell;
}

function verdictCell(row) {
  const cell = node('td', '', 'cross-verdict');
  if (!row.comparable) {
    cell.append(node('span', '不可比', 'verdict verdict-inc'));
    cell.append(node('span', row.reasons.map(reason => {
      const [side, code] = reason.split(':');
      return `${SIDE_NAME[side] || side}·${crossReasonLabel[code] || code}`;
    }).join('；'), 'stamp'));
    return cell;
  }
  if (row.diverged) {
    const badges = node('div', '', 'verdict-badges');
    if (row.state_diverged) badges.append(node('span', '状态分歧', 'verdict verdict-diverge'));
    if (row.interval_diverged) badges.append(node('span', '生效界差异', 'verdict verdict-diverge'));
    cell.append(badges);
    if (row.interval_diff_x2 && !row.interval_diff_x2.one_sided) {
      const diff = row.interval_diff_x2;
      cell.append(node('span', `Δ下界 ${diff.delta_low_x2 / 2} · Δ上界 ${diff.delta_high_x2 / 2} μs`, 'stamp'));
    } else if (row.interval_diff_x2 && row.interval_diff_x2.one_sided) {
      cell.append(node('span', '仅一侧有生效区间', 'stamp'));
    }
  } else {
    cell.append(node('span', '可比一致', 'verdict verdict-ok'));
  }
  return cell;
}

function firstDivergenceCard(data, openRun) {
  const card = node('div', '', 'first-divergence');
  const fd = data.first_divergence;
  if (!fd) {
    card.append(node('h3', '首个分歧：所选检查刻度上没有出现可比的状态或生效区间分歧。'));
    return card;
  }
  card.append(node('h3', `首个实际看到分歧的位置：公共检查刻度 ${fd.at}（第 ${fd.index + 1} 个检查点）`));
  const kinds = node('p', '');
  kinds.append('分歧维度：');
  for (const kind of fd.kinds) {
    kinds.append(node('span', kind === 'state' ? '状态' : '生效区间', 'verdict verdict-diverge'));
  }
  card.append(kinds);

  const refs = node('div', '', 'first-refs');
  for (const name of ['left', 'right']) {
    const ref = fd[name];
    const line = node('div', '', 'first-ref');
    line.append(node('span', `${SIDE_NAME[name]}：`, 'first-ref-name'));
    line.append(node('span', stateLabel[ref.state] || '—', `state-badge ${stateClass(ref.state)}`));
    line.append(node('span', range(ref.interval_x2), 'stamp'));
    const button = node('button', `引用原生帧 ${ref.ref_at}`, 'token-button ref-tick');
    button.type = 'button';
    button.title = `引用${SIDE_NAME[name]}原生刻度 ${ref.ref_at}（映射公共 ${ref.common_at}），引用年龄 ${ref.age} 刻度；点击查看该侧回放证据`;
    button.addEventListener('click', () => openRun(data.sides[name].run, ref.ref_at));
    line.append(button);
    line.append(node('span', `→ 公共 ${ref.common_at} · 年龄 ${ref.age}`, 'stamp'));
    refs.append(line);
  }
  card.append(refs);
  card.append(node('p',
    '检查刻度是对齐展示的观察点；两侧状态分别取自同一采集段内最近的已发生原生帧。' +
    '分歧在检查点才首次被看到，其依据是上面更早的引用帧，不应把迟到观测当成更早发生的状态转变。',
    'muted'));
  return card;
}

function incomparableCard(data) {
  const card = node('div', '', 'incomparable-card');
  card.append(node('h3', `不可比较区间（${data.incomparable_ranges.length} 段）`));
  if (!data.incomparable_ranges.length) {
    card.append(node('p', '所有公共检查刻度两侧都取得了同段引用且年龄未超限。', 'muted'));
    return card;
  }
  const list = node('div', '', 'inc-ranges');
  for (const span of data.incomparable_ranges) {
    const item = node('div', '', 'inc-range-item');
    item.append(node('strong', `公共刻度 ${span.start_at}–${span.end_at}（${span.count} 个检查点）`));
    item.append(node('span', ` · ${span.sides.map(side => SIDE_NAME[side] || side).join('、')}`, 'stamp'));
    item.append(node('span', ` · ${span.reason_labels.join('；')}`, 'inc-reason-text'));
    list.append(item);
  }
  card.append(list);
  return card;
}

export function renderCrossComparison(container, data, openRun) {
  container.replaceChildren();
  const summary = data.summary;
  container.append(node('p',
    `公共检查 ${summary.check_count} 个：可比 ${summary.comparable_count}，` +
    `其中分歧 ${summary.divergent_count}；不可比 ${summary.incomparable_count}。` +
    `最大引用年龄 ${data.max_age} 刻度。`, 'cross-summary-line'));
  container.append(firstDivergenceCard(data, openRun));
  container.append(incomparableCard(data));
  container.append(renderAxis(data));

  const headers = ['公共检查', '甲侧状态与生效界 / 引用', '乙侧状态与生效界 / 引用', '对照判定'];
  const wrapper = node('div', '', 'table-wrap cross-table-wrap');
  const tableEl = node('table', '', 'cross-table');
  const caption = node('caption', '逐公共检查刻度的两侧对齐（点击“原生帧”可回看该侧证据）');
  tableEl.append(caption);
  const head = tableEl.createTHead().insertRow();
  for (const label of headers) {
    const th = node('th', label);
    th.scope = 'col';
    head.append(th);
  }
  const body = tableEl.createTBody();
  for (const row of data.rows) {
    const tr = body.insertRow();
    tr.className = row.comparable ? (row.diverged ? 'cross-row-diverged' : 'cross-row-ok') : 'cross-row-inc';
    const checkCell = node('td', '', 'cross-check-cell');
    checkCell.append(node('strong', String(row.at)));
    checkCell.append(node('span', `#${row.index + 1}`, 'stamp'));
    tr.append(checkCell);
    tr.append(refCell(row.left, 'left', data, openRun));
    tr.append(refCell(row.right, 'right', data, openRun));
    tr.append(verdictCell(row));
  }
  wrapper.append(tableEl);
  container.append(wrapper);
}

// 供 workbench 在不发起请求时复用的空渲染占位。
export function clearCrossComparison(container) {
  container.replaceChildren(node('p', '选择两侧录制并设置原生刻度、策略、平移、缺口与公共检查刻度后计算对照。', 'muted'));
}
