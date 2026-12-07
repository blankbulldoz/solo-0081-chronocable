import {node, range, stateLabel, table} from './format.js';

const kindLabel = {link: '链路', upstream: '上游'};

function outageText(outage) {
  return `${kindLabel[outage.kind]} ${outage.target} · 左闭右开 [${outage.begin}, ${outage.end})`;
}

function sideCell(side) {
  if (side === null) return node('span', '无对应失锁段', 'muted');
  if (side.relock_at !== null) {
    return node('div', `失锁 ${side.first_loss_at} → 重锁 ${side.relock_at}`);
  }
  const reason = side.not_recovered ? side.not_recovered.message : '录制窗口内未恢复';
  const cell = node('div');
  cell.append(node('div', `失锁 ${side.first_loss_at} · 未恢复`), node('span', reason, 'muted'));
  return cell;
}

function frameRows(result) {
  return result.frames.filter(row => row.state_changed || row.candidate_changed || row.output_changed)
    .map(row => [
      String(row.at),
      stateLabel[row.baseline.state],
      range(row.baseline.interval_x2),
      stateLabel[row.drill.state],
      range(row.drill.interval_x2),
      row.active_outages.length ? row.active_outages.map(outageText).join('；') : '—',
    ]);
}

export function renderDrill(container, result, select) {
  container.hidden = false;
  const hidden = result.suppressed.length
    ? `${result.suppressed.length} 条交换被视为未采集（重叠命中只消失一次）`
    : '没有交换落入中断区间';
  const summary = node('p', `演练录制保留 ${result.surviving_exchanges} 条交换 · ${hidden}`, 'muted');

  const gapTable = table('首次失锁 / 重新锁定（原回放 vs 演练）',
    ['段', '原回放', '演练'],
    result.side_by_side.map((row, index) => [
      `#${index + 1}${row.paired ? '' : '（未配对）'}`, sideCell(row.baseline), sideCell(row.drill),
    ]));

  const ledgerRows = result.suppressed.map(row => [
    row.exchange, row.source, `${row.link} / ${row.upstream}`, String(row.collected_at),
    row.hit_outages.map(hit => `#${hit.ordinal + 1} ${outageText(hit)}`).join('；'),
  ]);
  const ledger = table('被隐藏交换与命中中断（可回查）',
    ['交换', '来源', '链路 / 上游', '收集刻度', '全部命中原因'], ledgerRows);

  const changed = table('逐刻度变化（同一组刻度与策略）',
    ['刻度', '原状态', '原授时界', '演练状态', '演练授时界', '当刻生效中断'], frameRows(result));

  const inspect = node('p', '点击下方轨迹刻度可在证据面板回看演练窗口与锚点。', 'muted');
  container.replaceChildren(
    node('h2', '维护中断演练'), summary, gapTable, ledger, changed, inspect,
  );
  // 让调用方在演练轨迹上选刻度查看证据。
  select(result.drill.run, result.drill.frames);
}

export function readPlan(container) {
  const outages = [];
  for (const row of container.querySelectorAll('.outage-row')) {
    const kind = row.querySelector('[name=kind]').value;
    const target = row.querySelector('[name=target]').value.trim();
    const begin = Number(row.querySelector('[name=begin]').value);
    const end = Number(row.querySelector('[name=end]').value);
    if (!target) throw new Error('每段中断都要填写链路或上游标记');
    if (!Number.isInteger(begin) || !Number.isInteger(end) || begin >= end) {
      throw new Error('中断区间需为非空左闭右开整数区间');
    }
    outages.push({target, kind, begin, end});
  }
  if (!outages.length) throw new Error('请至少添加一段计划中断');
  return {outages};
}

export function addOutageRow(container, peers) {
  const links = [...new Set(peers.map(peer => peer.link))];
  const upstreams = [...new Set(peers.map(peer => peer.upstream))];
  const row = node('div', '', 'outage-row');
  const kind = node('select');
  kind.name = 'kind';
  kind.append(new Option('按链路', 'link'), new Option('按上游', 'upstream'));
  const target = node('input');
  target.name = 'target';
  target.placeholder = '如 east';
  target.value = links[0] || '';
  const begin = node('input');
  begin.name = 'begin';
  begin.type = 'number';
  begin.min = '0';
  begin.value = '0';
  const end = node('input');
  end.name = 'end';
  end.type = 'number';
  end.min = '1';
  end.value = '1';
  const remove = node('button', '删除', 'token-button');
  remove.type = 'button';
  remove.addEventListener('click', () => row.remove());
  kind.addEventListener('change', () => {
    target.value = (kind.value === 'link' ? links : upstreams)[0] || '';
  });
  row.append(kind, target, begin, end, remove);
  container.append(row);
}
