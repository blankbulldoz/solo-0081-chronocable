import {node, range, stateClass, stateLabel, table} from './format.js';

export function renderStrip(container, frames, chosen, select) {
  container.replaceChildren(...frames.map(frame => {
    const item = node('button', `${frame.at}`, stateClass(frame.state));
    item.type = 'button';
    item.setAttribute('aria-label', `刻度 ${frame.at} · ${stateLabel[frame.state]}`);
    item.setAttribute('aria-pressed', frame.at === chosen ? 'true' : 'false');
    item.title = stateLabel[frame.state];
    item.addEventListener('click', () => select(frame.at));
    return item;
  }));
}

export function renderGaps(container, gaps) {
  container.replaceChildren(...gaps.map(gap => node('p',
    `刻度 ${gap.began_at} 离开锁定 · ${gap.first_without_interval === null ? '仍可保持' : `刻度 ${gap.first_without_interval} 起无有效界`} · ${gap.right_censored ? '录制窗口内未恢复' : `刻度 ${gap.recovered_at} 重新锁定`}`
  )));
}

export function renderComparison(container, comparison, select) {
  const rows = comparison.frames.filter(row => row.candidate_changed || row.state_changed || row.output_changed);
  container.hidden = false;
  if (!rows.length) {
    container.replaceChildren(node('h2', '策略差异'), node('p', '所选刻度上没有候选或授时结果变化。'));
    return;
  }
  container.replaceChildren(table('策略差异', ['刻度', '原策略状态', '原授时界', '对照状态', '对照授时界', '候选变化'],
    rows.map(row => {
      const tick = node('button', String(row.at), 'token-button');
      tick.addEventListener('click', () => select(row.at));
      return [tick, stateLabel[row.left.state], range(row.left.interval_x2),
        stateLabel[row.right.state], range(row.right.interval_x2), row.candidate_changed ? '有' : '无'];
    })));
}
