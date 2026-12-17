# 单图单框调用设计

## 1. 工作流和数据归属

```mermaid
flowchart LR
    I["原始 IMAGE"] -->|image| P["Photoshop 对象选择"]
    I --> S["SAM 3.1 选区"] --> B["上游取框"]
    B -->|crop_box| P
    P -->|MASK| D["下游预览、合成或保存"]
```

两路共享同一张图的像素坐标系。SAM 3.1 链路负责选哪个对象、是否留边以及把模型坐标还原到原图。若上游同时输出裁图和框，接入本节点的是框和分支前的完整原图。只有四个数时，节点无法识别另一个分辨率、旋转或裁剪产生的合法范围内错框。

| 位置 | 做到哪里为止 |
|---|---|
| `nodes/segmentation/photoshop_object_selection.py` | 声明 V3 Schema，检查宿主外层列表与单帧约束，传入宿主 temp 根目录和中断检查，封装一个 `io.NodeOutput(mask)` |
| `core/photoshop_selection.py` | 同文件内一个纯函数处理坐标，一个同步函数负责图像校验、PNG 交接、调用公开 API、读取掩码与本次临时目录。复用 `core/tensors.py`，不引入节点间调用 |
| 已安装的 `ps_select` | 独占其 Worker、操作锁、COM、JSX、DPI、画布映射、鼠标、选区轮询、导出、文档关闭与结果发布 |
| 下游 | 根据需要预览、抠图、叠加、保存或组织 PSD 图层 |

节点没有独立的坐标转换输出。此转换仅为调用适配，用户无需额外连线。工作站维护者负责保持桌面解锁、Photoshop 能接收前台输入、单一可见文档画布和无鼠标争用。

## 2. 从样例确定坐标契约

原图宽 W = 6570，高 H = 4380。给定 `[np.int64(1406), np.int64(935), np.int64(5166), np.int64(3351)]`。

| 解读 | 推导 | 结论 |
|---|---|---|
| 左、上、宽、高 | 右边界 1406 + 5166 = 6572 | 超出 W 两像素，无法通过原库校验 |
| 上、左、下、右 | 下边界 5166 | 超出 H |
| 左、上、右、下 | 0 ≤ 1406 < 5166 ≤ W，0 ≤ 935 < 3351 ≤ H | 与原图相容，采用此顺序 |

按 `[x1, x2) × [y1, y2)` 定义。先检查四项均为 Python 或 NumPy 整数且非布尔，再各自转为 Python `int`，最后做差。原库 `models.is_finite_number` 不接受 `np.int64`，先转换还可避免无符号数组减法回绕。

```text
left = x1 = 1406                    top = y1 = 935
width = x2 - x1 = 5166 - 1406 = 3760
height = y2 - y1 = 3351 - 935 = 2416
→ BBox(left=1406, top=935, width=3760, height=2416)
→ 输入 PNG 宽高 (6570, 4380) → 输出 MASK [1, 4380, 6570]
```

一次转换到此为止。图片不裁切、不缩放。屏幕坐标由原库 `geometry.map_drag` 依据实际画布计算。掩码可能超出提示框，不用框截断。

