# photoshop-object-selection Specification

## Purpose

定义「Photoshop 对象选择」原生 V3 节点（`MediaToolkit_PhotoshopObjectSelection`）的单图单框接口、原图像素坐标转换、临时 PNG 交接、全尺寸软掩码回读、失败清理以及默认缓存与中断语义（PS-01 至 PS-05）。节点仅负责接收单张原图与单个原图像素坐标框、检查宿主列表包装、完成坐标转换与临时 PNG 交接、在每次合法实际执行中调用已安装 `ps-select` 公开 API 一次、返回完整 `MASK`、保持宿主中断语义并处理本次工作区与原库诊断；任务排队、工作流依赖求值与默认缓存调度由 ComfyUI 宿主管理，Photoshop 桌面操作、Worker、操作锁、COM/JSX、画布坐标映射、鼠标操作、选区检测、选区导出与文档关闭留在原库。真实 Windows 专机 Photoshop 往返与上游 BOX 接口由用户手动验收。

## Requirements

### Requirement: PS-01 单图单框接口

系统 SHALL 注册原生 V3 节点 `MediaToolkit_PhotoshopObjectSelection`，显示名「Photoshop 对象选择」，分类 `MediaToolkit/分割`。按序仅接收必填 `image: IMAGE` 和 `crop_box: BOX`，槽 0 仅返回 `mask: MASK`。设置 `is_input_list=True`，输出为非列表，无隐藏值、输出根和额外控件。中文说明须提示实际占用 Windows 前台鼠标、原图坐标和单图单框限制。

#### Scenario: 宿主传入单个盒值

- **WHEN** 宿主传入一项图像列表和一项 BOX 列表，BOX 的值为四元素 list 或 tuple
- **THEN** 解开各自一层宿主列表，将四个坐标作为同一个框传入服务，返回一个掩码

#### Scenario: 拒绝隐式重复调用

- **WHEN** 图像或框的宿主列表为空或有多项，或图像张量批次大于 1，或单值内有多个框
- **THEN** 报中文 ValueError，零次写图、零次调用，不取首项、不广播、不循环

### Requirement: PS-02 原图像素与坐标转换

系统 SHALL 接受有限、值域 [0,1] 的单张 RGB 浮点 IMAGE `[1,H,W,3]`。以原图左上为原点，BOX 为 `[x1,y1,x2,y2]`，仅接受 Python 或 NumPy 整数，排除布尔值。各项先转 Python int，要求 `0 ≤ x1 < x2 ≤ W` 且 `0 ≤ y1 < y2 ≤ H`，传递 `BBox(x1,y1,x2-x1,y2-y1)`。无缩放、补边、截断、交换或屏幕换算。

#### Scenario: 专机样例

- **GIVEN** 原图宽 6570、高 4380 和四个 np.int64 值 1406、935、5166、3351
- **WHEN** 转换到原库
- **THEN** 四个内置 int 字段依次为 1406、935、3760、2416，输入 PNG 宽高仍为 6570 × 4380

#### Scenario: 右下边界与最小框

- **WHEN** 在 8 × 5 图像上传入 [0,0,8,5] 或 [7,4,8,5]
- **THEN** 分别得到 (0,0,8,5) 与 (7,4,1,1)，原库仍可对映射后过小的框报告 BBOX_TOO_SMALL_ON_SCREEN

#### Scenario: 非法载荷在副作用前失败

- **WHEN** 框长度错误、字符串、浮点、布尔、负数、逆序、零面积、越界，或图像空、通道错误、非有限、越界
- **THEN** 在写入或调用前抛中文 ValueError，指出出错输入和预期格式

### Requirement: PS-03 原库调用与工作区

系统 SHALL 仅在执行路径惰性使用专机安装的 ps-select 0.1.3 公开 API。每次有效执行在宿主 temp 新建独立目录，完整 RGB 按 float32 乘 255 后截断为 uint8，写单帧 PNG。调用 `select_by_bbox` 一次，`export_mask=True`、`close_document=True`，每次实际执行检查节点包根目录的 `tool-mode.json`，文件存在时将绝对路径作为 `tool_mode_profile` 交给原库读取和校验，缺失时省略此参数。其余可选参数沿用 API 默认。桌面操作、重入保护和选区识别全部留在原库。

#### Scenario: 单次交接

- **WHEN** 两次实际执行分别传入不同像素的有效图像
- **THEN** 两次各写一张原尺寸输入、各调用一次，目录不同，传入各自的临时 PNG 和目录，不传用户原始路径，不共用文件或另起 Worker

#### Scenario: 缺少执行条件

- **WHEN** 平台不支持、缺少原包或原库返回工具模式未确认
- **THEN** 说明缺失条件或原错误，禁止自动安装、改动桌面设置、重新调用或改用 SAM 掩码

#### Scenario: 本机校准与重新执行

- **WHEN** 上一次未配置校准而失败，用户放入本机校准文件后再次实际执行
- **THEN** 本次只调用一次，传递当前文件路径，不写入或清理该文件，不改变默认缓存策略

#### Scenario: 工具模式未确认或配置无效

