import {micros, node, range, reasonLabel, rejectClass, rejectLabel, stateLabel, table} from './format.js';
import {drawRanges} from './ranges.js';

function metric(label, value) {
  const item = node('div', '', 'metric');
  item.append(node('span', label), node('strong', value));
  return item;
}

function exchangeButton(id, inspect) {
  const button = node('button', id, 'token-button');
  button.addEventListener('click', () => inspect(id));
  return button;
}

const batchStateLabel = {
  represented: '有可用代表', expired: '批内响应均到期', failed: '仅失败响应', empty: '暂无可观测响应',
};

function evidenceLine(row, inspect) {
  const line = node('div', '', 'evidence-line');
  line.append(
    exchangeButton(row.id, inspect),
    node('span', ` · 第 ${row.batch_attempt ?? 1} 次尝试 · ${reasonLabel[row.status] || row.status} · ${row.age} 刻度`),
  );
  if (row.batch_winner) line.append(node('span', '本批代表', 'tag tag-winner'));
  if (row.source_chosen) line.append(node('span', '来源入选', 'tag tag-chosen'));
  if (row.reject) {
    const badge = node('span', row.reject.category || rejectLabel[row.reject.code] || '落选',
      `reject-badge ${rejectClass(row.reject.code)}`);
    badge.title = row.reject.message;
    line.append(badge);
  }
  return line;
}

function batchCell(view, inspect) {
  const cell = node('div', '', 'batch-evidence');
  for (const batch of view.batches || []) {
    const group = node('div', '', 'batch-group');
    const head = node('div', '', 'batch-head');
    head.append(
      node('strong', `批次 ${batch.id}`),
      node('span', `首次刻度 ${batch.first_at} · 名额 ${batch.slot}/${batch.slot_limit} · 代表 ${batch.winner || '—'} · ${batchStateLabel[batch.state] || batch.state}`),
    );
    group.append(head);
    for (const row of view.window.filter(item => item.batch === batch.id)) {
      group.append(evidenceLine(row, inspect));
    }
    cell.append(group);
  }
  if (view.outside_window?.length) {
    const group = node('div', '', 'batch-group outside-group');
    const head = node('div', '', 'batch-head outside-head');
    head.append(
      node('strong', '窗口外批次与补报'),
      node('span', (view.outside_batches || []).map(b => `${b.id}（首次 ${b.first_at}）`).join('、')),
    );
    group.append(head);
    for (const row of view.outside_window) group.append(evidenceLine(row, inspect));
    cell.append(group);
  }
  return cell;
}

const REJECT_GROUPS = [
  ['late_report_outside_window', '窗口外补报：批次已挤出，补报不跳回', true],
  ['freshness_expired', '刚到期的响应：新鲜度按各自收集刻度计算', true],
  ['intra_batch_retry', '批内重试：按延时与破同分规则竞争落选', true],
  ['batch_evicted', '被挤出窗口的批次原始交换', false],
  ['cross_batch_rank', '批次代表在跨批排序中落后', false],
  ['response_unavailable', '失败响应：失败批次同样占用名额', false],
];

function rejectionPanel(sources, inspect) {
  const entries = sources.filter(view => view.batch_mode && (view.rejections || []).length);
  if (!entries.length) return null;
  const panel = node('div', '', 'pane-inner batch-explain');
  panel.append(node('h3', '批次落选解释'));
  for (const [code, title, open] of REJECT_GROUPS) {
    const items = [];
    for (const view of entries) {
      for (const rejection of view.rejections) {
        if (rejection.code === code) items.push({view, rejection});
      }
    }
    if (!items.length) continue;
    const details = node('details', '', 'reject-group');
    if (open) details.open = true;
    details.append(node('summary', `${title}（${items.length}）`));
    const list = node('div', '', 'reject-list');
    for (const {view, rejection} of items) {
      const line = node('p', '', 'reject-entry');
      line.append(
        node('span', `[${view.peer.label}] `, 'reject-source'),
        exchangeButton(rejection.exchange, inspect),
        node('span', ` · 批次 ${rejection.batch} · 刻度 ${rejection.at} · ${rejection.message}`),
      );
      list.append(line);
    }
    details.append(list);
    panel.append(details);
  }
  return panel;
}

export function renderProof(elements, data, inspect) {
  const {frame, sources} = data;
  elements.stamp.textContent = `刻度 ${frame.at}`;
  elements.exchange.hidden = true;
  elements.result.replaceChildren(
    metric('当前状态', stateLabel[frame.state]),
    metric('实际授时界', range(frame.interval_x2)),
    metric('候选共识', `${reasonLabel[frame.candidate.status]} · ${frame.candidate.votes} 票`),
    metric('锚点年龄', frame.anchor === null ? '—' : `${frame.anchor_age} 刻度`),
  );
  drawRanges(elements.plot, data);
  const batched = sources.some(view => view.batch_mode);
  const rows = sources.map(view => {
    const evidence = view.batch_mode
      ? batchCell(view, inspect)
      : (() => {
          const entries = node('div');
          for (const row of view.window) {
            const line = node('div', '', 'evidence-line');
            line.append(exchangeButton(row.id, inspect),
              node('span', ` · ${reasonLabel[row.status]} · ${row.age} 刻度`));
            entries.append(line);
          }
          return entries;
        })();
    return [view.peer.label, view.peer.upstream, view.chosen?.id || '—',
      range(view.chosen?.interval_x2), evidence];
  });
  const current = table(
    batched ? '当轮来源窗口 · 同一来源一个探测批次占一个名额' : '当轮来源窗口',
    ['来源', '上游相关域', '入选交换', '年龄扩界', batched ? '批次 / 窗口证据与落选标记' : '窗口证据'],
    rows);
  const explanation = rejectionPanel(sources, inspect);
  elements.sources.replaceChildren(current);
  if (explanation) elements.sources.append(explanation);
  if (data.anchor_exchanges.length) {
    const items = node('div', '', 'muted anchor-line');
    items.append('锁定锚点交换 · ');
    for (const {exchange} of data.anchor_exchanges) items.append(exchangeButton(exchange.id, inspect));
    elements.sources.append(items);
  }
}

export function renderExchange(container, item) {
  const {exchange, measurement, peer} = item;
  const header = node('h3', `${peer.label} · ${exchange.id}`);
  const timestamps = ['t1', 't2', 't3', 't4'].filter(key => key in exchange)
    .map(key => `${key} ${exchange[key]}`).join(' / ');
  const batch = exchange.batch ? ` · 探测批次 ${exchange.batch}` : '';
  container.replaceChildren(header,
    node('p', `刻度 ${exchange.at}${batch} · ${reasonLabel[measurement.status]}`));
  if (timestamps) container.append(node('p', `${timestamps} μs`, 'stamp'));
  container.append(node('p', `往返 ${micros(measurement.delay_x2)} μs · 偏移 ${micros(measurement.offset_x2)} μs · 区间 ${range(measurement.interval_x2)}`));
  container.hidden = false;
}
