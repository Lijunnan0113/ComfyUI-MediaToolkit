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
    name: 'api_key', inputEl: {}, state: '',
    get value() { return this.state; },
    set value(v) { this.state = v; },
  };
  const base = { name: 'base_url', value: 'https://api.apiyi.com/' };
  extension.nodeCreated({ comfyClass, widgets: [key, base] });
  return { key, base };
};
async function verify() {
  assert.equal(create('OtherNode').key.serializeValue, undefined);
  const { key, base } = create();
  assert.equal(await key.serializeValue(), '');
  key.value = 'test-secret';
  assert.equal(key.inputEl.type, 'password');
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
  base.value = 'https://relay.example';
  assert.equal(await key.serializeValue(), token);
  key.value = '';
  assert.equal(await key.serializeValue(), '');
  key.value = 'second-key';
  assert.notEqual(await key.serializeValue(), token);
  key.value = 'x'.repeat(319);
  await assert.rejects(key.serializeValue(), /318/);
  key.value = 'partial••••';
  assert.equal(await key.serializeValue(), '••••••••');
  key.value = 'fresh-key';
  const pending = key.serializeValue();
  key.value = '';
  await assert.rejects(pending, /重新排队/);
  assert.equal(await key.serializeValue(), '');
  process.stdout.write(token);
}
verify().catch((error) => { console.error(error); process.exitCode = 1; });
