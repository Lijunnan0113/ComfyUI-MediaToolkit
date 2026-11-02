# BiRefNet 模型资源与安装

节点使用原实现所需的 RMBG-2.0 BiRefNet 架构、1024×1024 预处理、ImageNet 归一化、CPU float32 / CUDA float16 推理及软掩码输出。不会替换模型框架、调用 `from_pretrained`、下载模型或在导入时安装依赖。

现有 `birefnet.safetensors` 为用户素材，仍保留在原位置。本轮未取得能与它对应、且有 revision 和许可证据的完整架构、配置及辅助模块。因此这里只验证原生 V3 注册、缺资源错误和缓存服务；实际加载、missing/unexpected keys 检查及原模型数值回归的前置条件未满足。

由用户在实际 ComfyUI 模型目录下配置以下资源，路径通过宿主 `folder_paths.models_dir` 获取：

```text
models/MediaToolkit/BiRefNet/
├── birefnet.safetensors
└── architecture/
    ├── BiRefNet_config.py
    ├── birefnet.py
    ├── 完整配套辅助模块.py
    └── manifest.json
```

架构代码须从原部署或有版本证据的配套上游取得。保留其包内相对导入；不向 Python 搜索路径注入目录。所需依赖须依据该固定 revision 的真实声明安装到用户自己的 ComfyUI Python，尤其是配套 `torchvision`、`safetensors` 及架构引用的依赖；本轮未取得架构，不能提供已验证的完整模型依赖组合。

`manifest.json` 记录审核后实际资源的来源、revision、许可与校验值；以下字段结构仅是格式示意，不能当作可用资源清单：

```json
{
  "source": "配套原部署或上游的真实来源",
  "revision": "已核实的固定 revision",
  "license": "已核实的真实许可",
  "files": {
    "BiRefNet_config.py": "该文件的实际 SHA256",
    "birefnet.py": "该文件的实际 SHA256",
    "配套辅助模块.py": "该文件的实际 SHA256"
  },
  "weights_sha256": "配套权重的实际 SHA256"
}
```

`files` 必须覆盖架构目录内每个 Python 文件。路径越界、未记录的代码、校验不一致或来源字段缺失均明确报错。加载保留原 `strict=False` 检查方式，但记录 missing/unexpected keys，并在任何不兼容键出现时停止，不能把部分加载写成兼容成功。

缓存键包含完整代码与权重身份、设备及精度。并发请求只发布完整加载结果，失败可在补齐资源后再次尝试；同路径替换资源并更新经核实的清单会改变缓存身份。文件身份校验具有读盘开销，实际大模型加载与再次 Queue 的耗时待用户手动验证。

手动验收时须在没有旧 HF 缓存的环境下核对以下项目：

- 45 节点列表中可发现本节点，即使资源缺失也不省略注册。
- 缺架构、缺权重、清单错误分别返回准确中文错误；不自动下载。
- 完整配套资源加载日志中的 missing/unexpected keys 为空。
- 与原实现相同素材、预处理及精度下，软掩码和 RGB 输出满足基线。
- CUDA / GPU、首张策略、约束 mask 缩放、依赖修复后重试及替换同路径资源均符合预期。
