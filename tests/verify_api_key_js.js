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
const storage = new Map();
const sessionStorage = {
  getItem: key => storage.get(key) ?? null,
  setItem: (key, value) => storage.set(key, value),
  removeItem: key => storage.delete(key),
};
const posts = [];
const app = { rootGraph: {id: 'workflow'}, registerExtension: (ext) => { extension = ext; } };
const api = {
  async fetchApi(path, options) {
    assert.equal(path, '/mediatoolkit/api-key');
    assert.equal(options.method, 'POST');
    const body = JSON.parse(options.body);
    const index = posts.push(body);
    const reference = body.api_key ? '⟦mtk:local⟧' + index : '';
    return {ok: body.api_key !== 'simulate-failure', json: async () => ({reference})};
  },
  queuePrompt(number, prompt, ...args) {
    assert.equal(this, api);
    assert.equal(number, -1);
    assert.deepEqual(args, [{partialExecutionTargets: ['180']}, 'tail']);
    return prompt;
  },
};
new Function('app', 'document', 'api', 'sessionStorage', source)(app, documentStub, api, sessionStorage);
extension.setup?.();
const timers = new Map();
let seq = 0;
globalThis.setInterval = globalThis.setTimeout = fn => { timers.set(++seq, fn); return seq; };
globalThis.clearInterval = globalThis.clearTimeout = id => timers.delete(id);
const tick = () => [...timers.values()].forEach(fn => fn());
const counts = () => ['input', 'paste'].map(k => documentStub.listeners[k]?.length ?? 0).concat(timers.size);
const originalBase = 'https://api.apiyi.com';
const nodeType = 'MediaToolkit_GenerateImageByAPI';
const refill = '⟦请重新填写 API Key⟧';
function exported(node, inputs = {}) {
  const [key, base] = node.widgets;
  const value = key.serializeValue(node, 0);
  assert.equal(value, '');
  return { class_type: nodeType, inputs: {api_key: value, base_url: base.value, ...inputs} };
}

async function queue(nodes, prompt) {
  app.rootGraph = {id: 'workflow', getNodeById: id => nodes[id]};
  const before = JSON.stringify(prompt);
  const sent = await api.queuePrompt(-1, prompt, {partialExecutionTargets: ['180']}, 'tail');
  assert.equal(JSON.stringify(prompt), before, '排队不得修改可导出的对象');
  return sent;
}

async function submitted(key, overrides = {}) {
  const {node} = createdWidgets.find(w => w.node.widgets.includes(key));
  const prompt = {workflow: {id: 'workflow'}, output: {[node.id]: exported(node, overrides)}};
  return (await queue({[node.id]: node}, prompt)).output[node.id].inputs.api_key;
}

const mask = '•'.repeat(8);
const posted = reference => posts[Number(reference.split('⟧')[1]) - 1];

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

