import ast
import os
from pathlib import Path

import pytest


def test_old_shared_confirmation_leaks_missing_input_on_second_call(tmp_path, monkeypatch):
    import comfy.model_management

    class Interrupted(Exception):
        pass

    monkeypatch.setattr(comfy.model_management, "InterruptProcessingException", Interrupted, raising=False)
    source = Path(os.environ.get("MEDIATOOLKIT_LEGACY_SOURCE", str(Path(__file__).resolve().parents[3] / "CHW"))) / "video_relay_node.py"
    if not source.is_file():
        pytest.skip("旧来源目录未提供，当前仅执行修复契约测试。")
    tree = ast.parse(source.read_text(encoding="utf-8-sig"))
    node = next(item for item in tree.body if isinstance(item, ast.ClassDef) and item.name == "VideoRelayNode")
    namespace = {"comfy": __import__("comfy"), "__file__": str(tmp_path / "video_relay_node.py")}
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(source), "exec"), namespace)  # noqa: S102 - 只读旧确认方法仅在 pytest 临时目录复现共享文件状态缺陷。
    legacy = namespace["VideoRelayNode"]()
    with pytest.raises(Interrupted):
        legacy.choose("video_1")
    assert legacy.choose("video_1") == (None, 1)
