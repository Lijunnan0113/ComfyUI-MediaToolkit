# 01 · 只做坐标转换

在 ComfyUI-MediaToolkit 仓库执行 `openspec/changes/add-photoshop-object-selection/tasks.md` 的共同规则，只做 01。

**读** [设计 §2](../design.md#2-从样例确定坐标契约)、[PS-02](../specs/photoshop-object-selection/spec.md) 和相邻只读目录 `../ps-select-0.1.3/ps_select-0.1.3-py3-none-any/ps_select/models.py` 的数值判断。

**只改** `core/photoshop_selection.py` 和 `tests/unit/test_photoshop_selection.py`。不读写图片，不导入 ps_select，不写节点。

1. 先写测试，再实现纯函数 `crop_box_to_bbox(crop_box, width, height)`。返回原生 int 四元组 `(left, top, width, height)`，由 02 在调用点构造原库 BBox。
2. 框是一个有四项的 list 或 tuple。拒绝布尔、浮点、字符串、错误长度和嵌套。检查整数类型后逐项转 Python int，再检查原图范围和计算差值。逆序的 NumPy 无符号整数也应报中文 ValueError。
3. 逐项断言 `type(v) is int`。大小为 6570 × 4380 的原图只传宽高，四个 np.int64 值 [1406,935,5166,3351] 必须得到 (1406,935,3760,2416)。另测 8 × 5 的整图、右下 1 px、负数、越界、零面积和逆序。

**跑** `.venv/bin/python -m pytest tests/unit/test_photoshop_selection.py -q`。

交接写函数签名、样例实测值和结果，停在 01。
