import subprocess
import sys
from pathlib import Path


def test_all_nodes_register_without_optional_model_or_color_libraries():
    root = Path(__file__).resolve().parents[2]
    script = """
import importlib.abc
import importlib.util
import sys
class BlockOptional(importlib.abc.MetaPathFinder):
    def find_spec(self,fullname,path=None,target=None):
        if fullname.split('.')[0] in {'colour','safetensors','torchvision','transformers','timm','psd_tools','pytoshop'}:
            raise ImportError('intentionally unavailable optional library')
sys.meta_path.insert(0,BlockOptional())
root=sys.argv[1]
spec=importlib.util.spec_from_file_location('harness',root+'/tests/sdk_harness.py')
harness=importlib.util.module_from_spec(spec);spec.loader.exec_module(harness);harness.install_sdk()
from mediatoolkit.extension import NODE_CLASSES
assert len(NODE_CLASSES)==59
assert len({c.define_schema().node_id for c in NODE_CLASSES})==59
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
else:
    raise AssertionError('missing psd-tools must fail explicitly')
# NB-02 方案场景：缺写入库时仍可构建图层，保存明确失败且不留下产物。
import tempfile
from pathlib import Path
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
else:
    raise AssertionError('missing pytoshop must fail explicitly')
assert not list(Path(target).glob('*.psd'))
assert not list(Path(target).glob('*.png'))
"""
    result = subprocess.run([sys.executable, "-c", script, str(root)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
