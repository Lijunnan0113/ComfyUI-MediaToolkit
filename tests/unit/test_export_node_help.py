"""节点帮助导出器最小回归测试：默认值为含竖线字符串时的 Markdown 转义与清单保真。"""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

from comfy_api.latest import io

ROOT = Path(__file__).resolve().parents[2]


def _load_export_module():
    spec = importlib.util.spec_from_file_location("export_node_help", ROOT / "tools/export_node_help.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _split_markdown_table_row(line: str) -> list[str]:
    stripped = line.strip()
    assert stripped.startswith("|") and stripped.endswith("|")
    return [cell.strip() for cell in re.split(r"(?<!\\)\|", stripped)[1:-1]]


class _PipeDefaultTestNode(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="Test_PipeDefaultNode",
            display_name="竖线默认值测试节点",
            category="MediaToolkit/图像",
            description="用于验证帮助导出时默认值含竖线不会破坏 Markdown 表格列数。",
            inputs=[
                io.Combo.Input(
                    "preset_size",
                    options=["auto (2k | 4k)", "fixed"],
                    default="auto (2k | 4k)",
                    display_name="目标尺寸",
                    tooltip="选择所需输出尺寸",
                ),
                io.String.Input(
                    "note",
                    default="left | right\nnext",
                    display_name="备注",
                    tooltip="支持 | 与\n换行",
                ),
                io.Image.Input(
                    "image",
                    optional=True,
                    display_name="图像",
                    tooltip="可选图像",
                ),
            ],
            outputs=[
                io.Image.Output(
                    id="image",
                    display_name="图像",
                    tooltip="输出图像",
                ),
            ],
        )

    @classmethod
    def execute(cls, preset_size="auto (2k | 4k)", note="", image=None):
        return io.NodeOutput(image)


def test_export_escapes_pipes_in_markdown_default_without_mutating_schema_or_json(tmp_path, monkeypatch):
    exporter = _load_export_module()
    (tmp_path / "docs/nodes").mkdir(parents=True)
    (tmp_path / "resources").mkdir(parents=True)
    (tmp_path / "resources/node_manifest.json").write_text("[]\n", encoding="utf-8")
    monkeypatch.setattr(exporter, "ROOT", tmp_path)

    exporter.export([_PipeDefaultTestNode])

    md_text = (tmp_path / "docs/nodes/Test_PipeDefaultNode.md").read_text(encoding="utf-8")
    lines = md_text.splitlines()
    preset_line = next(line for line in lines if line.startswith("| preset_size |"))
    assert preset_line == r"| preset_size | COMBO | auto (2k \| 4k) | 选择所需输出尺寸 |"
    assert _split_markdown_table_row(preset_line) == [
        "preset_size",
        "COMBO",
        r"auto (2k \| 4k)",
        "选择所需输出尺寸",
    ]

    note_line = next(line for line in lines if line.startswith("| note |"))
    assert _split_markdown_table_row(note_line) == [
        "note",
        "STRING",
        r"left \| right<br>next",
        r"支持 \| 与<br>换行",
    ]

    image_line = next(line for line in lines if line.startswith("| image | IMAGE |"))
    assert _split_markdown_table_row(image_line) == ["image", "IMAGE", "—", "可选图像"]

    # JSON 与运行时 Schema 不写入 Markdown 转义字符
    manifest = json.loads((tmp_path / "resources/schema_manifest.json").read_text(encoding="utf-8"))
    assert manifest[0]["inputs"][0]["default"] == "auto (2k | 4k)"
    assert manifest[0]["inputs"][1]["default"] == "left | right\nnext"
    assert _PipeDefaultTestNode.define_schema().inputs[0].default == "auto (2k | 4k)"


def test_generated_gemini_help_doc_and_schema_manifest_preserve_columns_and_raw_default():
    md_path = ROOT / "docs/nodes/MediaToolkit_ResizeImageForGemini.md"
    lines = md_path.read_text(encoding="utf-8").splitlines()
    preset_line = next(line for line in lines if line.startswith("| preset_size |"))
    cells = _split_markdown_table_row(preset_line)
    assert len(cells) == 4
    assert cells[:3] == ["preset_size", "COMBO", r"auto (2k \| 4k)"]

    manifest = json.loads((ROOT / "resources/schema_manifest.json").read_text(encoding="utf-8"))
    by_id = {row["node_id"]: row for row in manifest}
    assert len(manifest) == 61
    assert by_id["MediaToolkit_ResizeImageForGemini"]["inputs"][0]["default"] == "auto (2k | 4k)"
