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
const timers = new Map();
let seq = 0;
globalThis.setInterval = globalThis.setTimeout = fn => { timers.set(++seq, fn); return seq; };
globalThis.clearInterval = globalThis.clearTimeout = id => timers.delete(id);
const tick = () => [...timers.values()].forEach(fn => fn());
const counts = () => ['input', 'paste'].map(k => documentStub.listeners[k]?.length ?? 0).concat(timers.size);
const originalBase = 'https://api.apiyi.com';
function submitted(key) {
  const value = key.serializeValue();
  if (!value || value.includes('•')) return value;
  assert.ok(value.startsWith('⟦mtk:1⟧'));
  const [address, raw] = JSON.parse(value.slice('⟦mtk:1⟧'.length));
  assert.equal(address, originalBase);
  return raw;
}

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
    removeEventListener(name, fn) { listeners[name] = (listeners[name] || []).filter(f => f !== fn); },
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
  return { key, input, node, base: other };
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

// 跨回调、挂载与工作流重载。将排队值交给 Python 经 SDK 执行并核对本机记录。
async function credentialTransitions(secret, freshKey) {
  const source = "https://vendor-a.example";
  const change = (field, url) => {
    field.base.value = url;
    field.base.callback(url);
  };
  const start = async () => {
    const field = await create();
    change(field, source);
    return field;
  };
  const tokens = {};
  const empty = await start();
  const dialog = openClassicDialog(empty.key);
  dialog.input.value = secret;
  change(empty, originalBase);
  dialog.commit(secret);
  tokens.dialog = empty.key.serializeValue();

  const old = await start();
  const late = old.key.callback;
  const staleSerialize = old.key.serializeValue;
  old.key.callback(secret);
  old.node.onRemoved();
  old.node.onAdded();
  change(old, originalBase);
  late(secret);
  tokens.afterUndo = old.key.serializeValue();
  old.key.callback(freshKey);
  late(secret);
  tokens.newValue = old.key.serializeValue();
  tokens.oldReader = staleSerialize();

  const active = await start();
  active.key.callback(secret);
  const staleWrite = active.key.callback;
  change(active, originalBase);
  const saved = JSON.parse(JSON.stringify(active.key.value));
  active.key.value = secret; // Vue 先回写控件值，再调用早先捕获的回调。
  staleWrite(secret);
  assert.equal(active.key.value, saved);
  tokens.afterChange = active.key.serializeValue();
  const reloaded = await create(saved);
  reloaded.node.onConfigure();
  tokens.reloaded = reloaded.key.serializeValue();
  reloaded.input.fire('focus');
  reloaded.input.fire('blur');
  openClassicDialog(reloaded.key).commit(null);
  reloaded.node.onRemoved();
  reloaded.node.onAdded();
  tokens.cancelled = reloaded.key.serializeValue();
  openClassicDialog(reloaded.key).commit('');
  tokens.cleared = reloaded.key.serializeValue();

  const loaded = await create();
  loaded.key.value = saved;
  loaded.node.onConfigure();
  tokens.configured = loaded.key.serializeValue();
  loaded.key.callback(freshKey);
  const beforeConfig = loaded.key.callback;
  loaded.node.onConfigure();
  beforeConfig(secret);
  tokens.afterConfigure = loaded.key.serializeValue();
  const beforeInputChange = loaded.key.callback;
  loaded.key.inputEl = fakeElement();
  tick();
  loaded.key.value = secret;
  beforeInputChange(secret);
  assert.equal(loaded.key.value, maskKey(freshKey));
  assert.equal(loaded.key.serializeValue(), tokens.afterConfigure);
  loaded.key.value = '••••••';
  loaded.node.onConfigure();
  assert.equal(loaded.key.serializeValue(), '••••••');

  const lateConfig = await start();
  const popup = openClassicDialog(lateConfig.key);
  popup.input.value = secret;
  lateConfig.base.value = originalBase;
  lateConfig.node.onConfigure();
  popup.commit(secret);
  tokens.configDuringEdit = lateConfig.key.serializeValue();

  const vue = await start();
  vue.input.fire('focus');
  vue.input.value = secret;
  vue.base.value = originalBase;
  for (const fn of documentStub.listeners.input) fn({
    type: 'input', target: vue.input, stopImmediatePropagation() {},
  });
  tokens.edit = vue.key.serializeValue();
  return { tokens, saved };
}

