"""NB-02 缓存钩子、hidden 与 not_idempotent 基线。

只补现有测试未锁定的缺口（完整存在集合、固定摘要、缺失分支、文件列表变化），
不重复 `test_video_sdk_boundaries.py`、`test_psd_nodes.py`、`test_workflow_io.py`
与 `test_image_mask_defects.py` 已有的等价断言。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import cv2
import numpy as np
from mediatoolkit.extension import NODE_CLASSES
from mediatoolkit.nodes.image.logo_overlay import OverlayLogoFromFile
from mediatoolkit.nodes.io.folder_image_loader import LoadImageByFolderIndex
from mediatoolkit.nodes.io.load_rgba import LoadRGBAImage
from mediatoolkit.nodes.workflow.prompt_batch_queue import PromptBatchQueue

ROOT = Path(__file__).resolve().parents[2]

FINGERPRINT_NODE_IDS = {
    "MediaToolkit_OverlayLogoFromFile",
    "MediaToolkit_LoadRGBAImage",
    "MediaToolkit_LoadImageByFolderIndex",
    "MediaToolkit_ListSubfolders",
    "MediaToolkit_SelectVideoWithConfirmation",
    "MediaToolkit_PromptBatchQueue",
}

NOT_IDEMPOTENT_NODE_IDS = {
    "MediaToolkit_SubmitH3TextRegeneration",
    "MediaToolkit_SubmitH3FirstFrameRegeneration",
    "MediaToolkit_SubmitH3ReferenceRegeneration",
    "MediaToolkit_FetchH3Regeneration",
    "MediaToolkit_SelectVideoWithConfirmation",
}

# 声明形态（define_schema().hidden，亦即 schema_manifest.json 导出的字段）
DECLARED_HIDDEN = {
    "MediaToolkit_SubmitH3TextRegeneration": ["PROMPT", "UNIQUE_ID"],
    "MediaToolkit_SubmitH3FirstFrameRegeneration": ["PROMPT", "UNIQUE_ID"],
    "MediaToolkit_SubmitH3ReferenceRegeneration": ["PROMPT", "UNIQUE_ID"],
    "MediaToolkit_FetchH3Regeneration": [],
    "MediaToolkit_SelectVideoWithConfirmation": ["UNIQUE_ID", "EXTRA_PNGINFO"],
    "MediaToolkit_GenerateImageByAPI": ["UNIQUE_ID"],
    "MediaToolkit_SavePSD": [],
}

# SDK Schema.finalize() 形态（输出节点自动追加 PROMPT/EXTRA_PNGINFO）
FINALIZED_HIDDEN = {
    **DECLARED_HIDDEN,
    "MediaToolkit_SubmitH3TextRegeneration": ["PROMPT", "UNIQUE_ID", "EXTRA_PNGINFO"],
    "MediaToolkit_SubmitH3FirstFrameRegeneration": ["PROMPT", "UNIQUE_ID", "EXTRA_PNGINFO"],
    "MediaToolkit_SubmitH3ReferenceRegeneration": ["PROMPT", "UNIQUE_ID", "EXTRA_PNGINFO"],
    "MediaToolkit_FetchH3Regeneration": ["PROMPT", "EXTRA_PNGINFO"],
    "MediaToolkit_SavePSD": ["PROMPT", "EXTRA_PNGINFO"],
}


def _schemas():
    return {cls.define_schema().node_id: cls for cls in NODE_CLASSES}


def test_cache_hook_hidden_and_not_idempotent_sets_are_frozen():
    schemas = _schemas()
    assert len(schemas) == 59

    fingerprints = {node_id for node_id, cls in schemas.items() if "fingerprint_inputs" in cls.__dict__}
    assert fingerprints == FINGERPRINT_NODE_IDS

    not_idempotent = {node_id for node_id, cls in schemas.items() if cls.define_schema().not_idempotent}
    assert not_idempotent == NOT_IDEMPOTENT_NODE_IDS

    declared = {node_id: [str(h.value) for h in cls.define_schema().hidden] for node_id, cls in schemas.items()}
    assert {key: value for key, value in declared.items() if value} == {
        key: value for key, value in DECLARED_HIDDEN.items() if value
    }

    finalized = {
        node_id: [str(h.value) for h in cls.FINALIZE_SCHEMA().hidden] for node_id, cls in schemas.items()
    }
    assert {key: value for key, value in finalized.items() if value} == {
        key: value for key, value in FINALIZED_HIDDEN.items() if value
    }
    assert all(value == [] for value in finalized.values() if value == [])


def test_schema_manifest_matches_declared_hidden_and_not_idempotent():
    manifest = {
        row["node_id"]: row
        for row in json.loads((ROOT / "resources/schema_manifest.json").read_text(encoding="utf-8"))
    }
    schemas = _schemas()
    assert set(manifest) == set(schemas)
    for node_id, cls in schemas.items():
        schema = cls.define_schema()
        row = manifest[node_id]
        assert row["hidden"] == [str(h.value) for h in schema.hidden], node_id
        assert row["not_idempotent"] == schema.not_idempotent, node_id
        assert row["is_output_node"] == schema.is_output_node, node_id


def test_prompt_batch_queue_fingerprint_locks_three_parameters():
    # 固定摘要：仅由 文本_种子_最少字符数 组成（旧 IS_CHANGED 冻结规则）
    expected = hashlib.md5(b"hello_7_3").hexdigest()
    digest = PromptBatchQueue.fingerprint_inputs(
        "hello", "按行分割", "---", True, True, False, 7, "pre", "suf", 3
    )
    assert digest == expected
    changed = {
        PromptBatchQueue.fingerprint_inputs(text, "按行分割", "---", True, True, False, seed, "", "", min_chars)
        for text, seed, min_chars in (("hello", 8, 3), ("hello", 7, 4), ("hello!", 7, 3))
    }
    assert digest not in changed and len(changed) == 3


def test_load_rgba_fingerprint_tracks_file_identity(tmp_path, monkeypatch):
    import folder_paths

    monkeypatch.setattr(folder_paths, "get_input_directory", lambda: str(tmp_path))
    monkeypatch.setattr(folder_paths, "get_annotated_filepath", lambda name: str(tmp_path / name))
    path = tmp_path / "rgba.png"
    payload = cv2.imencode(".png", np.zeros((2, 2, 4), dtype=np.uint8))[1].tobytes()
    path.write_bytes(payload)
    first = LoadRGBAImage.fingerprint_inputs("rgba.png")
    path.write_bytes(payload + b"changed")
    second = LoadRGBAImage.fingerprint_inputs("rgba.png")
    assert len(first) == 64 and first != second
    assert LoadRGBAImage.fingerprint_inputs("absent.png") == "missing"


def test_logo_fingerprint_missing_file_returns_missing_tuple(tmp_path, monkeypatch):
    import folder_paths

    monkeypatch.setattr(folder_paths, "get_input_directory", lambda: str(tmp_path))
    assert OverlayLogoFromFile.fingerprint_inputs("absent.png") == ("missing", "absent.png")


def test_folder_loader_fingerprint_tracks_file_list_add_and_remove(tmp_path):
    (tmp_path / "a.png").write_bytes(b"a")
    (tmp_path / "b.png").write_bytes(b"b")
    first = LoadImageByFolderIndex.fingerprint_inputs(str(tmp_path), 0)
    (tmp_path / "c.png").write_bytes(b"c")
    second = LoadImageByFolderIndex.fingerprint_inputs(str(tmp_path), 0)
    (tmp_path / "a.png").unlink()
    third = LoadImageByFolderIndex.fingerprint_inputs(str(tmp_path), 0)
    assert len({first, second, third}) == 3
