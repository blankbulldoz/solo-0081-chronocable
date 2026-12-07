import {micros, node, range, reasonLabel, stateLabel, table} from './format.js';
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

export function renderProof(elements, data, inspect) {
  const {frame, sources} = data;
  elements.stamp.textContent = `刻度 ${frame.at}`;
  elements.exchange.hidden = true;
  const continuation = frame.continuation;
  const continuationNote = continuation
    ? node('p', `分歧延续 · 扩张旧锚 ${range(continuation.held_anchor_x2)} 仅命中峰 ${range(continuation.peak_x2)}，授时取交集 ${range(continuation.actual_x2)}`, 'stamp')
    : null;
  elements.result.replaceChildren(
    metric('当前状态', stateLabel[frame.state]),
    metric('实际授时界', range(frame.interval_x2)),
    metric('候选共识', `${reasonLabel[frame.candidate.status]} · ${frame.candidate.votes} 票`),
    metric('锚点年龄', frame.anchor === null ? '—' : `${frame.anchor_age} 刻度`),
    ...(continuationNote ? [continuationNote] : []),
  );
  drawRanges(elements.plot, data);
  const rows = sources.map(view => {
    const entries = node('div');
    for (const row of view.window) {
      const line = node('div');
      line.append(exchangeButton(row.id, inspect), node('span', ` · ${reasonLabel[row.status]} · ${row.age} 刻度`));
      entries.append(line);
    }
    return [view.peer.label, view.peer.upstream, view.chosen?.id || '—', range(view.chosen?.interval_x2), entries];
  });
  const current = table('当轮来源窗口', ['来源', '上游相关域', '入选交换', '年龄扩界', '窗口证据'], rows);
  elements.sources.replaceChildren(current);
  if (data.anchor_exchanges.length) {
    const items = node('div', '', 'muted');
    items.append('锁定锚点交换 · ');
    for (const {exchange} of data.anchor_exchanges) items.append(exchangeButton(exchange.id, inspect));
    elements.sources.append(items);
  }
  if (data.continuation_exchanges && data.continuation_exchanges.length) {
    const items = node('div', '', 'muted');
    items.append('延续命中交换 · ');
    for (const {exchange} of data.continuation_exchanges) items.append(exchangeButton(exchange.id, inspect));
    elements.sources.append(items);
  }
}

export function renderExchange(container, item) {
  const {exchange, measurement, peer} = item;
  const header = node('h3', `${peer.label} · ${exchange.id}`);
  const timestamps = ['t1', 't2', 't3', 't4'].filter(key => key in exchange)
    .map(key => `${key} ${exchange[key]}`).join(' / ');
  container.replaceChildren(header, node('p', `刻度 ${exchange.at} · ${reasonLabel[measurement.status]}`));
  if (timestamps) container.append(node('p', `${timestamps} μs`, 'stamp'));
  container.append(node('p', `往返 ${micros(measurement.delay_x2)} μs · 偏移 ${micros(measurement.offset_x2)} μs · 区间 ${range(measurement.interval_x2)}`));
  container.hidden = false;
}
