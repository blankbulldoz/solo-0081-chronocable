import {node} from './format.js';

const fields = [
  ['window', '窗口交换数', 1, 64], ['fresh', '年龄上限', 1, 10000000],
  ['quorum', '独立域门槛', 1, 32], ['acquire', '连续获取次数', 1, 128],
  ['hold', '保持上限', 0, 10000000], ['drift', '每刻度扩界 μs', 0, 1000000],
];

export function populate(container, values) {
  for (const [name, title, min, max] of fields) {
    const label = node('label', title);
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
