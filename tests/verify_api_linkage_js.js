// IMG-08 前端联动（第二轮修订）：用固定 SDK 的真实节点定义结构加载 web/api_linkage.js。
// 验证：元数据路径 nodeData.input.required.api_format[1].mediatoolkit、官方 ComboWidget options.values、
// 无效比例保留原值并标记待重选、协议子控件延迟创建、工作流重载重新应用、多实例隔离、零服务调用。
const assert = require('node:assert/strict');
const fs = require('node:fs');
const nodeData = JSON.parse(fs.readFileSync(0, 'utf8'));
const inputs = nodeData.input.required;
const linkage = {
  allRatios: inputs.aspect_ratio[1].options,
  gemini: inputs.api_format[1].mediatoolkit.branches['v1beta/models'][''].ratios,
};
assert.equal(inputs.api_format[0], 'COMFY_DYNAMICCOMBO_V3');
const source = fs.readFileSync('web/api_linkage.js', 'utf8').replace(/^import .*;$/gm, '');
let extension;
let services = 0;
globalThis.fetch = () => { services++; throw new Error('联动不得发请求'); };
new Function('app', 'fetch', source)({ registerExtension: (ext) => { extension = ext; } }, globalThis.fetch);

function widget(name, value, values) {
  return {
    name, value, label: name, type: 'combo',
    options: values === undefined ? undefined : { values: [...values] },
    serializeValue() { return this.value; },
  };
}

function makeNode(comfyClass = 'MediaToolkit_GenerateImageByAPI', widgets) {
  const node = {
    comfyClass,
    widgets: widgets ?? [
      widget('api_format', 'v1beta/models'),
      widget('aspect_ratio', '4:5', linkage.allRatios),
      widget('resolution', '2K', inputs.resolution[1].options),
      widget('model', inputs.model[1].default),
      widget('google_search', false),
      widget('api_key', ''),
      widget('prompt', ''),
    ],
  };
  node.constructor = { nodeData };
  extension.nodeCreated(node);
  return node;
}
const w = (node, name) => node.widgets.find((x) => x.name === name);
const ratioValues = (node) => w(node, 'aspect_ratio').options.values;
const hidden = (node, name) => Boolean(w(node, name).hidden);
const addWidget = (node, ...args) => { const created = widget(...args); node.widgets.push(created); return created; };

const a = makeNode();
const b = makeNode();
// 真实 ComboWidget 结构：绑定回调生效，比例子集写入 options.values，4:5 在 Gemini 内合法保持。
assert.equal(typeof w(a, 'api_format').callback, 'function');
assert.deepEqual(ratioValues(a), linkage.gemini);
assert.equal(w(a, 'aspect_ratio').value, '4:5');
assert.equal(hidden(a, 'google_search'), false);
assert.equal(hidden(a, 'resolution'), false);
// 实例互不影响。
w(b, 'api_format').value = 'v1/chat/completions';
w(b, 'api_format').callback();
assert.equal(hidden(b, 'google_search'), true);
assert.equal(hidden(b, 'resolution'), true);
assert.deepEqual(ratioValues(a), linkage.gemini);
// Images 通用 → GPT Image 2：比例含 1:3；GPT 字段按分支显隐。
w(a, 'api_format').value = 'v1/images';
w(a, 'api_format').callback();
const requestFormat = addWidget(a, 'api_format.request_format', '通用', ['通用', 'GPT Image 2']);
w(a, 'api_format').callback();
assert.ok(!ratioValues(a).includes('1:3'));
requestFormat.value = 'GPT Image 2';
requestFormat.callback?.();
addWidget(a, 'api_format.request_format.quality', 'high', ['low', 'medium', 'high']);
assert.ok(ratioValues(a).includes('1:3'));
assert.equal(hidden(a, 'api_format.request_format.quality'), false);
// 延迟创建的协议子控件：在节点变更事件后重新应用显隐（GPT 分支不显示 thinking_level）。
addWidget(a, 'api_format.thinking_level', 'medium', ['minimal', 'medium', 'high']);
a.onWidgetChanged?.(requestFormat.name, requestFormat.value);
assert.equal(hidden(a, 'api_format.thinking_level'), true);
// 旧工作流残留的无效比例（GPT 1:3 带回 Gemini）：保留原值并标记待重选，禁止静默改为 auto 或其他比例。
const ratio = w(a, 'aspect_ratio');
const originalLabel = ratio.label;
const serialize = ratio.serializeValue;
ratio.value = '1:3';
w(a, 'api_format').value = 'v1beta/models';
w(a, 'api_format').callback();
assert.equal(ratio.value, '1:3');
assert.match(ratio.label, /重新选择/);
assert.equal(ratio.serializeValue, serialize);
assert.equal(ratio.serializeValue(), '1:3');
// 切回 Gemini 后：延迟创建的 thinking_level 按分支显示，GPT 专有 quality 隐藏。
assert.equal(hidden(a, 'api_format.thinking_level'), false);
assert.equal(hidden(a, 'api_format.request_format.quality'), true);
// 工作流重载：onConfigure 恢复序列化值后重新应用；1:3 在 Gemini 下保留并标记待重选，4:5 无标记。
const reloaded = makeNode();
w(reloaded, 'aspect_ratio').value = '1:3';
w(reloaded, 'api_format').value = 'v1beta/models';
reloaded.onConfigure();
assert.match(w(reloaded, 'aspect_ratio').label, /重新选择/);
w(reloaded, 'aspect_ratio').value = '4:5';
reloaded.onConfigure();
assert.equal(w(reloaded, 'aspect_ratio').label, 'aspect_ratio');
assert.deepEqual(ratioValues(reloaded), linkage.gemini);
// 其他节点不受影响。
const other = makeNode('OtherNode');
assert.equal(w(other, 'api_format').callback, undefined);
assert.equal(services, 0);
ratio.value = '1:1';
ratio.callback?.();
assert.equal(ratio.label, originalLabel);

