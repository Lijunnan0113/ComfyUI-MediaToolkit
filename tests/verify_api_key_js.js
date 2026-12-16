const assert = require('node:assert/strict');
const fs = require('node:fs');
// 前端不得依赖安全上下文：删除全局 Web Crypto 后仍应正常工作。
delete globalThis.crypto;
const source = fs.readFileSync('web/api_key.js', 'utf8').replace(/^import .*;$/gm, '');
let extension;
// web/api_key.js 在 Vue 兜底查询与文档级事件委托时使用 document；离线测试提供最小 stub。
const documentStub = {
  listeners: {},
  addEventListener(name, fn) { (this.listeners[name] ||= []).push(fn); },
  removeEventListener(name, fn) {
    const list = this.listeners[name] || [];
    const index = list.indexOf(fn);
    if (index >= 0) list.splice(index, 1);
  },
  querySelector: () => null,
};
const app = { registerExtension: (ext) => { extension = ext; } };
new Function('app', 'document', source)(app, documentStub);
// nodeCreated 的 100ms 等待只为等宿主挂载控件；测试里直接提供控件元素，不必等待真实延时。
const realSetTimeout = setTimeout;
globalThis.setTimeout = (fn) => realSetTimeout(fn, 0);

function maskKey(value) {
  const text = String(value ?? '');
  if (!text) return '';
  if (text.length <= 12) return '•'.repeat(text.length);
  return text.slice(0, 6) + '•'.repeat(text.length - 12) + text.slice(-6);
}

function fakeElement() {
  const listeners = {};
  const element = {
    value: '', type: 'text', autocomplete: '', listeners, start: 0, end: 0,
    isConnected: true,
    select() { this.start = 0; this.end = this.value.length; },
    addEventListener(name, fn) { (listeners[name] ||= []).push(fn); },
    fire(name, event = {}) { for (const fn of listeners[name] || []) fn(event); },
  };
  return element;
}

const createdWidgets = [];

async function create(initial = '') {
  const input = fakeElement();
  const key = {
    name: 'api_key', label: 'API Key', options: {}, type: 'text',
    value: initial, callback: undefined, inputEl: undefined,
    element: { querySelector: (selector) => selector === 'input' ? input : null },
  };
  const other = { name: 'base_url', value: 'https://api.apiyi.com/' };
  const node = { comfyClass: 'MediaToolkit_GenerateImageByAPI', id: 136, widgets: [key, other] };
  await extension.nodeCreated(node);
  createdWidgets.push({ node, key, input });
  return { key, input };
}

function openClassicDialog(key) {
  const input = fakeElement();
  const dialog = { querySelector: (selector) => selector === 'input.value' ? input : null };
  let commit;
  const canvas = {
    prompt(title, value, callback) {
      input.value = String(value);
      commit = callback;
      return dialog;
    },
  };
  key.onClick({ canvas, e: {} });
  return { input, commit: (value) => commit(value) };
}

