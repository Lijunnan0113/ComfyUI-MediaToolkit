import os
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import pytest
import torch
from mediatoolkit.nodes.segmentation import remove_background_birefnet


class DeterministicInference:
    def __call__(self, inputs):
        return [inputs[:, :1] * 0.2]


def legacy_node():
    source = Path(os.environ.get("MEDIATOOLKIT_LEGACY_SOURCE", str(Path(__file__).resolve().parents[3] / "CHW"))) / "birefnet_node.py"
    if not source.is_file():
        pytest.skip("旧来源目录未提供，当前仅执行冻结算法契约测试。")
    spec = spec_from_file_location("legacy_birefnet_numeric_baseline", source)
    legacy = module_from_spec(spec)
    spec.loader.exec_module(legacy)
    node = legacy.BiRefNetNode()
    node._ensure_model_loaded = lambda: (DeterministicInference(), "cpu")
    return node


@pytest.mark.parametrize("channels", [3, 4])
def test_birefnet_pre_and_post_processing_matches_legacy_with_mock_inference(monkeypatch, channels):
    torch.manual_seed(7)
    image = torch.rand(2, 11, 9, channels)
    constraint = torch.rand(2, 7, 5)
    old = legacy_node().segment(image, constraint, threshold=0.8)
    monkeypatch.setattr(remove_background_birefnet, "load_birefnet", lambda: (DeterministicInference(), "cpu"))
    actual = remove_background_birefnet.RemoveBackgroundBiRefNet.execute(image, constraint, threshold=0.8).result
    for expected, result in zip(old, actual):
        assert torch.equal(result, expected)
        assert result.dtype == torch.float32
        assert result.device.type == "cpu"
    assert actual[0].shape == (1, 11, 9)
    assert actual[1].shape == (1, 11, 9, 3)


def test_birefnet_threshold_does_not_change_legacy_soft_outputs(monkeypatch):
    try:
        import torchvision  # noqa: F401
    except ImportError:
        pytest.skip("宿主缺 torchvision：BiRefNet 预处理路径按缺依赖契约不可用（test_optional_resources 锁定降级行为）。")
    image = torch.full((1, 11, 9, 3), 0.5)
    monkeypatch.setattr(remove_background_birefnet, "load_birefnet", lambda: (DeterministicInference(), "cpu"))
    low = remove_background_birefnet.RemoveBackgroundBiRefNet.execute(image, threshold=0.0).result
    high = remove_background_birefnet.RemoveBackgroundBiRefNet.execute(image, threshold=1.0).result
    assert all(torch.equal(left, right) for left, right in zip(low, high))