- **WHEN** 原库报告工具模式未确认或校准文件无效
- **THEN** 保留原始错误和诊断，中文提示校准文件路径和处理方法，不猜测模式值、不移除参数重试

### Requirement: PS-04 掩码与失败语义

系统 SHALL 只在 `result.ok` 为真且本次 `mask_path` 可解码为原尺寸 PNG 时接受产物。以灰度强度除以 255 返回连续值 CPU float32 MASK `[1,H,W]`，白为选中。禁止取反、二值化、按框裁切、重采样或生成占位结果。

#### Scenario: 灰阶与全图范围

- **WHEN** 原尺寸 RGB 掩码包含等通道灰度 0、128、255，包括框外非零像素
- **THEN** 对应值为 0、128/255、1，绝对误差不超过 1e-7，框外值保留；样例输出形状为 [1,4380,6570]
- **AND** 独立张量在文件关闭且正常工作区清理后仍可读，清理失败只告警并记录目录

#### Scenario: 失败无输出

- **WHEN** 原库失败（含已生成临时文件后关闭失败）、抛异常、未返回路径、返回损坏文件或尺寸错误
- **THEN** 传播失败，保留原库提供的 stage、error_code、error、pending_cleanup 和诊断目录信息，禁止扫描旧文件或重试
- **AND** 调用前的失败清理自己新建的工作区；调用开始后的异常、失败、取消或仍有待清理状态保留本次目录，不删除原库锁、其他任务或诊断文件

### Requirement: PS-05 默认缓存、单次执行与中断

系统 SHALL 沿用 ComfyUI 默认缓存与调度语义，不覆写 `fingerprint_inputs`，保持 `not_idempotent=False`，不实现节点级队列、缓存、自动重试或强制失效机制，不承诺每次点击运行都必然触发一次 Photoshop 调用。系统 SHALL 在每次通过输入校验、具备执行条件且未在调用前中断的实际执行中，完成准备后调用 `ps_select.select_by_bbox` 一次。原库返回失败时不得自动重试。系统 SHALL 检查宿主中断并保持原中断语义，不强制终止原库进程。

#### Scenario: 默认缓存声明

- **WHEN** 检查 `MediaToolkit_PhotoshopObjectSelection` 的 Schema 与类声明
- **THEN** 节点未自行覆写 `fingerprint_inputs`，保持 `not_idempotent=False` 与 `is_output_node=False`，不引入节点级队列、缓存、自动重试或强制失效逻辑，沿用 ComfyUI 默认缓存与调度语义

#### Scenario: 单次合法执行

- **WHEN** 通过固定 SDK 的真实列表映射与结果合并路径向节点传入单张合法 RGB 原图和单个合法 BOX
- **THEN** 本次实际执行仅写入一次原尺寸 `input.png`，完成准备后调用 `ps_select.select_by_bbox` 一次，返回一个原图尺寸 CPU float32 `MASK`，普通非列表下游收到完整掩码

#### Scenario: 非法输入与调用前中断

- **WHEN** 传入空列表、多项列表、多帧张量、嵌套多框或非法载荷，或在调用原库前宿主请求中断
- **THEN** 原库调用次数为零，保持原有清理与异常传播语义：非法输入抛出中文 `ValueError` 且零写入、无工作区遗留；调用前中断清理本次已创建工作区并原样传播宿主中断，不包装为普通运行错误

#### Scenario: 同步调用期间取消

- **WHEN** 同步调用 `ps_select.select_by_bbox` 期间宿主请求中断，且原库已返回结果
- **THEN** 在读取掩码和处理业务结果之前检查宿主中断，原样传播中断异常，不读取或交付 `MASK`，不自动重试，不强制终止原库进程，保留本次工作目录
- **AND** 在警告日志中记录本次工作目录及原库实际提供的 `stage`、`error_code`、`run_directory` 和 `pending_cleanup` 信息
- **AND** 仅当 `pending_cleanup` 为真时，额外提示后台 Worker 可能仍在运行，避免在确认前次任务结束前重复提交

#### Scenario: 原库失败与待清理

- **WHEN** 原库返回 `result.ok=False`，且未发生优先传播的宿主中断
- **THEN** 不读取或交付 `MASK`，传播原库实际提供的失败阶段、错误码、原因和可用诊断位置，保留本次工作目录，不自动重试
- **AND** 当错误码为 `TIMEOUT` 时保留实际超时信息；当 `pending_cleanup` 为真时，额外提示后台 Worker 可能仍在运行，不强行解锁、不等待后自动重试、不宣称操作已撤销

#### Scenario: 有效掩码与清理异常

- **WHEN** 原库返回 `result.ok=True`，未发生宿主中断，且本次返回的掩码可正常解码并符合原图尺寸，同时 `pending_cleanup` 为真或 `cleanup_errors` 非空
- **THEN** 保留本次工作目录，记录原库提供的待清理状态或清理诊断及工作目录位置，仍返回有效的全尺寸 `MASK`
- **AND** 不因清理诊断重新调用原库，不将清理异常直接判定为执行超时