async function create(initial = '', id = 136) {
  const input = fakeElement();
  const key = {
    name: 'api_key', label: 'API Key', options: {}, type: 'text',
    value: initial, callback: undefined, inputEl: undefined,
    element: { querySelector: (selector) => selector === 'input' ? input : null },
  };
  const other = { name: 'base_url', value: 'https://api.apiyi.com/' };
  const node = { comfyClass: 'MediaToolkit_GenerateImageByAPI', id, widgets: [key, other] };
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

// 跨回调、挂载与工作流重载。过期输入不得借用先前的缓存。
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
  tokens.dialog = await submitted(empty.key);

  const old = await start();
  const late = old.key.callback;
  const staleSerialize = old.key.serializeValue;
  old.key.callback(secret);
  old.node.onRemoved();
  old.node.onAdded();
  change(old, originalBase);
  late(secret);
  tokens.afterUndo = await submitted(old.key);
  old.key.callback(freshKey);
  late(secret);
  tokens.newValue = await submitted(old.key);
  tokens.oldReader = staleSerialize();

  const active = await start();
  active.key.callback(secret);
  const staleWrite = active.key.callback;
  change(active, originalBase);
  const saved = JSON.parse(JSON.stringify(active.key.value));
  active.key.value = secret; // Vue 先回写控件值，再调用早先捕获的回调。
  staleWrite(secret);
  assert.equal(active.key.value, saved);
  tokens.afterChange = await submitted(active.key);
  const reloaded = await create(saved);
  reloaded.node.onConfigure();
  tokens.reloaded = await submitted(reloaded.key);
  reloaded.input.fire('focus');
  reloaded.input.fire('blur');
  openClassicDialog(reloaded.key).commit(null);
  reloaded.node.onRemoved();
  reloaded.node.onAdded();
  tokens.cancelled = await submitted(reloaded.key);
  openClassicDialog(reloaded.key).commit('');
  tokens.cleared = await submitted(reloaded.key);

  const loaded = await create();
  loaded.key.value = saved;
  loaded.node.onConfigure();
  tokens.configured = await submitted(loaded.key);
  loaded.key.callback(freshKey);
  const beforeConfig = loaded.key.callback;
  loaded.node.onConfigure();
  beforeConfig(secret);
  tokens.afterConfigure = await submitted(loaded.key);
  const beforeInputChange = loaded.key.callback;
  loaded.key.inputEl = fakeElement();
  tick();
  loaded.key.value = secret;
  beforeInputChange(secret);
  assert.equal(loaded.key.value, mask);
  assert.equal(await submitted(loaded.key), tokens.afterConfigure);
  loaded.key.value = '••••••';
  loaded.node.onConfigure();
  assert.equal(await submitted(loaded.key), refill);

  const lateConfig = await start();
  const popup = openClassicDialog(lateConfig.key);
  popup.input.value = secret;
  lateConfig.base.value = originalBase;
  lateConfig.node.onConfigure();
  popup.commit(secret);
  tokens.configDuringEdit = await submitted(lateConfig.key);

  const vue = await start();
  vue.input.fire('focus');
  vue.input.value = secret;
  vue.base.value = originalBase;
  for (const fn of documentStub.listeners.input) fn({
    type: 'input', target: vue.input, stopImmediatePropagation() {},
  });
  tokens.edit = await submitted(vue.key);
  return { tokens, saved };
}

