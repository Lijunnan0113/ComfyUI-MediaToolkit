import ast
import asyncio
import inspect
import json
import tomllib
from pathlib import Path

from comfy_api.latest import io
from mediatoolkit import comfy_entrypoint
from mediatoolkit.extension import NODE_CLASSES

ROOT = Path(__file__).resolve().parents[2]
LEGACY = {
    r["old_id"]: r for r in json.loads((ROOT / "tests/fixtures/legacy_contracts.json").read_text(encoding="utf-8"))
}
MANIFEST = json.loads((ROOT / "resources/node_manifest.json").read_text(encoding="utf-8"))


def test_native_v3_schemas_match_frozen_contracts():
    extension = asyncio.run(comfy_entrypoint())
    assert asyncio.run(extension.get_node_list()) == list(NODE_CLASSES)
    assert len(NODE_CLASSES) == len(MANIFEST) == 49
    actual = {c.define_schema().node_id: c for c in NODE_CLASSES}
    assert len(actual) == 49
    for row in MANIFEST:
        cls = actual[row["new_id"]]
        old = LEGACY[row["old_id"]]
        schema = cls.define_schema()
        assert issubclass(cls, io.ComfyNode)
        assert isinstance(cls.__dict__["execute"], classmethod)
        assert isinstance(cls.__dict__["define_schema"], classmethod)
        assert cls.__module__ == "mediatoolkit." + row["module"]
        assert not {
            "INPUT_TYPES",
            "RETURN_TYPES",
            "FUNCTION",
            "NODE_CLASS_MAPPINGS",
            "IS_CHANGED",
            "VALIDATE_INPUTS",
        }.intersection(cls.__dict__)
        assert schema.description and schema.display_name and "CHW" not in schema.display_name
        assert schema.category in {
            "MediaToolkit/" + x for x in ("色彩", "图像", "掩码", "流程", "输入输出", "分割", "视频")
        }
        assert schema.is_output_node == old["output_root"]
        assert schema.is_input_list == old["input_list"]
        assert [x.io_type for x in schema.outputs] == old["outputs"]
        assert [x.id for x in schema.outputs] == old["output_names"]
        assert all(x.tooltip for x in schema.inputs + schema.outputs)
        assert not any(x.lazy for x in schema.inputs)
        signature = inspect.signature(cls.execute)
        declared = {x.id for x in schema.inputs}
        explicit = {name for name, p in signature.parameters.items() if p.kind is not inspect.Parameter.VAR_KEYWORD}
        assert explicit.issubset(declared)
        if not any(p.kind is inspect.Parameter.VAR_KEYWORD for p in signature.parameters.values()):
            assert declared == explicit
        old_inputs = [
            (k, v, g)
            for g in ("required", "optional")
            for k, v in old["inputs"].get(g, {}).items()
            if not (row["old_id"] == "WhiteBalanceNode" and k == "linearize_gamma")
        ]
        assert [x.id for x in schema.inputs] == [k for k, _, _ in old_inputs]
        for field, (name, legacy, group) in zip(schema.inputs, old_inputs):
            assert field.optional == (group == "optional")
            assert field.io_type == ("COMBO" if isinstance(legacy[0], list) else legacy[0])
            config = legacy[1] if len(legacy) > 1 else {}
            for key in ("default", "min", "max", "step", "multiline"):
                if key in config:
                    assert getattr(field, key) == config[key], (row["new_id"], name, key)
            if isinstance(legacy[0], list) and not getattr(field, "upload", None):
                assert field.options == legacy[0]
                assert all(str(option) in field.tooltip for option in field.options)
        # 审计 C2（F8）：冻结 fixture 的其余字段须被消费，改动冻结值时测试失败。
        declared_ids = [x.id for x in schema.inputs]
        for widget_id in old.get("old_widget_ids", []):
            skip = row["old_id"] == "WhiteBalanceNode" and widget_id == "linearize_gamma"
            assert skip or widget_id in declared_ids, (row["new_id"], "old_widget_ids", widget_id)
        for output_index, flags in enumerate(old.get("output_list", [])):
            assert schema.outputs[output_index].is_output_list == bool(flags), (row["new_id"], "output_list")
        for method_name in old.get("special_methods", []):
            assert method_name in cls.__dict__ or hasattr(cls, method_name), (row["new_id"], "special_methods", method_name)
        info = cls.GET_NODE_INFO_V1()
        assert info["name"] == schema.node_id


def test_runtime_source_has_no_print_registration_alias_or_path_injection():
    forbidden = {
        "print",
        "INPUT_TYPES",
        "IS_CHANGED",
        "VALIDATE_INPUTS",
        "NODE_CLASS_MAPPINGS",
        "NODE_DISPLAY_NAME_MAPPINGS",
    }
    paths = [
        ROOT / "__init__.py",
        ROOT / "extension.py",
        *(ROOT / "nodes").rglob("*.py"),
        *(ROOT / "core").rglob("*.py"),
    ]
    for path in paths:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Name):
                assert node.id not in forbidden, (path, node.id)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                assert ast.unparse(node.func) not in {"sys.path.append", "sys.path.insert", "sys.path.extend"}, path
        assert "comfyui-workflow-encrypt" not in path.read_text(encoding="utf-8")


def test_requirements_share_core_dependency_declaration():
    declaration = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    requirements = [
        line.strip()
        for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    ]
    assert requirements == declaration["dependencies"]
    assert not any(x.startswith(("torch", "torchvision")) for x in requirements)
