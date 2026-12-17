# 02 · 跑通一次 PNG 往返

在 ComfyUI-MediaToolkit 仓库执行 `openspec/changes/add-photoshop-object-selection/tasks.md` 的共同规则，只做 02。复用 01 的纯函数。

**读** [设计 §3](../design.md#3-调用和文件生命周期)、[PS-02～04](../specs/photoshop-object-selection/spec.md)、`core/tensors.py`。原包只看 `../ps-select-0.1.3/demo.py` 和解包目录内 `ps_select/api.py::select_by_bbox`、`models.py::SelectionResult`。

**只改** `core/photoshop_selection.py` 和 `tests/unit/test_photoshop_selection.py`。暂不接入 ComfyUI。

1. 测试在原库公开 API 处替换调用。用两张不同的小图分两次跑，替身必须打开真实输入 PNG 核对尺寸、方向、RGB 通道和像素。写出带 0、128、255 灰阶和框外非零点的原尺寸 RGB PNG。禁止 mock 自己的编解码。
2. 实现 `select_photoshop_mask(image, crop_box, *, temp_root, check_interrupt)`。在写图前验证浮点 RGB [1,H,W,3]、有限值和范围，调用 01。仅执行时检查平台和导入原库。Linux 测试只替换本模块的外部依赖边界，不全局修改系统平台或依赖相邻源码。
3. 每次在 temp_root 建独立目录。整图按 float32 × 255 截断为 uint8 写 input.png。按设计 §3 调原库一次，传入由 01 结果构造的 BBox。仅接受 ok 且本次 mask_path 是可解码的原尺寸 PNG。失败直接抛错，保留现场；下一轮补齐异常和中断细节。
4. 灰度除以 255，输出 CPU float32 [1,H,W]，误差 ≤ 1e-7。关闭句柄并清理正常成功目录，清理后张量仍可读。测试无效图、非法框均零写图、零调用。

**跑** `.venv/bin/python -m pytest tests/unit/test_photoshop_selection.py -q`。

交接写服务签名、模拟位置、两次调用的文件与像素证据，停在 02。
