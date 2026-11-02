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
        if fullname.split('.')[0] in {'colour','safetensors','torchvision','transformers','timm'}:
            raise ImportError('intentionally unavailable optional library')
sys.meta_path.insert(0,BlockOptional())
root=sys.argv[1]
spec=importlib.util.spec_from_file_location('harness',root+'/tests/sdk_harness.py')
harness=importlib.util.module_from_spec(spec);spec.loader.exec_module(harness);harness.install_sdk()
from mediatoolkit.extension import NODE_CLASSES
assert len(NODE_CLASSES)==49
assert len({c.define_schema().node_id for c in NODE_CLASSES})==49
from mediatoolkit.nodes.workflow.image_or_solid import UseImageOrSolidColor
assert UseImageOrSolidColor.execute(2,2,128,255,0).result[0].shape==(1,2,2,3)
from mediatoolkit.core.model_loading import load_birefnet
try:
    load_birefnet()
except (FileNotFoundError,RuntimeError,ValueError):
    pass
else:
    raise AssertionError('missing architecture must not return a fabricated model')
"""
    result = subprocess.run([sys.executable, "-c", script, str(root)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
