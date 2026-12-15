// IMG-08 前端联动：用最小 LiteGraph stub 加载 web/api_linkage.js，验证比例子集、无效旧值重置、字段显隐与实例隔离。
const assert = require('node:assert/strict');
const fs = require('node:fs');
const linkage = JSON.parse(fs.readFileSync(0, 'utf8'));
const source = fs.readFileSync('web/api_linkage.js', 'utf8').replace(/^import .*;$/gm, '').replace(/^export /gm, '');
let extension;
let services = 0;
globalThis.fetch = () => { services++; throw new Error('联动不得发请求'); };
new Function('app', 'fetch', source)({ registerExtension: (ext) => { extension = ext; } }, globalThis.fetch);

function makeNode(comfyClass = 'MediaToolkit_GenerateImageByAPI') {
  const widget = (name, value, options) => ({
    name, value, options: options ? [...options] : undefined, type: 'combo',
    computeSize() { this.sized = (this.sized ?? 0) + 1; },
  });
  const node = {
    comfyClass,
    widgets: [
      widget('api_format', 'v1beta/models'),
      widget('aspect_ratio', '4:5', linkage.allRatios),
      widget('resolution', '2K', ['1K', '2K', '4K']),
      widget('google_search', false),
      widget('api_format.response_modalities', 'IMAGE'),
      widget('api_format.thinking_level', 'medium'),
      widget('api_format.request_format', '通用'),
      widget('api_format.request_format.quality', 'high'),
      widget('api_format.request_format.moderation', 'low'),
      widget('api_key', ''),
      widget('prompt', ''),
    ],
  };
  node.constructor = { nodeData: { input: { api_format: { mediatoolkit: linkage.meta } } } };
  extension.nodeCreated(node);
  return node;
}
const w = (node, name) => node.widgets.find((x) => x.name === name);
const hidden = (node, name) => w(node, name).type === 'hidden';

const a = makeNode();
const b = makeNode();
// Gemini：比例子集为 Gemini 比例，搜索可见，Images 子控件隐藏。
assert.deepEqual(w(a, 'aspect_ratio').options, linkage.gemini);
assert.equal(hidden(a, 'google_search'), false);
assert.equal(hidden(a, 'api_format.request_format'), true);
assert.equal(hidden(a, 'resolution'), false);
// 实例互不影响。
w(b, 'api_format').value = 'v1/chat/completions';
w(b, 'api_format').callback();
assert.equal(hidden(b, 'google_search'), true);
assert.equal(hidden(b, 'resolution'), true);
assert.equal(hidden(a, 'google_search'), false);
assert.deepEqual(w(a, 'aspect_ratio').options, linkage.gemini);
// Images 通用 → GPT Image 2：比例含 1:3，质量字段显隐随请求格式切换。
w(a, 'api_format').value = 'v1/images';
w(a, 'api_format').callback();
assert.equal(hidden(a, 'api_format.request_format'), false);
assert.equal(hidden(a, 'api_format.request_format.quality'), true);
assert.ok(!w(a, 'aspect_ratio').options.includes('1:3'));
w(a, 'api_format.request_format').value = 'GPT Image 2';
w(a, 'api_format.request_format').callback();
assert.ok(w(a, 'aspect_ratio').options.includes('1:3'));
assert.equal(hidden(a, 'api_format.request_format.quality'), false);
assert.equal(hidden(a, 'api_format.request_format.moderation'), false);
// 旧工作流残留的无效比例（GPT 1:3 带回 Gemini）被重置为分支首个比例。
w(a, 'aspect_ratio').value = '1:3';
w(a, 'api_format').value = 'v1beta/models';
w(a, 'api_format').callback();
assert.equal(w(a, 'aspect_ratio').value, linkage.gemini[0]);
assert.equal(w(a, 'aspect_ratio').value === '1:3', false);
// 重载：模拟宿主用序列化值重建节点（4:5 在 Gemini 内合法，保持）。
const reloaded = makeNode();
w(reloaded, 'aspect_ratio').value = '4:5';
w(reloaded, 'api_format').callback();
assert.equal(w(reloaded, 'aspect_ratio').value, '4:5');
// 其他节点不受影响。
const other = makeNode('OtherNode');
assert.equal(w(other, 'api_format').callback, undefined);
assert.equal(services, 0);
process.stdout.write('ok');