async function verify() {
  const other = { name: 'base_url', value: '', options: {} };
  const incomplete = { comfyClass: 'MediaToolkit_GenerateImageByAPI', id: 135, widgets: [other] };
  await extension.nodeCreated(incomplete);
  incomplete.onRemoved?.();
  assert.equal(other.serializeValue, undefined);
  assert.equal(other.callback, undefined);

  const secret = 'sk-' + 'a'.repeat(30) + '-tail6';
  const newKey = 'dummy-new-key-0987654321';
  const { key, input, node } = await create('', 180);
  assert.equal(key.serializeValue(), '');
  assert.equal(input.type, 'password');
  assert.equal(input.autocomplete, 'off');
  input.fire('focus');
  for (const ch of secret) {
    input.value += ch;
    key.value = input.value;
    key.callback(input.value);
    assert.equal(key.value, mask);
    assert.equal(exported(node).inputs.api_key, '');
  }
  assert.equal(posts.length, 0);
  input.fire('blur');
  assert.equal(input.value, mask);
  const local = await submitted(key);
  assert.equal(posts.length, 1);
  assert.equal(posted(local).api_key, secret);
  assert.equal(await submitted(key), local);
  assert.equal(await submitted(key, {base_url: 'https://other.example'}), refill);
  assert.equal(await submitted(key, {base_url: ['12', 0]}), refill);
  assert.deepEqual(await submitted(key, {api_key: ['42', 1]}), ['42', 1]);

  // 普通工作流只剩固定遮罩，刷新后同一标签页能取回引用。
  const restored = await create(mask, 180);
  restored.node.onConfigure();
  assert.equal(await submitted(restored.key), local);
  assert.equal(await submitted((await create(mask, 181)).key), refill);
  restored.node.graph = {rootGraph: {id: 'different-workflow'}};
  assert.equal(await submitted(restored.key), refill);
  assert.equal(posts.length, 1);

  const second = await create('', 23);
  openClassicDialog(second.key).commit(newKey);
  const prompt = {
    workflow: {id: 'workflow', nodes: [{id: 180, widgets_values: [key.value]}]},
    output: {
      '180': exported(node),
      '7:23': exported(second.node),
      '99': {class_type: 'Other', inputs: {api_key: ''}},
    },
  };
  const apiExport = JSON.parse(JSON.stringify(prompt.output));
  const nodes = {180: node, 7: {subgraph: {getNodeById: id => id === '23' && second.node}}};
  const sent = await queue(nodes, prompt);
  assert.equal(sent.output[180].inputs.api_key, local);
  assert.equal(posted(sent.output['7:23'].inputs.api_key).api_key, newKey);
  assert.equal(sent.output[99], prompt.output[99]);
  assert.equal(sent.workflow, prompt.workflow);
  assert.deepEqual(await queue(nodes, prompt), sent);
  assert.equal((await queue({}, prompt)).output[180].inputs.api_key, refill);
  const unrelated = {workflow: prompt.workflow, output: {99: prompt.output[99]}};
  assert.equal(await queue(nodes, unrelated), unrelated);
  const stale = {...prompt, workflow: {id: 'another'}};
  assert.equal((await queue(nodes, stale)).output[180].inputs.api_key, refill);
  assert.equal(posts.length, 2);
  const snapshot = [...storage];
  for (const value of [secret, newKey, secret.slice(0, 6), secret.slice(-6)]) {
    assert.ok(!JSON.stringify([snapshot, prompt, sent]).includes(value));
  }
  node.onRemoved();
  assert.equal((await queue(nodes, prompt)).output[180].inputs.api_key, refill);

  // Vue、经典弹窗都支持整栏粘贴替换；取消保留原值，主动清空使引用失效。
  const field = await create(mask, 180);
  for (const mode of ['vue', 'canvas']) {
    const raw = 'dummy-' + mode + '-replacement-key';
    if (mode === 'vue') {
      const el = field.input;
      el.fire('focus');
      let prevented = false, stopped = false;
      for (const fn of documentStub.listeners.paste) fn({
        type: "paste", target: el, clipboardData: { getData: () => raw },
        preventDefault() { prevented = true; }, stopImmediatePropagation() { stopped = true; },
      });
      assert.ok(prevented && stopped);
      assert.equal(el.value, raw);
      field.key.callback(field.key.value);
      el.fire('blur');
    } else {
      const dialog = openClassicDialog(field.key);
      assert.equal(dialog.input.type, 'password');
      assert.equal(dialog.input.value, mask);
      dialog.input.fire('paste');
      assert.equal(dialog.input.start, 0);
      assert.equal(dialog.input.end, mask.length);
      dialog.commit(raw);
    }
    assert.equal(field.key.value, mask);
    const reference = await submitted(field.key);
    assert.equal(posted(reference).api_key, raw);
    assert.ok(posted(reference).previous);
    openClassicDialog(field.key).commit(null);
    assert.equal(await submitted(field.key), reference);
  }
  openClassicDialog(field.key).commit('');
  assert.equal(await submitted(field.key), '');
  assert.equal(posts.at(-1).api_key, '');
  assert.equal(await submitted((await create(mask, 180)).key), refill);
  field.key.callback(secret);
  await submitted(field.key);
  field.input.fire('focus');
  field.input.value = '';
  field.key.callback('');
  field.input.fire('blur');
  assert.equal(await submitted(field.key), '');
  assert.equal(posts.at(-1).api_key, '');

  // 有焦点时排队会提交当前编辑。重复排队、未继续输入就失焦都不得重发。
  const editing = await create('', 183);
  const enter = value => {
    editing.input.value = value;
    for (const fn of documentStub.listeners.input) fn({
      type: 'input', target: editing.input, stopImmediatePropagation() {},
    });
  };
  const before = posts.length;
  editing.input.fire('focus');
  enter(secret);
  const firstEdit = await submitted(editing.key);
  assert.equal(await submitted(editing.key), firstEdit);
  editing.input.fire('blur');
  assert.equal(await submitted(editing.key), firstEdit);
  assert.equal(posts.length, before + 1);
  editing.input.fire('focus');
  enter(newKey);
  const duringQueue = submitted(editing.key);
  editing.input.fire('blur');
  assert.equal(posted(await duringQueue).api_key, newKey);
  assert.equal(posts.length, before + 2);
  editing.input.fire('focus');
  enter(secret);
  await submitted(editing.key);
  enter(newKey);
  editing.input.fire('blur');
  assert.equal(posted(await submitted(editing.key)).api_key, newKey);
  assert.equal(posts.length, before + 4);

  const switcher = await create();
  switcher.key.callback(secret);
  const bound = await submitted(switcher.key);
  switcher.base.value = '  https://api.apiyi.com/// ';
  switcher.base.callback(switcher.base.value);
  assert.equal(await submitted(switcher.key), bound);
  switcher.input.fire('focus');
  assert.equal(switcher.input.value, mask);
  switcher.base.value = 'https://api.apiyi.com:444';
  switcher.base.callback(switcher.base.value);
  assert.equal(switcher.key.value, refill);
  assert.equal(switcher.input.value, '');
  switcher.input.fire('blur');
  assert.equal(await submitted(switcher.key), refill);
  assert.equal(posts.at(-1).previous, bound);
  assert.equal(posts.at(-1).api_key, '');
  assert.equal(posts.at(-1).base_url, originalBase);
  assert.ok(![...storage.values()].includes(bound));
  openClassicDialog(switcher.key).commit(newKey);
  const paired = posted(await submitted(switcher.key));
  assert.equal(paired.api_key, newKey);
  assert.equal(paired.base_url, switcher.base.value);
  switcher.base.value += '/prefix';
  const beforeExport = posts.length;
  exported(switcher.node);
  await Promise.resolve();
  assert.equal(posts.length, beforeExport);
  assert.equal(await submitted(switcher.key), refill);
  switcher.key.callback('');
  assert.equal(await submitted(switcher.key), '');
  const fastSwitch = await create('', 184);
  const firstPost = posts.length;
  fastSwitch.key.callback(secret);
  fastSwitch.base.value = 'https://another.example';
  fastSwitch.base.callback(fastSwitch.base.value);
  fastSwitch.key.callback(newKey);
  const latest = await submitted(fastSwitch.key);
  assert.deepEqual(posts.slice(firstPost).map(p => [p.base_url, p.api_key]), [
    [originalBase, secret], [originalBase, ''], [fastSwitch.base.value, newKey],
  ]);
  assert.equal(posted(posts[firstPost + 1].previous), posts[firstPost]);
  assert.equal(posted(latest).api_key, newKey);
  assert.equal(await submitted((await create(mask, 184)).key), refill);

  // 清空请求未送达时，本标签页也不能在刷新后再用已清空的引用。
  const disconnected = await create('', 185);
  disconnected.key.callback(secret);
  await submitted(disconnected.key);
  const fetch = api.fetchApi;
  api.fetchApi = async () => { throw new Error('offline'); };
  disconnected.key.callback('');
  assert.equal(await submitted(disconnected.key), refill);
  api.fetchApi = fetch;
  assert.equal(await submitted((await create(mask, 185)).key), refill);

  const linked = await create(mask);
  linked.node.inputs = [{name: 'base_url', link: 0}];
  assert.equal(await submitted(linked.key), refill);

  const emptyField = await create('', 182);
  emptyField.input.fire('focus');
  for (const fn of documentStub.listeners.paste) fn({
    type: "paste", target: emptyField.input, clipboardData: {getData: () => mask},
    preventDefault() {}, stopImmediatePropagation() {},
  });
  emptyField.input.fire('blur');
  assert.equal(await submitted(emptyField.key), refill, '粘贴遮罩不得回退为环境密钥');

  const failure = await create();
  failure.key.callback('simulate-failure');
  assert.equal(await submitted(failure.key), refill);
  assert.equal(failure.key.value, refill);
  const {tokens, saved} = await credentialTransitions(secret, newKey);
  assert.equal(saved, refill);
  for (const name of ['dialog', 'afterUndo', 'afterChange', 'edit', 'reloaded', 'cancelled', 'configured', 'configDuringEdit']) {
    assert.equal(tokens[name], refill, name);
  }
  for (const name of ['newValue', 'afterConfigure']) assert.equal(posted(tokens[name]).api_key, newKey);
  assert.equal(tokens.cleared, '');
  assert.equal(tokens.oldReader, '');
  for (const {node} of createdWidgets) node.onRemoved();
  const start = counts();
  assert.deepEqual(start, [0, 0, 0]);
  for (let i = 0; i < 20; i++) {
    const node = {
      comfyClass: 'MediaToolkit_GenerateImageByAPI', widgets: [],
      onRemoved(arg) { assert.equal(this, node); return arg; },
      onAdded(arg) { assert.equal(this, node); return arg; },
    };
    node.id = 2;
    createdWidgets.push({node});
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
    node.widgets[0] = {name:'api_key', value:mask, inputEl: fakeElement()};
    tick();
    assert.equal(fresh.value, '');
    assert.equal(posted(await submitted(node.widgets[0])).api_key, secret);
    const late = node.widgets[0].serializeValue;
    node.onRemoved(i);
    node.onRemoved(i);
    dialog.commit(secret);
    tick();
    assert.ok(!late().includes(secret));
    assert.deepEqual(counts(), start);
  }

  process.stdout.write(JSON.stringify({mask, secret, export: apiExport, sent, storage: snapshot, post: posted(local)}));
}

verify().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
