// E-08 离线验证脚本：pytest(tests/unit/test_web_branding.py) 经 node 调用。
// 断言 web/media_toolkit_branding.js 只注册一个扩展，
// 颜色按 category 落到节点类，未知 category 走默认色，且不改实例颜色。
const assert = require('assert');
const fs = require('fs');
const path = require('path');

const ROOT = path.resolve(__dirname, '..');
const source = fs.readFileSync(path.join(ROOT, 'web', 'media_toolkit_branding.js'), 'utf8');

const registered = [];
const app = {
  registerExtension(extension) {
    assert(extension && typeof extension.name === 'string' && extension.name.length > 0, 'extension must have a name');
    registered.push(extension);
  },
};
globalThis.window = { app };
globalThis.app = app;

new Function(source)();

assert.strictEqual(registered.length, 1, 'exactly one extension must be registered');
const extension = registered[0];
assert.strictEqual(extension.name, 'MediaToolkit.Branding');
assert.ok(typeof extension.beforeRegisterNodeDef === 'function');

function fakeNodeType() {
  return {};
}

// 每个分类得到配色；同一分类得到一致配色
const seen = new Map();
for (const category of [
  'MediaToolkit/色彩', 'MediaToolkit/图像', 'MediaToolkit/掩码',
  'MediaToolkit/流程', 'MediaToolkit/输入输出', 'MediaToolkit/分割', 'MediaToolkit/视频',
  'MediaToolkit/PSD',
]) {
  const nodeType = fakeNodeType();
  extension.beforeRegisterNodeDef(nodeType, { category });
  assert.match(nodeType.bgcolor, /^#[0-9a-f]{6}$/i, `bgcolor for ${category}`);
  assert.match(nodeType.color, /^#[0-9a-f]{6}$/i, `color for ${category}`);
  const key = nodeType.color + nodeType.bgcolor;
  assert.ok(!seen.has(key) || seen.get(key) === category, `palette collision between ${seen.get(key)} and ${category}`);
  seen.set(key, category);
}

// 七个分类配色互不相同
assert.strictEqual(seen.size, 8, 'each MediaToolkit category has a distinct palette');

// M19（2026-12-11）：作用域收窄——非本包分类/缺失 category 不写任何颜色（保持宿主原值）
const foreignA = fakeNodeType();
extension.beforeRegisterNodeDef(foreignA, { category: 'Other/Vendor' });
const foreignB = fakeNodeType();
extension.beforeRegisterNodeDef(foreignB, {});
assert.strictEqual(foreignA.color, undefined, 'foreign category must not receive color');
assert.strictEqual(foreignA.bgcolor, undefined, 'foreign category must not receive bgcolor');
assert.strictEqual(foreignB.color, undefined, 'missing category must not receive color');
assert.strictEqual(foreignB.bgcolor, undefined, 'missing category must not receive bgcolor');

// 不触碰实例：nodeCreated 等其他钩子不得存在
assert.ok(!('nodeCreated' in extension), 'must not define nodeCreated (instance colors pollute workflow JSON)');
assert.ok(!('loadedGraphNode' in extension), 'must not define loadedGraphNode');

console.log('branding JS verification passed');
