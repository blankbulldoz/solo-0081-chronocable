import {node} from './format.js';

const fields = [
  ['window', '窗口名额（批次）', 1, 64], ['fresh', '年龄上限', 1, 10000000],
  ['quorum', '独立域门槛', 1, 32], ['acquire', '连续获取次数', 1, 128],
  ['hold', '保持上限', 0, 10000000], ['drift', '每刻度扩界 μs', 0, 1000000],
];

const hints = {
  window: '无批次录制按最近 N 条交换留窗；带探测批次的来源按批次计数，同一来源的一个批次占一个名额。',
};

export function populate(container, values) {
  for (const [name, title, min, max] of fields) {
    const label = node('label', title);
    if (hints[name]) label.title = hints[name];
    const input = node('input');
    Object.assign(input, {type: 'number', name, min, max, required: true, value: values[name]});
    label.append(input);
    container.append(label);
  }
}

export function read(container) {
  return Object.fromEntries([...container.querySelectorAll('input')].map(input => [input.name, input.valueAsNumber]));
}

export function setPolicy(container, values) {
  for (const input of container.querySelectorAll('input')) input.value = values[input.name];
}

export function ticks(input) {
  const values = input.value.trim().split(/[\s,，]+/);
  if (values.some(value => !/^\d+$/.test(value))) throw new Error('请输入以逗号分隔的整数刻度');
  return values.map(Number);
}
