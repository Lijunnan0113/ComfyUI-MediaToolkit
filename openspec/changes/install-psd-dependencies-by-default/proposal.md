## Why

按 README 安装默认依赖后，保存 PSD 仍可能在导入 pytoshop 时失败。现有两份默认清单均缺少 PSD 组的三项依赖，CI 额外安装该组，无法发现遗漏。

## What Changes

- 源码和包安装默认包含 psd-tools、pytoshop、six，沿用已有版本范围，移除单独的 psd 组。
- 同步 CI、安装说明和缺库提示。维持惰性导入，不在节点运行时安装软件。

## Impact

影响 node-package 的安装契约。旧环境需重新安装依赖并重启。PSD 文件内容、节点端口和 Photoshop 专机部署不变。
