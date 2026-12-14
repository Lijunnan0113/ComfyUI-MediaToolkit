# Change: 修复 is_input_list 节点 widget 先校验后解包的顺序缺陷

## Why

用户宿主（Windows，ComfyUI 0.48.2）实测 `MediaToolkit_SavePSD` 任何文件名前缀填写都报
「文件名前缀必须是文本」。根因：节点声明 `is_input_list=True` 时，宿主
`get_input_data`（execution.py:194-195）把 widget 标量统一包装为 `[值]` 传入
execute；`save_psd.py` 在 `unwrap_link_input` 解包**之前**调用
`validate_parameters`，STRING/COMBO/INT/FLOAT/BOOLEAN 标量校验撞上 `[值]`
包装形态，恒误报。同包对照：`iterate_psd_layers`/`filter_psd_layers`/
`psd_image_sequence` 均先解包再校验（注释明示该顺序原因），`save_psd.py` 与
`combine_psd_units.py` 违反了该既有模式——后者宿主形态下同样会误报
「排版方式必须从已声明选项中选择」。离线测试此前全部用解包后标量调用
execute，未模拟宿主包装形态，故未拦截。

## What Changes

- `nodes/psd/save_psd.py`：`execute` 先解包 widget 标量（`filename_prefix`、
  `output_path`）再调用 `validate_parameters`；解包规则沿用既有
  `unwrap_link_input`（空列表回退默认值，多来源取首项的已登记冻结缺陷不变）。
- `nodes/psd/combine_psd_units.py`：同序修复——`layout_mode`/`spacing`/
  `spacing_color` 解包提前到校验之前。
- `core/validation.py` 不改：校验器语义（收到已解包标量）不变，修复点在
  调用方传入形态。
- 回归测试：`tests/unit/test_psd_nodes.py` 新增两个宿主形态用例
  （widget 以 `[值]` 包装调用 execute），锁定修复并防止回归。
- 行为需求变化：`openspec/specs/node-package/spec.md` 的 Runtime input
  validation 场景补充「widget 标量以宿主包装形态（`[值]`）到达时须先解包再
  校验」。

## Impact

- 修改：`nodes/psd/save_psd.py`、`nodes/psd/combine_psd_units.py`、
  `tests/unit/test_psd_nodes.py`、`openspec/specs/node-package/spec.md`。
- 行为变化仅限错误路径：合法输入的保存/合并结果与既有契约一致（解包后
  值相同）；此前恒崩溃的宿主形态（任何 widget 填写）恢复可用。
- 已登记冻结缺陷不受影响：`unwrap_link_input` 多来源静默取首项、空列表
  回退默认值的语义保持。
- 待用户宿主验证：真实工作流中保存PSD/合并PSD单元节点恢复正常执行。
