import {calibrationLabel, micros, node, range, reasonLabel, stateLabel, table} from './format.js';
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

function clashText(clash) {
  if (clash.kind === 'within') {
    return `标定 ${clash.calibration} 正向 ${range(clash.forward_x2)} 与反向 ${range(clash.reverse_x2)} 无可行解`;
  }
  return `${clash.calibrations.join('、')} 交集 ${range(clash.intersection_x2)} 与标定 ${clash.calibration} 的 ${range(clash.interval_x2)} 矛盾`;
}

export function renderProof(elements, data, inspect) {
  const {frame, sources} = data;
  elements.stamp.textContent = `刻度 ${frame.at}`;
  elements.exchange.hidden = true;
  const metrics = [
    metric('当前状态', stateLabel[frame.state]),
    metric('实际授时界', range(frame.interval_x2)),
    metric('候选共识', `${reasonLabel[frame.candidate.status]} · ${frame.candidate.votes} 票`),
    metric('锚点年龄', frame.anchor === null ? '—' : `${frame.anchor_age} 刻度`),
  ];
  const effect = frame.candidate.calibration;
  if (effect) metrics.push(metric('路径标定', `收紧 ${effect.tightened.length} · 冲突 ${effect.conflicts.length}`));
  elements.result.replaceChildren(...metrics);
  drawRanges(elements.plot, data);
  const rows = sources.map(view => {
    const entries = node('div');
    for (const row of view.window) {
      const line = node('div');
      line.append(exchangeButton(row.id, inspect), node('span', ` · ${reasonLabel[row.status]} · ${row.age} 刻度`));
      entries.append(line);
    }
    const info = view.chosen?.calibration;
    const chosen = view.chosen ? `${view.chosen.id}${info ? ` · ${calibrationLabel[info.status]}` : ''}` : '—';
    return [view.peer.label, view.peer.upstream, chosen, range(view.chosen?.interval_x2), entries];
  });
  const current = table('当轮来源窗口', ['来源', '上游相关域', '入选交换', '年龄扩界', '窗口证据'], rows);
  elements.sources.replaceChildren(current);
  const calibrated = sources.filter(view => view.chosen?.calibration);
  if (calibrated.length) {
    const items = node('div', '', 'muted');
    items.append('路径标定 · ');
    for (const view of calibrated) {
      const chosen = view.chosen;
      const info = chosen.calibration;
      const line = node('div');
      line.append(exchangeButton(chosen.id, inspect));
      if (info.status === 'conflict') line.append(node('span', ` · 标定冲突 · ${clashText(info.clash)}`));
      else line.append(node('span', ` · 标定 ${info.calibrations.join('、')} · ${range(info.before_x2)} → ${range(chosen.interval_x2)}`));
      items.append(line);
    }
    elements.sources.append(items);
  }
  if (data.anchor_exchanges.length) {
    const items = node('div', '', 'muted');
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
  container.replaceChildren(header, node('p', `刻度 ${exchange.at} · ${reasonLabel[measurement.status]}`));
  if (timestamps) {
    container.append(node('p', `${timestamps} μs`, 'stamp'));
    container.append(node('p', `正向观测差 ${exchange.t2 - exchange.t1} μs · 反向观测差 ${exchange.t4 - exchange.t3} μs · 上游误差 ${exchange.upstream_error} μs`));
  }
  container.append(node('p', `往返 ${micros(measurement.delay_x2)} μs · 偏移 ${micros(measurement.offset_x2)} μs · 区间 ${range(measurement.interval_x2)}`));
  container.hidden = false;
}
