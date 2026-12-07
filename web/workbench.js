import {api, fromFile, query} from './http.js';
import {node} from './format.js';
import {renderExchange, renderProof} from './proof.js';
import * as settings from './settings.js';
import {renderComparison, renderGaps, renderStrip} from './strip.js';

const byId = id => document.getElementById(id);
const mainPolicy = byId('policy');
const alternate = byId('alternate');
const captureList = byId('capture-list');
const timeline = byId('timeline');
const comparison = byId('comparison');
const notices = byId('status');
const tickInput = byId('ticks');
const proof = {stamp: byId('frame-stamp'), result: byId('result'), plot: byId('plot'),
  sources: byId('source-table'), exchange: byId('exchange')};
let capture = null;
let run = null;
let busy = false;
let evidenceRequest = 0;
let exchangeRequest = 0;

function status(message, error = false) {
  notices.textContent = message;
  notices.classList.toggle('error', error);
}

async function action(work) {
  if (busy) return;
  busy = true;
  status('正在处理…');
  try {
    await work();
  } catch (error) {
    status(error.message, true);
  } finally {
    busy = false;
  }
}

function reportLinks(id) {
  for (const path of ['bundle', 'report']) {
    const link = byId(path);
    if (id) link.href = `/api/${query(path, {run: id})}`;
    else link.removeAttribute('href');
    link.setAttribute('aria-disabled', id ? 'false' : 'true');
  }
}

async function select(at) {
  const stamp = ++evidenceRequest;
  ++exchangeRequest;
  const current = run;
  renderStrip(timeline, current.frames, at, select);
  try {
    const data = await api(query('evidence', {run: current.id, at}));
    if (stamp !== evidenceRequest) return;
    renderProof(proof, data, async exchange => {
      const own = ++exchangeRequest;
      try {
        const item = await api(query('exchange', {capture: current.capture, exchange}));
        if (stamp === evidenceRequest && own === exchangeRequest) renderExchange(proof.exchange, item);
      } catch (error) {
        if (stamp === evidenceRequest && own === exchangeRequest) status(error.message, true);
      }
    });
  } catch (error) {
    if (stamp === evidenceRequest) status(error.message, true);
  }
}

async function showRun(result) {
  const spans = await api(query('gaps', {run: result.id}));
  run = result;
  renderGaps(byId('gaps'), spans);
  reportLinks(run.id);
  const first = run.frames.find(frame => frame.state === 'locked') || run.frames[0];
  await select(first.at);
}

async function choose(id, resetTicks = true) {
  const data = await api(query('capture', {id}));
  ++evidenceRequest;
  capture = id;
  run = null;
  byId('capture-title').textContent = data.label;
  byId('capture-summary').textContent = `${data.peers.length} 个来源 · ${data.exchanges.length} 条交换 · 刻度 0–${data.horizon}`;
  if (resetTicks) tickInput.value = [...new Set([0, ...data.exchanges.map(item => item.at), data.horizon])]
    .sort((a, b) => a - b).filter((_, i, values) => i % Math.ceil(values.length / 400) === 0).join(', ');
  captureList.value = id;
  timeline.replaceChildren();
  byId('gaps').replaceChildren();
  proof.result.replaceChildren(node('p', '计算回放后查看证据。', 'muted'));
  proof.stamp.textContent = '';
  proof.sources.replaceChildren();
  proof.plot.replaceChildren();
  proof.exchange.hidden = true;
  comparison.hidden = true;
  reportLinks(null);
}

async function list() {
  const recordings = await api('captures');
  captureList.replaceChildren(new Option('选择录制', ''), ...recordings.map(record => new Option(record.label, record.id)));
  captureList.value = capture || '';
}

function input() {
  if (!capture) throw new Error('请先载入录制');
  return {capture, ticks: settings.ticks(tickInput)};
}

byId('controls').addEventListener('submit', event => {
  event.preventDefault();
  action(async () => {
    const result = await api('replay', {...input(), policy: settings.read(mainPolicy)});
    comparison.hidden = true;
    await showRun(result);
    status('回放已封存至本机。');
  });
});
byId('compare').addEventListener('click', () => action(async () => {
  if (!byId('controls').reportValidity()) { status('请检查策略字段。', true); return; }
  const data = await api('compare', {...input(), left: settings.read(mainPolicy), right: settings.read(alternate)});
  await showRun(await api(query('run', {id: data.left})));
  renderComparison(comparison, data, select);
  status('两套策略已按观测刻度对齐。');
}));
captureList.addEventListener('change', () => action(async () => {
  if (!captureList.value) { captureList.value = capture || ''; status('请选择一份已导入录制。'); return; }
  await choose(captureList.value);
  status('录制已选中。');
}));
byId('example').addEventListener('click', () => action(async () => {
  // Use the raw text to retain integer timestamps through the browser.
  const example = await fetch('/api/example');
  const response = await fetch('/api/captures', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: await example.text()});
  const data = await response.json();
  if (!response.ok) throw new Error(data.error);
  await list();
  await choose(data.id, false);
  tickInput.value = '1, 4, 8, 13, 17, 23, 25, 29, 34, 40, 45';
  const defaults = await api('defaults');
  settings.setPolicy(mainPolicy, defaults);
  await showRun(await api('replay', {...input(), policy: defaults}));
  status('示例已载入并计算。');
}));
byId('batch-example').addEventListener('click', () => action(async () => {
  // The batch scenario is posted as raw text so every integer stays exact.
  const example = await fetch('/api/batch-example');
  const response = await fetch('/api/captures', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: await example.text()});
  const data = await response.json();
  if (!response.ok) throw new Error(data.error);
  await list();
  await choose(data.id, false);
  tickInput.value = '1, 2, 4, 6, 8, 9, 10, 11, 12, 13, 14, 16, 18, 20, 22, 24, 28, 33, 36, 40, 44, 48, 50';
  const defaults = await api('defaults');
  const batchPolicy = {...defaults, window: 3, fresh: 8, hold: 15};
  settings.setPolicy(mainPolicy, batchPolicy);
  await showRun(await api('replay', {capture, ticks: settings.ticks(tickInput), policy: settings.read(mainPolicy)}));
  status('批次核对示例已计算：点刻度 16 看窗口外补报与刚到期解释，点 22 看落选传到共识和锚点。');
}));
byId('capture-file').addEventListener('change', event => action(async () => {
  const data = await fromFile(event.target);
  if (!data) { status(''); return; }
  await list();
  await choose(data.id);
  status('录制已导入。');
}));
byId('verify-file').addEventListener('change', event => action(async () => {
  const data = await fromFile(event.target);
  if (!data) { status(''); return; }
  const restored = await api(query('run', {id: data.replay}));
  await list();
  await choose(data.capture, false);
  tickInput.value = restored.ticks.join(', ');
  settings.setPolicy(mainPolicy, restored.policy);
  await showRun(restored);
  status('复核件的摘要与独立重放一致。');
}));

action(async () => {
  const defaults = await api('defaults');
  settings.populate(mainPolicy, defaults);
  settings.populate(alternate, {...defaults, quorum: 3});
  await list();
  status('');
});
