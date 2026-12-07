export const stateLabel = {
  seeking: '待获取', acquiring: '获取中', locked: '锁定', holding: '保持', unsynchronized: '失步',
};
export const reasonLabel = {
  usable: '可用', eligible: '可入选', timeout: '未响应', unsynchronized: '上游未同步',
  negative_delay: '负往返延时', stale: '已过期', consensus: '形成共识',
  insufficient: '独立域票数不足', ambiguous: '峰值区间分歧',
};
export const rejectLabel = {
  intra_batch_retry: '批内重试落选',
  cross_batch_rank: '跨批排序落后',
  freshness_expired: '刚到期',
  response_unavailable: '响应失败占位',
  late_report_outside_window: '窗口外补报',
  batch_evicted: '批次已挤出',
};
export const rejectClass = code => ({
  intra_batch_retry: 'reject-retry',
  cross_batch_rank: 'reject-rank',
  freshness_expired: 'reject-expired',
  response_unavailable: 'reject-failed',
  late_report_outside_window: 'reject-late',
  batch_evicted: 'reject-evicted',
}[code] || 'reject-other');
export const stateClass = state => ['locked', 'holding'].includes(state) ? state : 'unavailable';
export const micros = x2 => x2 === null ? '—' : `${x2 / 2}`;
export function range(value) {
  return value ? `[${micros(value[0])}, ${micros(value[1])}] μs` : '—';
}

export function node(tag, text = '', cls = '') {
  const item = document.createElement(tag);
  item.textContent = text;
  if (cls) item.className = cls;
  return item;
}

export function table(title, headers, rows) {
  const wrapper = node('div', '', 'table-wrap');
  const result = node('table');
  result.append(node('caption', title));
  const head = result.createTHead().insertRow();
  for (const label of headers) {
    const cell = node('th', label);
    cell.scope = 'col';
    head.append(cell);
  }
  const body = result.createTBody();
  for (const row of rows) {
    const current = body.insertRow();
    for (const value of row) {
      const cell = current.insertCell();
      if (value instanceof Node) cell.append(value);
      else cell.textContent = value;
    }
  }
  wrapper.append(result);
  return wrapper;
}
