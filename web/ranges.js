import {node, range} from './format.js';

export function drawRanges(container, data) {
  const continuation = data.frame.continuation;
  const lines = [
    ...data.sources.filter(view => view.chosen).map(view => [view.peer.label, view.chosen.interval_x2, '#4c8bb6']),
    ...data.frame.candidate.peaks_x2.map((interval, index) => [`峰值 ${index + 1}`, interval, '#ad741b']),
  ];
  if (continuation) {
    lines.push(['扩张旧锚', continuation.held_anchor_x2, '#6a5acd']);
    lines.push(['命中峰', continuation.peak_x2, '#b5651d']);
  }
  if (data.frame.interval_x2) lines.push(['实际授时界', data.frame.interval_x2, '#18847b']);
  container.replaceChildren();
  if (!lines.length) return;
  const limit = lines.flatMap(([, bounds]) => bounds);
  const low = Math.min(...limit);
  const high = Math.max(...limit);
  const position = value => high === low ? 250 : 6 + (value - low) * 488 / (high - low);
  const grid = node('div', '', 'range-grid');
  for (const [label, bounds, color] of lines) {
    const canvas = node('canvas', '', 'range-track');
    canvas.width = 500;
    canvas.height = 14;
    canvas.setAttribute('aria-hidden', 'true');
    const ctx = canvas.getContext('2d');
    const start = position(bounds[0]);
    ctx.fillStyle = color;
    ctx.fillRect(start - 2, 2, Math.max(4, position(bounds[1]) - start + 4), 10);
    grid.append(node('b', label), canvas, node('span', range(bounds), 'stamp'));
  }
  container.append(grid);
}
