"""六个图像/掩码节点的自包含黄金基线（M23，2026-12-11）。

不依赖 MEDIATOOLKIT_LEGACY_SOURCE：消除"旧源码目录缺失 → 全部回归用例跳过"的覆盖空窗，
使 execute 主体至少有一组无条件断言。黄金输出由当前实现按 regression 测试同款输入
（seed 20261009）冻结；旧源码对照回归仍由 tests/regression/test_image_mask_legacy.py 覆盖。
"""

from pathlib import Path

import numpy as np
import pytest
import torch
from mediatoolkit.nodes.image.alpha_blend import BlendImageWithAlpha
from mediatoolkit.nodes.image.edge_sharpen import SharpenImageEdges
from mediatoolkit.nodes.image.image_max_dimension import GetImageMaxDimension
from mediatoolkit.nodes.image.image_stack import StackImagesVertically
from mediatoolkit.nodes.image.masked_blend import BlendImagesWithMask
from mediatoolkit.nodes.image.smart_crop import CropImageByMaskCentroid

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


@pytest.fixture(scope="module")
def golden():
    with np.load(FIXTURES / "image_mask_golden.npz") as values:
        return {k: values[k] for k in values.files}


@pytest.fixture(scope="module")
def inputs(golden):
    return (
        torch.from_numpy(golden["input_image"]),
        torch.from_numpy(golden["input_mask"]),
    )


def test_smart_crop_matches_golden_baseline(inputs, golden):
    image, mask = inputs
    out_image, out_mask = CropImageByMaskCentroid.execute(image, mask, "1:1", 3, 2, 0.8).result
    np.testing.assert_array_equal(out_image.numpy(), golden["smart_crop_image"])
    np.testing.assert_array_equal(out_mask.numpy(), golden["smart_crop_mask"])


def test_image_stack_matches_golden_baseline(inputs, golden):
    image, _ = inputs
    output, count = StackImagesVertically.execute(2, "min", image_1=image, image_2=image).result
    np.testing.assert_array_equal(output.numpy(), golden["image_stack_output"])
    assert count == int(golden["image_stack_count"])


def test_alpha_blend_matches_golden_baseline(inputs, golden):
    image, mask = inputs
    output = BlendImageWithAlpha.execute(image, image, mask).result[0]
    np.testing.assert_array_equal(output.numpy(), golden["alpha_blend_output"])


def test_masked_blend_matches_golden_baseline(inputs, golden):
    image, mask = inputs
    output = BlendImagesWithMask.execute(image, image, mask, 0.8).result[0]
    np.testing.assert_array_equal(output.numpy(), golden["masked_blend_output"])


def test_edge_sharpen_matches_golden_baseline(inputs, golden):
    image, _ = inputs
    output = SharpenImageEdges.execute(image, "canny", 1.0, None, 50, 150, 3).result[0]
    np.testing.assert_array_equal(output.numpy(), golden["edge_sharpen_output"])


def test_max_dimension_matches_golden_baseline(inputs, golden):
    image, _ = inputs
    assert GetImageMaxDimension.execute(image).result[0] == int(golden["max_dimension"])


def test_guarded_nodes_reject_degenerate_inputs(inputs):
    """M14/M15/M16/M17 守卫回归：退化输入须明确报错（汇总于本文件保持 M23 就地性）。"""
    image, _ = inputs
    from mediatoolkit.nodes.mask.draw_bboxes_mask import DrawBBoxesAndMask
    from mediatoolkit.nodes.mask.mask_comparison import CompareMaskSimilarity
    from mediatoolkit.nodes.mask.mask_contour import DrawMaskContour
    from mediatoolkit.nodes.mask.mask_edge_sharpen import SharpenMaskEdges

    with pytest.raises(ValueError, match="稠密浮点"):
        DrawMaskContour.execute("not-a-tensor")
    with pytest.raises(ValueError, match="非空"):
        SharpenMaskEdges.execute(torch.zeros(0, 8, 8))
    nan_mask = torch.zeros(1, 8, 8)
    nan_mask[0, 0, 0] = float("nan")
    with pytest.raises(ValueError, match="有限"):
        CompareMaskSimilarity.execute(nan_mask, torch.ones(1, 8, 8), 0.6)
    with pytest.raises(ValueError, match="缺少字段"):
        DrawBBoxesAndMask.execute([{"x": 1.0, "y": 2.0, "width": 3.0}], image)


def test_folder_loader_oserror_contract(tmp_path, monkeypatch, caplog):
    """M13 回归（2026-12-11）：目录枚举/文件读取 OSError 按契约返回空结果并告警。"""
    import logging

    from mediatoolkit.core.files import folder_images
    from mediatoolkit.nodes.io.folder_image_loader import LoadImageByFolderIndex

    folder = tmp_path / "gallery"
    folder.mkdir()
    (folder / "a.png").write_bytes(b"stub")

    def refusing_iterdir(self):
        raise PermissionError(13, "访问被拒绝")

    monkeypatch.setattr(Path, "iterdir", refusing_iterdir)
    with caplog.at_level(logging.WARNING):
        assert folder_images(folder) == []
    assert "不可访问" in caplog.text

    # 枚举成功但文件读取失败：保留数量与文件名
    monkeypatch.undo()  # 恢复 iterdir
    real_images = folder_images(folder)
    assert len(real_images) == 1

    def refusing_read(self):
        raise PermissionError(13, "读取被拒绝")

    monkeypatch.setattr(Path, "read_bytes", refusing_read)
    with caplog.at_level(logging.WARNING):
        image, total, filename = LoadImageByFolderIndex.execute(str(folder), 0).result
    assert image is None and total == 1 and filename == "a.png"
    assert "读取失败" in caplog.text


def test_defect_fixtures_are_consumed_by_tests():
    """L13 回归（2026-12-11）：缺陷登记 fixture 须与测试套件对应，防止登记漂移。

    color_defects.json / image_mask_defects.json 的每条登记 id 都应出现在
    tests/ 的某个文件中（验证报告声称"见 fixture 及对应测试"）。
    """
    import json

    for name in ("color_defects.json", "image_mask_defects.json"):
        registry = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
        assert registry, f"{name} 不应为空"
        corpus = "".join(
            path.read_text(encoding="utf-8")
            for path in list((FIXTURES.parent / "unit").glob("test_*.py"))
            + list((FIXTURES.parent / "regression").glob("test_*.py"))
        )
        # color 登记为 id 列表；image_mask 登记为组名 → 条目 dict（键即登记标识）。
        labels = registry if isinstance(registry, list) else list(registry)
        for entry in labels:
            if isinstance(registry, list):
                defect_id = entry["id"]
            else:
                defect_id = entry
            assert defect_id in corpus, f"{name} 的 {defect_id} 未被任何测试引用"
