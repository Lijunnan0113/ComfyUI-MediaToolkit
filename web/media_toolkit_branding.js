// MediaToolkit 画布品牌化（E-08）。
// 仅在 beforeRegisterNodeDef 设置节点类默认 color/bgcolor；不写实例颜色，
// 不修改工作流 JSON，不新增控件。配色按 category 分组，与
// resources/schema_manifest.json 的 category 一一对应（tests/unit/test_web_branding.py 锁定）。
(function () {
  'use strict';

  // category -> { color: 标题描边色, bgcolor: 标题背景色 }
  // 色值取自各功能分组的主题色，深浅对比满足可读性；统一 6 位十六进制便于校验。
  const CATEGORY_COLORS = {
    'MediaToolkit/色彩': { color: '#FFFFFF', bgcolor: '#7A3F9D' },
    'MediaToolkit/图像': { color: '#FFFFFF', bgcolor: '#2A6F97' },
    'MediaToolkit/掩码': { color: '#FFFFFF', bgcolor: '#5F7A3F' },
    'MediaToolkit/流程': { color: '#FFFFFF', bgcolor: '#9D6B3F' },
    'MediaToolkit/输入输出': { color: '#FFFFFF', bgcolor: '#436B72' },
    'MediaToolkit/分割': { color: '#FFFFFF', bgcolor: '#8A4F5E' },
    'MediaToolkit/视频': { color: '#FFFFFF', bgcolor: '#34554D' },
    'MediaToolkit/PSD': { color: '#FFFFFF', bgcolor: '#6B4F8A' },
  };
  const extension = {
    name: 'MediaToolkit.Branding',
    beforeRegisterNodeDef(nodeType, nodeData) {
      // 审查 M19：作用域收窄——仅本包分类着色；宿主核心节点与第三方包不写任何颜色
      // （原实现对所有非配色表分类无条件写默认灰，染色范围超出本包）。
      const category = nodeData && typeof nodeData.category === 'string' ? nodeData.category : '';
      if (!category.startsWith('MediaToolkit/')) return;
      const palette = CATEGORY_COLORS[category];
      if (!palette) return;
      nodeType.color = palette.color;
      nodeType.bgcolor = palette.bgcolor;
    },
  };

  const app = (typeof window !== 'undefined' && window.app) || globalThis.app;
  if (!app || typeof app.registerExtension !== 'function') {
    throw new Error('MediaToolkit branding: ComfyUI app.registerExtension unavailable');
  }
  app.registerExtension(extension);
})();
