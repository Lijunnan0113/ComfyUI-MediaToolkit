const assert = require('node:assert/strict');
const fs = require('node:fs');
globalThis.crypto ??= require('node:crypto').webcrypto;
const { path, publicKey } = JSON.parse(fs.readFileSync(0, 'utf8'));
const source = fs.readFileSync('web/api_key.js', 'utf8').replace(/^import .*;$/gm, '');
let extension;
let fetched = 0;
const api = {
  async fetchApi(url) {
    assert.equal(url, path);
    fetched++;
    return { ok: true, text: async () => publicKey };
  }
};
new Function('app', 'api', source)({ registerExtension: (ext) => { extension = ext; } }, api);
const create = (comfyClass = 'MediaToolkit_GenerateImageByAPI') => {
  const key = {
    name: 'api_key', label: 'API Key', options: {}, state: '',
    onClick({ canvas }) { canvas.prompt('Value', this.value, (v) => { this.value = v; }); },
    get value() { return this.state; },
    set value(v) { this.state = v; },
  };
  const base = { name: 'base_url', value: 'https://api.apiyi.com/' };
  extension.nodeCreated({ comfyClass, widgets: [key, base] });
  return { key, base };
};

// 模拟光标停在旧圆点中间的粘贴。经典画布点开才创建输入框，Vue 直接编辑。
function paste(key, mode, text) {
  const listeners = {};
  const input = {
    value: key.value, start: 3, end: 3,
    addEventListener(name, fn) { listeners[name] = fn; },
    select() { this.start = 0; this.end = this.value.length; },
  };
  let commit;
  if (mode === 'canvas') {
    const canvas = {
      prompt(title, value, callback) {
        input.value = value;
        commit = callback;
        return { querySelector: () => input };
      }
    };
    key.onClick({ canvas });
  } else {
    listeners.paste = key.options.onPaste;
    input.type = key.options.type;
    commit = (v) => { key.value = v; };
  }
  let prevented = false;
  listeners.paste?.({
    target: input, currentTarget: input,
    clipboardData: { getData: () => text },
    preventDefault() { prevented = true; },
  });
  if (!prevented) input.value = input.value.slice(0, input.start) + text + input.value.slice(input.end);
  if (mode === 'canvas' || !prevented) commit(input.value);
  return input;
}

async function verify() {
  assert.equal(create('OtherNode').key.serializeValue, undefined);
  const { key, base } = create();
  assert.equal(await key.serializeValue(), '');
  key.value = 'test-secret';
  assert.equal(key.value, '••••••••');
  assert.equal(fetched, 0);
  assert.equal(key.state, '••••••••');
  const [token, simultaneous] = await Promise.all([key.serializeValue(), key.serializeValue()]);
  assert.equal(token, simultaneous);
  assert.equal(await key.serializeValue(), token);
  assert.equal(fetched, 1);
  assert.ok(!JSON.stringify(key).includes('test-secret'));
  const restored = create().key;
  restored.value = key.value;
  assert.equal(await restored.serializeValue(), '••••••••');
  const pasted = [];
  for (const mode of ['canvas', 'vue']) {
    const field = create().key;
    field.value = key.value;
    for (const suffix of ['restored', 'replacement']) {
      const raw = 'test-' + mode + '-' + suffix;
      const editor = paste(field, mode, raw);
      const encrypted = await field.serializeValue();
      assert.match(encrypted, /^mtk-rsa1:/);
      assert.equal(editor.type, 'password');
      assert.equal(field.label, 'API Key');
      assert.equal(field.state, '••••••••');
      assert.equal(await field.serializeValue(), encrypted);
      assert.ok(!JSON.stringify(field).includes(raw));
      paste(field, mode, raw);
      assert.equal(await field.serializeValue(), encrypted);
      pasted.push(encrypted);
    }
    paste(field, mode, '••••••••');
    assert.match(field.label, /重新填写/);
    assert.equal(await field.serializeValue(), '••••••••');
    field.value = '';
    assert.equal(await field.serializeValue(), '');
  }
  assert.match(restored.label, /重新填写/);
  assert.equal(await restored.serializeValue(), '••••••••');
  base.value = 'https://relay.example';
  assert.equal(await key.serializeValue(), token);
  paste(key, 'vue', 'test-secret');
  const rebound = await key.serializeValue();
  assert.notEqual(rebound, token);
  key.value = '';
  assert.equal(await key.serializeValue(), '');
  key.value = 'test-secret';
  assert.notEqual(await key.serializeValue(), rebound);
  key.value = 'x'.repeat(319);
  await assert.rejects(key.serializeValue(), /318/);
  key.value = 'partial••••';
  assert.equal(await key.serializeValue(), '••••••••');
  key.value = 'fresh-key';
  const pending = key.serializeValue();
  key.value = '';
  await assert.rejects(pending, /重新排队/);
  assert.equal(await key.serializeValue(), '');
  process.stdout.write(JSON.stringify({ token, pasted, rebound }));
}
verify().catch((error) => { console.error(error); process.exitCode = 1; });