async function verify() {
  const other = { name: 'base_url', value: '', options: {} };
  await extension.nodeCreated({ comfyClass: 'MediaToolkit_GenerateImageByAPI', id: 135, widgets: [other] });
  assert.equal(other.serializeValue, undefined);
  assert.equal(other.callback, undefined);

  const { key, input } = await create();
  assert.equal(key.serializeValue(), '');
  assert.equal(input.type, 'password');
  assert.equal(input.autocomplete, 'off');

  // Vue 画布逐字输入：明文只留在输入元素与内存态，控件值保持遮罩（工作流快照不含明文）。
  const secret = 'sk-' + 'a'.repeat(30) + '-tail6';
  input.fire('focus');
  let partial = '';
  for (const ch of secret) {
    partial += ch;
    key.value = partial;
    key.callback(partial);
    assert.equal(key.serializeValue(), partial);
    assert.ok(key.value.includes('•') || key.value === '');
    assert.ok(!JSON.stringify({ v: key.value }).includes(partial));
  }
  input.value = partial;
  input.fire('blur');
  assert.equal(key.value, maskKey(secret));
  assert.equal(key.serializeValue(), secret);
  const maskedWorkflow = key.value;

  // Vue 画布整栏粘贴：粘贴经 document 捕获阶段委托，整栏替换内存态明文并写回输入框。
  const pasted = [];
  for (const raw of ['vue-paste-key-1234567890', 'vue-paste-key-0987654321']) {
    const field = await create(maskedWorkflow);
    const el = field.input;
    el.fire('focus');
    let prevented = false;
    let stopped = false;
    const pasteEvent = {
      target: el,
      clipboardData: { getData: () => raw },
      preventDefault() { prevented = true; },
      stopImmediatePropagation() { stopped = true; },
    };
    for (const fn of documentStub.listeners.paste || []) fn(pasteEvent);
    assert.equal(prevented, true);
    assert.equal(stopped, true);
    assert.equal(el.value, raw);
    assert.ok(field.key.value.includes('•'));
    assert.equal(field.key.serializeValue(), raw);
    // Vue 响应式状态随后把输入框值经 callback 写回；明文不进入控件值。
    field.key.callback(field.key.value);
    el.fire('blur');
    assert.equal(field.key.value, maskKey(raw));
    assert.equal(field.key.serializeValue(), raw);
    pasted.push(raw);
  }

  // 工作流重载后只剩遮罩：原样提交，由宿主按节点 ID 从本机记录恢复。
  const restored = await create(maskedWorkflow);
  assert.equal(restored.key.value, maskedWorkflow);
  assert.equal(restored.key.serializeValue(), maskedWorkflow);

  // 经典画布弹窗：粘贴时全选旧遮罩，确认后提交粘贴的完整值。
  for (const raw of ['canvas-paste-key-1234567890', 'canvas-paste-key-0987654321']) {
    const field = await create(maskedWorkflow);
    const dialog = openClassicDialog(field.key);
    assert.equal(dialog.input.type, 'password');
    assert.equal(dialog.input.value, maskedWorkflow);
    dialog.input.fire('paste');
    assert.equal(dialog.input.start, 0);
    assert.equal(dialog.input.end, maskedWorkflow.length);
    dialog.commit(raw);
    assert.equal(field.key.value, maskKey(raw));
    assert.equal(field.key.serializeValue(), raw);
    pasted.push(raw);
  }

  // 取消不改变原值；清空提交空串并清掉内存态。
  const cancelled = await create(maskedWorkflow);
  const cancelDialog = openClassicDialog(cancelled.key);
  cancelDialog.commit(maskedWorkflow);
  assert.equal(cancelled.key.serializeValue(), maskedWorkflow);
  cancelDialog.commit('');
  assert.equal(cancelled.key.value, '');
  assert.equal(cancelled.key.serializeValue(), '');

  // Vue 画布清空。
  const cleared = await create(maskedWorkflow);
  cleared.input.fire('focus');
  cleared.key.value = '';
  cleared.key.callback('');
  cleared.input.value = '';
  cleared.input.fire('blur');
  assert.equal(cleared.key.value, '');
  assert.equal(cleared.key.serializeValue(), '');

  // 短密钥全部遮罩；长密钥保留首尾。
  assert.equal(maskKey('test-secret'), '•'.repeat('test-secret'.length));
  assert.equal(maskKey(secret), secret.slice(0, 6) + '•'.repeat(secret.length - 12) + secret.slice(-6));

  // 清理后台轮询定时器，让 Node 进程自然退出。
  for (const created of createdWidgets) created.node?._mtkApiKeyCleanup?.();

  process.stdout.write(JSON.stringify({
    mask: maskKey('test-secret'),
    secret,
    maskedWorkflow,
    widgetValueStaysMasked: true,
    pastedCount: pasted.length,
    pastedMasks: pasted.map(maskKey),
  }));
}

verify().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
