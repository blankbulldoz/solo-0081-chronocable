import {api, fromFile, query} from './http.js';
import {node} from './format.js';
import {renderExchange, renderProof} from './proof.js';
import * as settings from './settings.js';
import {renderComparison, renderGaps, renderStrip} from './strip.js';
import {clearCrossComparison, formatGaps, parseCrossChecks, parseGapText, renderCrossComparison} from './cross.js';

const byId = id => document.getElementById(id);
const mainPolicy = byId('policy');
const alternate = byId('alternate');
const captureList = byId('capture-list');
const timeline = byId('timeline');
const comparison = byId('comparison');
const crossPanel = byId('cross-compare');
const crossResult = byId('cross-result');
const crossForm = byId('cross-controls');
const crossLeftCapture = byId('cross-left-capture');
const crossRightCapture = byId('cross-right-capture');
const crossLeftPolicy = byId('cross-left-policy');
const crossRightPolicy = byId('cross-right-policy');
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

function populateCaptureSelect(select, recordings, selected) {
  select.replaceChildren(new Option('选择录制', ''),
    ...recordings.map(record => new Option(record.label, record.id)));
  select.value = selected || '';
}

async function list() {
  const recordings = await api('captures');
  populateCaptureSelect(captureList, recordings, capture);
  populateCaptureSelect(crossLeftCapture, recordings, crossLeftCapture.value);
  populateCaptureSelect(crossRightCapture, recordings, crossRightCapture.value);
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

function readCrossSide(captureSelect, policyContainer, ticksInput, shiftInput, gapsInput) {
  const captureId = captureSelect.value;
  if (!captureId) throw new Error('请为两侧各选择一份已导入录制');
  const shift = shiftInput.valueAsNumber;
  if (!Number.isInteger(shift) || shift < -10000000 || shift > 10000000) {
    throw new Error('平移量需为 -10000000 至 10000000 的整数');
  }
  return {
    capture: captureId,
    ticks: settings.ticks(ticksInput),
    policy: settings.read(policyContainer),
    shift,
    gaps: parseGapText(gapsInput.value),
  };
}

async function runCrossComparison() {
  const maxAge = byId('cross-max-age').valueAsNumber;
  if (!Number.isInteger(maxAge) || maxAge < 0 || maxAge > 10000000) {
    throw new Error('最大引用年龄需为 0 至 10000000 的整数');
  }
  const body = {
    checks: parseCrossChecks(byId('cross-checks').value),
    max_age: maxAge,
    sides: {
      left: readCrossSide(crossLeftCapture, crossLeftPolicy,
        byId('cross-left-ticks'), byId('cross-left-shift'), byId('cross-left-gaps')),
      right: readCrossSide(crossRightCapture, crossRightPolicy,
        byId('cross-right-ticks'), byId('cross-right-shift'), byId('cross-right-gaps')),
    },
  };
  const data = await api('compare-sides', body);
  renderCrossComparison(crossResult, data, openSideRun);
  status(`两侧对照完成：${data.summary.comparable_count}/${data.summary.check_count} 个公共检查点可比，` +
    `首个实际看到分歧的位置为公共刻度 ${data.first_divergence ? data.first_divergence.at : '无'}。`);
}

crossForm.addEventListener('submit', event => {
  event.preventDefault();
  action(runCrossComparison);
});

function applyCrossScenario(scenario, capByFile) {
  const apply = (name, captureSelect, policyContainer, ticksId, shiftId, gapsId) => {
    const spec = scenario.sides[name];
    captureSelect.value = capByFile[spec.recording] || '';
    settings.setPolicy(policyContainer, spec.policy);
    byId(ticksId).value = spec.ticks.join(', ');
    byId(shiftId).value = spec.shift;
    byId(gapsId).value = formatGaps(spec.gaps);
  };
  apply('left', crossLeftCapture, crossLeftPolicy,
    'cross-left-ticks', 'cross-left-shift', 'cross-left-gaps');
  apply('right', crossRightCapture, crossRightPolicy,
    'cross-right-ticks', 'cross-right-shift', 'cross-right-gaps');
  byId('cross-checks').value = scenario.checks.join(', ');
  byId('cross-max-age').value = scenario.max_age;
}

byId('cross-example').addEventListener('click', () => action(async () => {
  const data = await api('two-side-example');
  const west = await api('captures', data.recordings.west);
  const east = await api('captures', data.recordings.east);
  await list();
  applyCrossScenario(data.scenario, {'side-west.json': west.id, 'side-east.json': east.id});
  await runCrossComparison();
  crossPanel.scrollIntoView?.({behavior: 'smooth', block: 'start'});
  status('两侧示例已导入并完成对照：密采样甲侧与锁定附近漏采的乙侧已按公共检查刻度对齐。');
}));

function openSideRun(runId, at) {
  action(async () => {
    const result = await api(query('run', {id: runId}));
    run = result;
    capture = result.capture;
    const meta = await api(query('capture', {id: result.capture}));
    byId('capture-title').textContent = meta.label;
    byId('capture-summary').textContent =
      `${meta.peers.length} 个来源 · ${meta.exchanges.length} 条交换 · 刻度 0–${meta.horizon}`;
    captureList.value = result.capture;
    const spans = await api(query('gaps', {run: result.id}));
    renderGaps(byId('gaps'), spans);
    reportLinks(result.id);
    await select(at);
    timeline.scrollIntoView?.({behavior: 'smooth', block: 'center'});
    status(`已载入该侧原生回放刻度 ${at} 的锁定轨迹与偏移证据。`);
  });
}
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
  settings.populate(crossLeftPolicy, defaults);
  settings.populate(crossRightPolicy, {...defaults, acquire: 3});
  clearCrossComparison(crossResult);
  await list();
  status('');
});
