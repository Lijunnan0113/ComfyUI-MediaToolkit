# 03 · 逐条验证失败和中断

在 ComfyUI-MediaToolkit 仓库执行 `openspec/changes/add-photoshop-object-selection/tasks.md` 的共同规则，只做 03。复用 02 的服务与替身。

**读** [PS-03～05](../specs/photoshop-object-selection/spec.md)、[设计 §3～4](../design.md#3-调用和文件生命周期)，原库 `api.py` 的超时与结果发布分支。

**只改** `core/photoshop_selection.py`、`tests/unit/test_photoshop_selection.py`。按表逐项先测再修。使用传入的 check_interrupt，不导入宿主。

| 输入或事件 | 原库调用次数 | 必须观察到 |
|---|---:|---|
| 不支持的平台、缺少原包 | 0 | 中文提示运行条件，不安装、不降级 |
| 写入失败、调用前中断 | 0 | 只清理本次已创建的目录，中断原样抛出 |
| 关闭失败且存在有效旧 PNG、原库直接抛错 | 1 | 无输出，保留诊断，不能读取旧图 |
| 缺路径、文件损坏、伪装为 PNG 的其他格式或尺寸错误 | 1 | 无输出，不重采样 |
| TIMEOUT 且 pending_cleanup=True | 1 | 保留目录和锁，提示 Worker 可能仍在执行 |
| 同步调用中请求取消 | 1 | 返回后检查中断，原异常传出，不交付结果 |
| 正常成功后删除失败 | 1 | 警告含目录，张量有效，不重复调用 |

原库返回失败时保留实际提供的 stage、error_code、error、pending_cleanup 和诊断位置。调用开始后失败、取消或清理状态不确定时保留工作区。用邻居文件验证不会误删。不添加监控线程或重试。

**跑** `.venv/bin/python -m pytest tests/unit/test_photoshop_selection.py -q`。

交接写中断检查位置、失败调用计数和目录断言，停在 03。