**尚待验证的上游事实。** 样例能排除越界解释，无法单独证明右下端点开闭或端口类型。参考 [LayerStyle CropByMask V2 源码](https://github.com/chflame163/ComfyUI_LayerStyle/blob/main/py/crop_by_mask_v2.py) 的返回类型、`list(crop_box)` 和裁切方式，选择 `io.Custom("BOX")`。该参考不证明专机使用了这个节点。固定 SDK 的 `BBOX`、`BOUNDING_BOX` 和 `BOX` 是不同的类型名。

最小反证测试，在上游关闭外扩、对齐和缩放，让已知区域覆盖列 10–29、行 20–49（含两端），记录真实输出槽类型、列表标志、四个值及裁图宽高。期望单个 `BOX`、`[10,20,30,50]` 和 20 × 30。也可核对原例裁图是否为 3760 × 2416。若显示 3761 × 2417 或端口不同，先查生产端，再修订这一处契约和用例。不按数值猜模式，不增加通配端口。

## 3. 调用和文件生命周期

1. 固定 SDK `08ff3c11` 的 `execution.py::_async_map_node_over_list` 默认会逐项调用并补齐较短的输入。设置 `is_input_list=True` 一次接收全部，要求 `image=[tensor]`、`crop_box=[[x1,y1,x2,y2]]`。只去掉一层宿主包装。多项或 B > 1 在产生副作用前失败，避免一次队列意外拖拽多次。
2. 验证 RGB 图像和框，在执行时检查平台并惰性导入原包。用 `folder_paths.get_temp_directory()` 下独立新建的目录作为本次工作区。写入 `input.png`，保留 W、H 和方向，执行前检查中断。不要把用户的源文件路径交给会关闭文档的 API。
3. 唯一调用点如下。目录与文件名不跨次复用。

```python
result = ps_select.select_by_bbox(
    image_path=work_dir / "input.png",
    bbox=ps_select.BBox(left=x1, top=y1, width=x2-x1, height=y2-y1),
    output_dir=work_dir,
    export_mask=True,
    close_document=True,
)
```

4. 原库 `api._execute` 启动 `sys.executable -m ps_select.worker`。其 `worker.run_operation` 激活文档、准备桌面、再激活、切矩形对象选择、等待画布、再取画布、映射、验证、拖拽一次。随后约每 500 ms 探测，连续两次合法边界相同才导出。空或忙重置计数。JSX 用临时副本和 Alpha 通道生成黑底白选区。原库验证 PNG 后请求关闭文档，主进程在成功后发布掩码。节点不复刻这些步骤。
5. 同步返回后检查中断及 `result.ok`。仅从本次返回的 `mask_path` 解码 PNG，核对原尺寸，读取灰度强度并复制为独立 CPU 张量。关闭文件句柄后才清理。首次成功的结果可以由宿主普通缓存复用。
6. 正常成功且无待清理状态时只删除本次工作区。调用前失败可清理本次未交给库的文件。进入调用后失败、取消、结果不确定或库报告清理异常，保留工作区与诊断位置，避免影响仍可能工作中的 Worker 或已打开文档。清理异常记录警告，不再次调用。失败目录可能含原图，按专机临时文件策略在确认任务结束后人工处理。

## 4. 依赖和运行约束

- 以交付的 `ps_select-0.1.3-py3-none-any.whl` 为准，SHA256 为 `60213bbcc80e6e70e486129eaa83563fb9ba1323077a1152250a94c7569f933c`。独立安装到运行 ComfyUI 的 64 位 Windows Python ≥ 3.11。Pillow 交集为 ≥ 11 且 < 13，Windows 还需 pywin32 ≥ 308。测试与发布包不依赖相邻源码目录，不复制 wheel、JSX 或改写 sys.path。
- 首版使用直接 Python API 的无 profile 路径。原库允许枚举模式或精确匹配的整数映射（27.0.0，build `27.0 (20251015.r.25 d1c1320)`）。`demo.py` 会寻找同目录 profile，公开 API 不会。专机若只能靠手动 profile 成功，记录为适配差异，不自动猜测或回退。
- 保留默认画布等待 2500 ms、选区等待上限 30000 ms、调用预算 120000 ms。同步调用没有宿主中断参数，运行中取消可能延迟到返回；原库超时可能留有 Worker。无第二套线程、锁、重试、自动点弹窗、强杀或桌面还原。宿主中断通过现有 `core/workflow.py` 检查路径传递，必要时将其现有检查函数公开并同步调用方。
- 普通缓存按宿主签名工作。环境或 Photoshop 设置变化不主动触发重算，需重新取样时由操作者清理相应缓存。下游失败后若已有成功缓存，可复用掩码。失败重排队是一次新的显式执行机会。