// V3 更新父选项时替换全部子控件，子控件不会沿用之前的回调。
a.widgets = a.widgets.filter(x => !x.name.startsWith('api_format.'));
const nextFormat = addWidget(a, 'api_format.request_format', '通用', ['通用', 'GPT Image 2']);
w(a, 'api_format').value = 'v1/images';
a.onConfigure();
nextFormat.value = 'GPT Image 2';
nextFormat.callback?.();
assert.ok(ratioValues(a).includes('1:3'));
assert.equal(nextFormat.type, 'combo');
assert.equal(services, 0);
ratio.value = 'auto';
a.onConfigure();
assert.match(ratio.label, /size=auto.*不生效/);
assert.equal(w(a, 'resolution').value, '2K');
nextFormat.value = '通用';
nextFormat.callback();
assert.match(ratio.label, /不发送比例/);
for (const [id, formats] of Object.entries(inputs.api_format[1].mediatoolkit.branches)) {
  if (!formats['']) continue;
  w(a, 'api_format').value = id;
  a.onConfigure();
  assert.ok(ratio.label.includes(formats[''].auto_hint));
  assert.equal(ratio.serializeValue(), 'auto');
  if (!formats[''].active_fields.includes('resolution')) assert.equal(hidden(a, 'resolution'), true);
}
assert.match(inputs.aspect_ratio[1].tooltip, /RunningHub.*省略比例/);
assert.match(inputs.timeout_seconds[1].tooltip, /上传 60 秒.*600 秒.*30 秒.*120 秒/);
// 模型 ID、协议和模型连线共同决定可选项。无效值保留，切回时标签恢复。
const c = makeNode();
const model = w(c, 'model');
const size = w(c, 'resolution');
const shape = w(c, 'aspect_ratio');
const standard = ['1K', '2K', '4K'];
assert.deepEqual(size.options.values, standard);
model.value = ' gemini-nano-banana-3 ';
model.callback();
assert.deepEqual(size.options.values, [...standard, '8K']);
size.value = '8K';
shape.value = '1:8';
model.value = 'gemini_3_pro';
c.onWidgetChanged('model');
assert.deepEqual(ratioValues(c), linkage.gemini.slice(0, 11));
assert.deepEqual(size.options.values, standard);
assert.match(size.label, /重新选择/);
assert.match(shape.label, /重新选择/);
assert.equal(size.serializeValue(), '8K');
assert.equal(shape.serializeValue(), '1:8');
c.inputs = [{ name: 'model', link: 0 }];
c.onConnectionsChange();
assert.deepEqual(size.options.values, inputs.resolution[1].options);
assert.deepEqual(ratioValues(c), linkage.gemini);
assert.equal(size.label, 'resolution');
assert.equal(shape.label, 'aspect_ratio');
c.inputs[0].link = null;
c.onConnectionsChange();
assert.match(shape.label, /重新选择/);
model.value = 'gemini-3.1-flash-image-preview';
c.onConfigure();
assert.deepEqual(size.options.values, ['512', ...standard]);
assert.deepEqual(ratioValues(c), linkage.gemini);
assert.match(size.label, /重新选择/);
size.value = '512';
size.callback();
assert.equal(size.label, 'resolution');
w(c, 'api_format').value = 'v1/images';
c.onConfigure();
assert.deepEqual(size.options.values, standard);
assert.match(size.label, /重新选择/);
assert.equal(size.serializeValue(), '512');
assert.equal(services, 0);
process.stdout.write('ok');
