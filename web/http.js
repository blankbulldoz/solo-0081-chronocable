export async function api(path, body) {
  const options = body === undefined ? {} : {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body),
  };
  const response = await fetch(`/api/${path}`, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || '请求失败');
  return data;
}

export function query(path, args) {
  return `${path}?${new URLSearchParams(args)}`;
}

export async function fromFile(input) {
  const file = input.files[0];
  if (!file) return null;
  if (file.size > 24 * 1024 * 1024) throw new Error('文件超过 24 MiB');
  const body = await file.text();
  input.value = '';
  // Send the original JSON text so large integer timestamps remain exact.
  const path = input.id === 'verify-file' ? 'verify' : 'captures';
  const response = await fetch(`/api/${path}`, {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body,
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || '导入失败');
  return data;
}
