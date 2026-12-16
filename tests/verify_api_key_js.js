const assert = require('node:assert/strict');
const fs = require('node:fs');
// 前端不得依赖安全上下文：删除全局 Web Crypto 后仍应正常工作。
delete globalThis.crypto;
const source = fs.readFileSync('web/api_key.js', 'utf8').replace(/^import .*;$/gm, '');
let extension;
const prompts = [];
const app = {
  registerExtension: (ext) => { extension = ext; },
  canvas: {
    prompt(title, value, callback, event, multiline) {
      const input = {
        value: String(value), type: 'text', autocomplete: '', start: 0, end: 0,
        addEventListener(name, fn) { this.listeners[name] = fn; },
        select() { this.start = 0; this.end = this.value.length; },
        listeners: {},
      };
      prompts.push({ title, value, callback, event, multiline, input });
      return { querySelector: (selector) => selector === 'input.value' ? input : null };
    },
  },
};
new Function('app', source)(app);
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
const mask = (raw) => raw.length <= 16 ? '•'.repeat(raw.length) : raw.slice(0, 6) + '•'.repeat(raw.length - 12) + raw.slice(-6);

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

function verify() {
  assert.equal(create('OtherNode').key.serializeValue, undefined);
  const { key, base } = create();
  assert.equal(key.serializeValue(), '');
  key.value = 'test-secret';
  assert.equal(key.value, mask('test-secret'));
  assert.equal(key.state, mask('test-secret'));
  assert.equal(key.serializeValue(), 'test-secret');
  assert.equal(key.label, 'API Key');
  assert.ok(!JSON.stringify(key).includes('test-secret'));

  const longKey = 'sk-' + 'a'.repeat(30) + '-tail6';
  key.value = longKey;
  assert.equal(key.value, mask(longKey));
  assert.ok(key.value.includes('•') && !key.value.includes(longKey));
  assert.equal(key.serializeValue(), longKey);
  const maskedWorkflow = key.value;

  // 工作流重载后只剩遮罩：原样交给宿主按节点 ID 恢复。
  const restored = create().key;
  restored.value = maskedWorkflow;
  assert.equal(restored.value, maskedWorkflow);
  assert.equal(restored.serializeValue(), maskedWorkflow);

  const pasted = [];
  for (const mode of ['canvas', 'vue']) {
    const field = create().key;
    field.value = maskedWorkflow;
    for (const suffix of ['restored', 'replacement']) {
      const raw = 'test-' + mode + '-' + suffix;
      const editor = paste(field, mode, raw);
      assert.equal(editor.type, 'password');
      assert.equal(field.label, 'API Key');
      assert.equal(field.value, mask(raw));
      assert.equal(field.state, mask(raw));
      assert.equal(field.serializeValue(), raw);
      assert.equal(field.serializeValue(), raw);
      assert.ok(!JSON.stringify(field).includes(raw));
      paste(field, mode, raw);
      assert.equal(field.serializeValue(), raw);
      pasted.push(raw);
    }
    paste(field, mode, '••••••••');
    assert.equal(field.serializeValue(), '••••••••');
    field.value = '';
    assert.equal(field.value, '');
    assert.equal(field.serializeValue(), '');
  }

  // 切换服务地址不触发本地加密或报错；遮罩交由宿主判断地址是否匹配。
  base.value = 'https://relay.example';
  assert.equal(key.serializeValue(), longKey);
  paste(key, 'vue', '••••••••');
  assert.equal(key.serializeValue(), '••••••••');
  key.value = '';
  assert.equal(key.serializeValue(), '');

  // 宿主回写显示值不算编辑，不能丢弃内存中的完整密钥。
  const retained = create().key;
  retained.value = 'raw-secret-key-value-123456';
  const display = retained.value;
  retained.value = display;
  assert.equal(retained.serializeValue(), 'raw-secret-key-value-123456');

  // 旧工作流中的明文在加载时遮罩显示，但序列化仍提交原文并更新进程内存记录。
  const legacy = create().key;
  legacy.value = 'legacy-plain-key-1234567890';
  assert.ok(legacy.value.includes('•') && legacy.value !== 'legacy-plain-key-1234567890');
  assert.equal(legacy.serializeValue(), 'legacy-plain-key-1234567890');

  // Vue 画布点击打开同一弹窗；手动键入完整密钥后一次性提交，不能逐字拼进旧遮罩。
  assert.equal(key.options.read_only, true);
  const beforePrompt = prompts.length;
  key.options.onClick({ clientX: 12, clientY: 34 });
  assert.equal(prompts.length, beforePrompt + 1);
  const dialog = prompts.at(-1);
  assert.equal(dialog.title, 'API Key');
  assert.equal(dialog.input.type, 'password');
  assert.equal(dialog.input.autocomplete, 'off');
  dialog.callback('typed-key-1234567890');
  assert.equal(key.value, mask('typed-key-1234567890'));
  assert.equal(key.serializeValue(), 'typed-key-1234567890');
  // 弹窗直接粘贴完整密钥：paste 监听全选旧遮罩，再提交完整值。
  key.options.onClick({ clientX: 12, clientY: 34 });
  const pastedDialog = prompts.at(-1);
  pastedDialog.input.value = pastedDialog.value;
  pastedDialog.input.listeners.paste();
  assert.equal(pastedDialog.input.start, 0);
  assert.equal(pastedDialog.input.end, pastedDialog.value.length);
  pastedDialog.input.value = 'pasted-key-0987654321';
  pastedDialog.callback(pastedDialog.input.value);
  assert.equal(key.serializeValue(), 'pasted-key-0987654321');
  assert.equal(key.value, mask('pasted-key-0987654321'));

  // 不再限制 318 字节，也不调用网络或公钥接口。
  key.value = 'x'.repeat(400);
  assert.equal(key.serializeValue(), 'x'.repeat(400));

  process.stdout.write(JSON.stringify({
    maskedWorkflow, secret: longKey, mask: mask('test-secret'),
    pastedCount: pasted.length, pastedMasks: pasted.map(mask),
  }));
}
verify();
