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
  const toggle = node('label', '分歧延续');
  toggle.classList.add('switch-field');
  const checkbox = node('input');
  Object.assign(checkbox, {type: 'checkbox', name: 'extend'});
  checkbox.checked = Boolean(values.extend);
  toggle.append(checkbox, node('span', '旧锚点未过期且扩张后只与一个达标峰相交时延续'));
  container.append(toggle);
}

export function read(container) {
  const values = Object.fromEntries([...container.querySelectorAll('input[type="number"]')]
    .map(input => [input.name, input.valueAsNumber]));
  values.extend = container.querySelector('input[name="extend"]').checked;
  return values;
}

export function setPolicy(container, values) {
  for (const input of container.querySelectorAll('input[type="number"]')) input.value = values[input.name];
  container.querySelector('input[name="extend"]').checked = Boolean(values.extend);
}

export function ticks(input) {
  const values = input.value.trim().split(/[\s,，]+/);
  if (values.some(value => !/^\d+$/.test(value))) throw new Error('请输入以逗号分隔的整数刻度');
  return values.map(Number);
}
