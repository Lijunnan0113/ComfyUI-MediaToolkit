import subprocess
import sys
from pathlib import Path


def test_all_nodes_register_without_optional_model_or_color_libraries():
    root = Path(__file__).resolve().parents[2]
    script = """
import importlib.abc
import importlib.util
import sys
import tempfile
import types
from pathlib import Path

# add-photoshop-object-selection：ps-select 0.1.3 与 pywin32 属于专机独立部署依赖，
# 按实际导入点覆盖顶层模块名；BlockOptional 记录每次被屏蔽的导入尝试，
# 以区分「从未导入」（惰性）与「导入失败被吞掉」。
BLOCKED_TOP_LEVELS = {
    'colour', 'safetensors', 'torchvision', 'transformers', 'timm',
    'psd_tools', 'pytoshop',
    'ps_select', 'pythoncom', 'win32com', 'win32api', 'win32con', 'win32gui',
}
blocked_attempts = []

class BlockOptional(importlib.abc.MetaPathFinder):
    def find_spec(self,fullname,path=None,target=None):
        if fullname.split('.')[0] in BLOCKED_TOP_LEVELS:
            blocked_attempts.append(fullname)
            raise ImportError('intentionally unavailable optional library')
sys.meta_path.insert(0,BlockOptional())
root=sys.argv[1]
spec=importlib.util.spec_from_file_location('harness',root+'/tests/sdk_harness.py')
harness=importlib.util.module_from_spec(spec);spec.loader.exec_module(harness);harness.install_sdk()
from mediatoolkit.extension import NODE_CLASSES
assert len(NODE_CLASSES)==62
node_ids={c.define_schema().node_id for c in NODE_CLASSES}
assert len(node_ids)==62
# C. Photoshop 与 Gemini 尺寸适配节点也在注册集合中。
assert 'MediaToolkit_PhotoshopObjectSelection' in node_ids
assert 'MediaToolkit_ResizeImageForGemini' in node_ids
assert 'MediaToolkit_MatchGeminiAspectRatio' in node_ids
# D. 注册与 Schema 生成期间零次可选依赖导入尝试（惰性导入：执行前不碰 ps_select/pywin32）。
assert blocked_attempts==[], blocked_attempts

from mediatoolkit.nodes.workflow.image_or_solid import UseImageOrSolidColor
assert UseImageOrSolidColor.execute(2,2,128,255,0).result[0].shape==(1,2,2,3)
from mediatoolkit.core.model_loading import load_birefnet
try:
    load_birefnet()
except (FileNotFoundError,RuntimeError,ValueError):
    pass
else:
    raise AssertionError('missing architecture must not return a fabricated model')
# 2026-12-13-migrate-haigc-psd：PSD 节点在缺依赖时执行必须明确失败，不伪造结果。
from mediatoolkit.nodes.psd.load_psd import LoadPSD
try:
    LoadPSD.execute('','/nonexistent','完整原图层',-1)
except RuntimeError as error:
    assert 'psd-tools' in str(error)
    assert 'requirements.txt' in str(error)
else:
    raise AssertionError('missing psd-tools must fail explicitly')
# NB-02 方案场景：缺写入库时仍可构建图层，保存明确失败且不留下产物。
import torch
from mediatoolkit.nodes.psd.build_psd_layers import BuildPSDLayers
from mediatoolkit.nodes.psd.save_psd import SavePSD
layers = BuildPSDLayers.execute([torch.zeros((1, 4, 4, 3))], '所有单元合成', 100, '正常', '向下', 0, '#FFFFFF', True).result[0]
assert len(layers) == 1 and layers[0]['width'] == 4 and layers[0]['height'] == 4
target = tempfile.mkdtemp()
try:
    SavePSD.execute('missing-writer', None, None, [layers], None, target)
except RuntimeError as error:
    assert 'pytoshop' in str(error)
    assert 'requirements.txt' in str(error)
else:
    raise AssertionError('missing pytoshop must fail explicitly')
assert not list(Path(target).glob('*.psd'))
assert not list(Path(target).glob('*.png'))

# F. Photoshop 对象选择：合法单图单框，缺少运行条件时明确失败（不自动安装、不启动 PS）。
# 两个场景均显式设置核心模块内部持有的 sys 引用，不依赖当前宿主操作系统：
# 不改全局 sys.platform/maxsize、不 mock _load_ps_select、不跳过、不放宽断言。
import unittest.mock

from PIL import Image

import folder_paths

temp_root = tempfile.mkdtemp()
folder_paths.get_temp_directory = lambda: temp_root
from mediatoolkit.nodes.segmentation.photoshop_object_selection import PhotoshopObjectSelection
from mediatoolkit.core import photoshop_selection

image = torch.zeros((1, 4, 3, 3), dtype=torch.float32)
crop_box = [0, 0, 2, 2]
# 前面 BiRefNet/PSD 检查本身会尝试各自的依赖；快照基线以隔离 Photoshop 部分的新增尝试。
baseline_attempts = list(blocked_attempts)


def _forbid_png_writes():
    '''PNG 写入边界监控：任何 Image.save 调用即失败（目录为空断言之外的写入期证明）。'''
    return unittest.mock.patch.object(
        Image.Image,
        "save",
        side_effect=AssertionError("缺少 Photoshop 执行条件时不得写入 PNG"),
    )


# 场景一：模拟不支持的平台——真实 _load_ps_select 在导入检查前直接拒绝。
photoshop_selection.sys = types.SimpleNamespace(platform="linux", maxsize=2**63 - 1)
with _forbid_png_writes() as save_spy:
    try:
        PhotoshopObjectSelection.execute([image], [crop_box])
    except ValueError as error:
        assert "64 位 Windows" in str(error), str(error)
    else:
        raise AssertionError("unsupported platform must fail explicitly")
    assert blocked_attempts == baseline_attempts, blocked_attempts  # 平台拒绝发生在导入之前：零次 ps_select 导入尝试
    save_spy.assert_not_called()  # 零次 Image.save
assert list(Path(temp_root).iterdir()) == []  # 无输入 PNG 写入、无工作区遗留

# 场景二：模拟 64 位 Windows 且 ps_select 缺失——真实 _load_ps_select 发起惰性导入。
photoshop_selection.sys = types.SimpleNamespace(platform="win32", maxsize=2**63 - 1)
with _forbid_png_writes() as save_spy:
    try:
        PhotoshopObjectSelection.execute([image], [crop_box])
    except ValueError as error:
        assert "未安装 ps-select" in str(error), str(error)
    else:
        raise AssertionError("missing ps-select on win64 must fail explicitly")
    assert blocked_attempts == baseline_attempts + ["ps_select"], blocked_attempts  # 真实 _load_ps_select 发起了一次惰性导入
    save_spy.assert_not_called()  # 零次 Image.save
assert list(Path(temp_root).iterdir()) == []  # 失败发生在建目录之前：无输入 PNG、无遗留
"""
    result = subprocess.run([sys.executable, "-c", script, str(root)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