async function verify() {
  const other = { name: 'base_url', value: '', options: {} };
  const incomplete = { comfyClass: 'MediaToolkit_GenerateImageByAPI', id: 135, widgets: [other] };
  await extension.nodeCreated(incomplete);
  incomplete.onRemoved?.();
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
    assert.equal(submitted(key), partial);
    assert.ok(key.value.includes('•') || key.value === '');
    assert.ok(!JSON.stringify({ v: key.value }).includes(partial));
  }
  input.value = partial;
  input.fire('blur');
  assert.equal(key.value, maskKey(secret));
  assert.equal(submitted(key), secret);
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
      type: "paste", target: el,
      clipboardData: { getData: () => raw },
      preventDefault() { prevented = true; },
      stopImmediatePropagation() { stopped = true; },
    };
    for (const fn of documentStub.listeners.paste || []) fn(pasteEvent);
    assert.equal(prevented, true);
    assert.equal(stopped, true);
    assert.equal(el.value, raw);
    assert.ok(field.key.value.includes('•'));
    assert.equal(submitted(field.key), raw);
    // Vue 响应式状态随后把输入框值经 callback 写回；明文不进入控件值。
    field.key.callback(field.key.value);
    el.fire('blur');
    assert.equal(field.key.value, maskKey(raw));
    assert.equal(submitted(field.key), raw);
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
    assert.equal(submitted(field.key), raw);
    pasted.push(raw);
  }

  // 取消不改变原值；清空提交空串并清掉内存态。
  const cancelled = await create(maskedWorkflow);
  const cancelDialog = openClassicDialog(cancelled.key);
  cancelDialog.commit(maskedWorkflow);
  assert.equal(cancelled.key.serializeValue(), maskedWorkflow);
  openClassicDialog(cancelled.key).commit('');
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

  const bound = key.serializeValue();
  const switcher = await create();
  switcher.key.callback(secret);
  switcher.base.value = '  https://api.apiyi.com/// ';
  switcher.base.callback(switcher.base.value);
  assert.equal(switcher.key.serializeValue(), bound);
  switcher.input.fire('focus');
  assert.equal(switcher.input.value, secret);
  switcher.base.value = 'https://api.apiyi.com:444';
  switcher.base.callback(switcher.base.value);
  const invalid = switcher.key.serializeValue();
  assert.ok(invalid && !invalid.includes(secret));
  assert.match(switcher.key.value, /重新填写/);
  assert.equal(switcher.input.value, '');
  switcher.input.fire('blur');
  assert.equal(switcher.key.serializeValue(), invalid);
  assert.equal(key.serializeValue(), bound);
  const newKey = 'new-test-value-098765';
  openClassicDialog(switcher.key).commit(newKey);
  const paired = switcher.key.serializeValue();
  assert.ok(paired.includes(newKey) && !paired.includes(secret));
  switcher.base.value += '/prefix';
  assert.equal(switcher.key.serializeValue(), invalid);
  switcher.key.callback('');
  assert.equal(switcher.key.serializeValue(), '');
  const linked = await create(secret);
  linked.node.inputs = [{name: 'base_url', link: 0}];
  assert.equal(linked.key.serializeValue(), invalid);
  const loaded = await create();
  loaded.key.value = maskedWorkflow;
  loaded.base.value = 'https://other.example';
  loaded.node.onConfigure();
  assert.equal(loaded.key.serializeValue(), maskedWorkflow);
  loaded.base.value = originalBase;
  assert.equal(loaded.key.serializeValue(), invalid);

  const transitions = await credentialTransitions(secret, newKey);
  for (const {node} of createdWidgets) node.onRemoved();
  const start = counts();
  assert.deepEqual(start, [0, 0, 0]);
  for (let i = 0; i < 20; i++) {
    const node = {
      comfyClass: 'MediaToolkit_GenerateImageByAPI', widgets: [],
      onRemoved(arg) { assert.equal(this, node); return arg; },
      onAdded(arg) { assert.equal(this, node); return arg; },
    };
    extension.nodeCreated(node);
    assert.equal(node.onRemoved(i), i);
    tick();
    assert.deepEqual(counts(), start);
    node.widgets = [{name:'api_key', value:''}, {name:'base_url',value:originalBase}];
    assert.equal(node.onAdded(i), i);
    node.onAdded(i);
    const first = node.widgets[0];
    const old = fakeElement();
    first.inputEl = old;
    tick();
    first.callback(secret);
    old.fire('focus');
    const fresh = fakeElement();
    first.inputEl = fresh;
    tick();
    assert.equal(old.value, '');
    assert.equal(old.listeners.focus.length, 0);
    let handled = 0;
    for (const fn of documentStub.listeners.paste) fn({
      type: "paste", target:fresh, clipboardData:{getData:()=>secret}, preventDefault(){handled++;}, stopImmediatePropagation(){}
    });
    assert.equal(handled, 1);
    const dialog = openClassicDialog(first);
    node.widgets[0] = {name:'api_key', value:maskedWorkflow, inputEl: fakeElement()};
    tick();
    assert.equal(fresh.value, '');
    assert.equal(submitted(node.widgets[0]), secret);
    const late = node.widgets[0].serializeValue;
    node.onRemoved(i);
    node.onRemoved(i);
    dialog.commit(secret);
    tick();
    assert.ok(!late().includes(secret));
    assert.deepEqual(counts(), start);
  }

  process.stdout.write(JSON.stringify({
    mask: maskKey('test-secret'),
    secret,
    maskedWorkflow, bound, invalid, paired, newKey, transitions,
    widgetValueStaysMasked: true,
    pastedCount: pasted.length,
    pastedMasks: pasted.map(maskKey),
  }));
}

verify().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
