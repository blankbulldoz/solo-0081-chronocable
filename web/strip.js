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

function calibrationEvents(frame) {
  const effect = frame.candidate.calibration;
  if (!effect) return [];
  const tightened = effect.tightened.map(item =>
    `${item.exchange} 收紧 ${range(item.before_x2)} → ${range(item.after_x2)}（${item.calibrations.join('、')}）`);
  const conflicts = effect.conflicts.map(item =>
    `${item.exchange} 冲突（${item.calibrations.join('、')}）`);
  return [...tightened, ...conflicts];
}

export function renderCalibration(container, result, select) {
  const rows = result.frames.filter(row => row.candidate_changed || row.state_changed
    || row.output_changed || calibrationEvents(row.right).length);
  container.hidden = false;
  if (!rows.length) {
    container.replaceChildren(node('h2', '标定差异'), node('p', '所选刻度上标定没有改变候选、状态或授时界。'));
    return;
  }
  container.replaceChildren(table('标定差异', ['刻度', '标定前状态', '标定前授时界', '标定后状态', '标定后授时界', '标定事件'],
    rows.map(row => {
      const tick = node('button', String(row.at), 'token-button');
      tick.addEventListener('click', () => select(row.at));
      const events = calibrationEvents(row.right);
      return [tick, stateLabel[row.left.state], range(row.left.interval_x2),
        stateLabel[row.right.state], range(row.right.interval_x2), events.length ? events.join('；') : '—'];
    })));
}
