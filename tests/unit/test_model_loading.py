import ast
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from mediatoolkit.core.model_loading import ModelCache, architecture_identity, file_digest, import_architecture
from mediatoolkit.nodes.segmentation.remove_background_birefnet import RemoveBackgroundBiRefNet


def test_old_loader_permanently_caches_missing_resource_failure(tmp_path):
    source = Path(os.environ.get("MEDIATOOLKIT_LEGACY_SOURCE", str(Path(__file__).resolve().parents[3] / "CHW"))) / "birefnet_node.py"
    if not source.is_file():
        pytest.skip("旧来源目录未提供，当前仅执行修复契约测试。")
    tree = ast.parse(source.read_text(encoding="utf-8-sig"))
    node = next(item for item in tree.body if isinstance(item, ast.ClassDef) and item.name == "BiRefNetNode")
    namespace = {
        "os": os,
        "MODEL_WEIGHTS_PATH": str(tmp_path / "weights"),
        "MODEL_CACHE_DIR": str(tmp_path / "architecture"),
    }
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(source), "exec"), namespace)  # noqa: S102 - 只读旧源码中隔离的加载方法用于缺陷复现，不导入模型资源。
    legacy = namespace["BiRefNetNode"]()
    with pytest.raises(FileNotFoundError):
        legacy._ensure_model_loaded()
    (tmp_path / "weights").write_bytes(b"fixed-resource")
    (tmp_path / "architecture").mkdir()
    with pytest.raises(FileNotFoundError, match="模型文件不存在"):
        legacy._ensure_model_loaded()


def test_failed_load_can_be_retried_after_resource_repair():
    cache = ModelCache()
    calls = []

    def loader():
        calls.append(1)
        if len(calls) == 1:
            raise FileNotFoundError("resource missing")
        return object()

    with pytest.raises(FileNotFoundError):
        cache.get("same-key", loader)
    model = cache.get("same-key", loader)
    assert cache.get("same-key", loader) is model
    assert len(calls) == 2


def test_concurrent_model_load_only_publishes_one_complete_result():
    cache = ModelCache()
    calls = []

    def loader():
        calls.append(1)
        return object()

    with ThreadPoolExecutor(max_workers=8) as executor:
        models = list(executor.map(lambda _: cache.get(("same-files", "cpu", "float32"), loader), range(16)))
    assert len(calls) == 1
    assert all(model is models[0] for model in models)
    other = cache.get(("new-files", "cpu", "float32"), loader)
    assert other is not models[0]


def architecture_fixture(tmp_path):
    architecture = tmp_path / "architecture"
    architecture.mkdir()
    (architecture / "BiRefNet_config.py").write_text("class BiRefNetConfig: pass\n")
    (architecture / "birefnet.py").write_text("from .BiRefNet_config import BiRefNetConfig\nclass BiRefNet: pass\n")
    weights = tmp_path / "weights.safetensors"
    weights.write_bytes(b"test-only-weights")
    manifest = {
        "source": "test-fixture",
        "revision": "test-revision",
        "license": "test-only",
        "files": {path.name: file_digest(path) for path in architecture.glob("*.py")},
        "weights_sha256": file_digest(weights),
    }
    (architecture / "manifest.json").write_text(json.dumps(manifest))
    return architecture, weights, manifest


def test_model_identity_checks_complete_code_and_same_path_weight_replacement(tmp_path):
    architecture, weights, manifest = architecture_fixture(tmp_path)
    identity = architecture_identity(architecture, weights)
    weights.write_bytes(b"replaced-weights")
    with pytest.raises(ValueError, match="权重校验不匹配"):
        architecture_identity(architecture, weights)
    manifest["weights_sha256"] = file_digest(weights)
    (architecture / "manifest.json").write_text(json.dumps(manifest))
    assert architecture_identity(architecture, weights) != identity
    (architecture / "extra.py").write_text("unreviewed = True")
    with pytest.raises(ValueError, match="所有 Python 文件"):
        architecture_identity(architecture, weights)


def test_missing_architecture_is_explicit_and_node_schema_remains_available(tmp_path):
    with pytest.raises(FileNotFoundError, match="不会下载或改用其他框架"):
        architecture_identity(tmp_path / "missing", tmp_path / "weights")
    schema = RemoveBackgroundBiRefNet.define_schema()
    assert schema.node_id == "MediaToolkit_RemoveBackgroundBiRefNet"
    assert [field.io_type for field in schema.outputs] == ["MASK", "IMAGE"]
    assert schema.inputs[-1].default == 0.5


def test_architecture_import_uses_relative_package_without_sys_path_mutation(tmp_path):
    import sys

    architecture, weights, _ = architecture_fixture(tmp_path)
    identity = architecture_identity(architecture, weights)
    before = list(sys.path)
    model, configuration = import_architecture(architecture, identity)
    assert model.BiRefNetConfig is configuration.BiRefNetConfig
    assert sys.path == before


def test_threshold_api_range_is_checked_before_model_resource_access():
    # M5（2026-12-11）：必填媒体输入 None 也属参数校验，且仍在模型资源访问前报错；
    # 传合法 None 占位以越过媒体 None 检查，锁定 threshold 范围校验先行。
    with pytest.raises(ValueError, match="允许范围"):
        RemoveBackgroundBiRefNet.execute(_none_like_image(), threshold=2.0)
    with pytest.raises(ValueError, match="输入为 None"):
        RemoveBackgroundBiRefNet.execute(None, threshold=2.0)


class _NoneLikeImage:
    """非 None 哨兵：越过 M5 媒体 None 检查，随后触发 threshold 范围校验。"""

    def cpu(self):  # pragma: no cover - 永不应到达模型访问
        raise AssertionError("不应触及张量转换：threshold 范围校验须先行")

    def __getattr__(self, name):
        raise AssertionError(f"不应触及媒体处理属性 {name}：threshold 范围校验须先行")


def _none_like_image():
    return _NoneLikeImage()
