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
# HAIGC 第二冻结源（2026-12-13-migrate-haigc-psd）：fixture 由 tools/freeze_legacy_contracts.py --manifest 生成。
HAIGC_FIXTURE = ROOT / "tests/fixtures/haigc_contracts.json"
_haigc_rows = json.loads(HAIGC_FIXTURE.read_text(encoding="utf-8")) if HAIGC_FIXTURE.is_file() else []
HAIGC = {r["old_id"]: r for r in _haigc_rows}
MANIFEST = json.loads((ROOT / "resources/node_manifest.json").read_text(encoding="utf-8"))
# 原生新增节点不在迁移 MANIFEST 中，由本文件的独立契约测试分别覆盖。
NATIVE_ADDITIONS = (
    "MediaToolkit_GenerateImageByAPI",
    "MediaToolkit_PhotoshopObjectSelection",
    "MediaToolkit_ResizeImageForGemini",
    "MediaToolkit_MatchGeminiAspectRatio",
)
EXPECTED_TOTAL = 49 + len(HAIGC) + len(NATIVE_ADDITIONS)


def _frozen_for(row):
    """返回 (冻结契约, input_id_map)：CHW 行无映射；HAIGC 行经 manifest input_id_map 对齐旧中文名→新英文 id。"""
    if row["old_id"] in LEGACY:
        return LEGACY[row["old_id"]], None
    if row["old_id"] in HAIGC:
        return HAIGC[row["old_id"]], row.get("input_id_map") or {}
    raise KeyError(row["old_id"])


def test_native_v3_schemas_match_frozen_contracts():
    extension = asyncio.run(comfy_entrypoint())
    assert asyncio.run(extension.get_node_list()) == list(NODE_CLASSES)
    # 迁移映射 58 行是注册集合的真子集；差集恰为原生新增节点。
    assert len(NODE_CLASSES) == EXPECTED_TOTAL
    assert len(MANIFEST) == EXPECTED_TOTAL - len(NATIVE_ADDITIONS)
    actual = {c.define_schema().node_id: c for c in NODE_CLASSES}
    assert len(actual) == EXPECTED_TOTAL
    manifest_ids = {row["new_id"] for row in MANIFEST}
    assert manifest_ids.isdisjoint(NATIVE_ADDITIONS)
    assert set(actual) - manifest_ids == set(NATIVE_ADDITIONS)
    for row in MANIFEST:
        cls = actual[row["new_id"]]
        old, input_id_map = _frozen_for(row)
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
            "MediaToolkit/" + x for x in ("色彩", "图像", "掩码", "流程", "输入输出", "分割", "视频", "PSD")
        }
        assert schema.is_output_node == old["output_root"]
        assert schema.is_input_list == old["input_list"]
        assert [x.io_type for x in schema.outputs] == old["outputs"]
        # CHW 行：V3 输出 id = 旧输出名（中文）；HAIGC 行：输出 id 英文化，仅断言数量与顺序。
        if input_id_map:
            assert len(schema.outputs) == len(old["output_names"])
        else:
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
        # 2026-12-13-savepsd-output-path：SavePSD 新增可选输入（V1 契约无对应字段）。
        new_inputs_exempt = {"MediaToolkit_SavePSD": {"output_path"}}
        exempt = new_inputs_exempt.get(row["new_id"], set())
        # HAIGC 行：旧输入名为中文，V3 id 经 input_id_map 映射；顺序保持冻结契约顺序。
        expected_ids = [input_id_map.get(k, k) if input_id_map else k for k, _, _ in old_inputs]
        assert [x.id for x in schema.inputs] == expected_ids + [x for x in declared if x in exempt], (
            row["new_id"],
            "input id order",
        )
        for field in schema.inputs:
            if field.id in exempt:
                assert field.optional and field.default == "", (row["new_id"], field.id, "must be optional empty-string")
        for field, (name, legacy, group) in zip(schema.inputs[: len(old_inputs)], old_inputs):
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
            # control_after_generate 的伴随 widget 在 V3 是 Int/Combo 的 control_after_generate 参数，
            # 不是独立输入；基名映射存在即通过。
            base_widget = widget_id.split(":control_after_generate")[0]
            mapped = input_id_map.get(base_widget, base_widget) if input_id_map else base_widget
            skip = row["old_id"] == "WhiteBalanceNode" and widget_id == "linearize_gamma"
            assert skip or mapped in declared_ids, (row["new_id"], "old_widget_ids", widget_id)
        for output_index, flags in enumerate(old.get("output_list", [])):
            assert schema.outputs[output_index].is_output_list == bool(flags), (row["new_id"], "output_list")
        for method_name in old.get("special_methods", []):
            # V3 等价物：IS_CHANGED → fingerprint_inputs（2026-12-13-migrate-haigc-psd）。
            v3_equivalents = {"IS_CHANGED": {"fingerprint_inputs"}}
            accepted = {method_name, *v3_equivalents.get(method_name, set())}
            assert any(name in cls.__dict__ or hasattr(cls, name) for name in accepted), (
                row["new_id"],
                "special_methods",
                method_name,
            )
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
    assert {"psd-tools>=1.9,<2", "pytoshop>=1.2,<2", "six>=1.16,<2"} <= set(requirements)
    assert "psd" not in declaration["optional-dependencies"]
    assert not any(x.startswith(("torch", "torchvision")) for x in requirements)


def test_api_image_generation_native_contract():
    """add-api-image-generation：原生新增节点的独立契约（IMG-01/07 + 控件范围场景）。"""
    from mediatoolkit.nodes.image.generate_image_by_api import GenerateImageByAPI

    schema = GenerateImageByAPI.define_schema()
    assert schema.node_id == "MediaToolkit_GenerateImageByAPI"
    assert schema.display_name == "API 图像生成"
    assert schema.category == "MediaToolkit/图像"
    assert schema.search_aliases and "Relay Image Generator" in schema.search_aliases
    assert not schema.is_output_node  # IMG-07：非输出根，仅参与输出依赖时执行
    assert not schema.not_idempotent  # D1 未决：保留普通缓存
    assert "fingerprint_inputs" not in GenerateImageByAPI.__dict__  # D1 未决：不引入强制失效指纹
    assert schema.description and "待用户手动验收" in schema.description
    assert [x.io_type for x in schema.outputs] == ["IMAGE", "STRING", "STRING"]
    assert [x.id for x in schema.outputs] == ["images", "response", "status"]
    assert [x.is_output_list for x in schema.outputs] == [True, False, False]
    assert all(x.tooltip for x in schema.inputs + schema.outputs)
    assert not any(x.lazy for x in schema.inputs)

    ids = [x.id for x in schema.inputs]
    # Autogrow 参考图 + 标量控件：无 info、无 seed、无轮次、无独立并发字段。
    assert ids[0] == "images" and ids.count("images") == 1
    for forbidden in ("info", "seed", "rounds", "batch", "concurrency", "api_key_env"):
        assert forbidden not in ids
    expected_scalars = {
        "prompt", "api_format", "api_key", "base_url", "model", "image_count",
        "aspect_ratio", "resolution", "timeout_seconds", "google_search",
    }
    assert expected_scalars.issubset(set(ids))
    by_id = {x.id: x for x in schema.inputs}
    assert by_id["prompt"].io_type == "STRING" and by_id["prompt"].multiline
    count_field = by_id["image_count"]
    assert (count_field.min, count_field.max, count_field.default) == (1, 16, 1)
    assert by_id["timeout_seconds"].default == 360
    # IMG-08：Schema 公布全部比例并集，各分支有效子集由同一能力表在预检中限制。
    protocols = __import__("mediatoolkit.core.api_protocols", fromlist=["ALL_RATIOS"])
    assert by_id["aspect_ratio"].options == list(protocols.ALL_RATIOS)
    union = set(protocols.ALL_RATIOS)
    for key, capability in protocols.PROTOCOL_CAPABILITIES.items():
        assert set(capability["ratios"]) <= union, key
    assert set(protocols.GEMINI_RATIOS) < union and "1:3" not in protocols.GEMINI_RATIOS and "1:3" in protocols.GPT_IMAGE2_RATIOS
    assert by_id["api_key"].default == "" and by_id["base_url"].default == "https://api.apiyi.com"
    assert by_id["model"].default == "gemini-nano-banana-2.1"
    combo = by_id["api_format"]
    assert [o.key for o in combo.options] == [
        "v1beta/models", "v1/images", "v1/chat/completions", "runninghub-/openapi/v2"
    ]
    gemini_keys = {x.id for x in combo.options[0].inputs}
    images_keys = {x.id for x in combo.options[1].inputs}
    assert gemini_keys == {"response_modalities", "thinking_level"}
    assert images_keys == {"request_format"}
    # 嵌套 GPT Image 2 分支仅在该请求格式下出现。
    gpt_option = next(o for o in combo.options[1].inputs[0].options if o.key == "GPT Image 2")
    assert {x.id for x in gpt_option.inputs} == {"quality", "moderation"}
    info = GenerateImageByAPI.GET_NODE_INFO_V1()
    assert info["name"] == schema.node_id


def test_api_image_generation_not_in_migration_manifest():
    manifest_ids = {row["new_id"] for row in MANIFEST}
    assert "MediaToolkit_GenerateImageByAPI" not in manifest_ids
    assert len(MANIFEST) == 58  # 旧映射冻结：58 条不增不减


def test_photoshop_object_selection_registration_contract():
    """add-photoshop-object-selection：原生新增节点注册契约（PS-01 + 注册增量场景）。

    必须通过实际注册集合取得该类：证明节点已由 extension.py 显式注册。
    """
    actual = {c.define_schema().node_id: c for c in NODE_CLASSES}
    assert len(actual) == EXPECTED_TOTAL
    assert "MediaToolkit_PhotoshopObjectSelection" in actual
    occurrences = [c for c in NODE_CLASSES if c.__name__ == "PhotoshopObjectSelection"]
    assert len(occurrences) == 1  # NODE_CLASSES 中只出现一次

    cls = actual["MediaToolkit_PhotoshopObjectSelection"]
    assert cls.__name__ == "PhotoshopObjectSelection"
    assert cls.__module__ == "mediatoolkit.nodes.segmentation.photoshop_object_selection"
    schema = cls.define_schema()
    assert schema.node_id == "MediaToolkit_PhotoshopObjectSelection"
    assert schema.display_name == "Photoshop 对象选择"
    assert schema.category == "MediaToolkit/分割"
    assert schema.is_output_node is False  # 非输出根
    assert schema.is_input_list is True
    assert schema.not_idempotent is False  # 默认缓存，不强制失效
    assert schema.hidden == []  # 无隐藏值
    assert "fingerprint_inputs" not in cls.__dict__  # 无缓存指纹钩子
    assert [x.id for x in schema.inputs] == ["image", "crop_box"]
    assert [x.get_io_type() for x in schema.inputs] == ["IMAGE", "BOX"]
    assert all(not x.optional for x in schema.inputs)
    assert [x.id for x in schema.outputs] == ["mask"]
    assert [x.io_type for x in schema.outputs] == ["MASK"]
    assert [x.is_output_list for x in schema.outputs] == [False]
    assert all(x.tooltip for x in schema.inputs + schema.outputs)
    assert schema.description and "待用户手动验收" not in schema.description
    # 不存在旧来源映射：迁移清单 58 行不含该 ID
    manifest_ids = {row["new_id"] for row in MANIFEST}
    assert "MediaToolkit_PhotoshopObjectSelection" not in manifest_ids
    assert set(actual) - manifest_ids == set(NATIVE_ADDITIONS)
    info = cls.GET_NODE_INFO_V1()
    assert info["name"] == schema.node_id


def test_resize_image_for_gemini_registration_contract():
    """add-gemini-image-resize：原生新增节点注册契约（GR-01 + 注册增量场景）。"""
    actual = {c.define_schema().node_id: c for c in NODE_CLASSES}
    assert len(actual) == EXPECTED_TOTAL
    assert "MediaToolkit_ResizeImageForGemini" in actual
    occurrences = [c for c in NODE_CLASSES if c.__name__ == "ResizeImageForGemini"]
    assert len(occurrences) == 1

    cls = actual["MediaToolkit_ResizeImageForGemini"]
    assert cls.__name__ == "ResizeImageForGemini"
    assert cls.__module__ == "mediatoolkit.nodes.image.resize_image_for_gemini"
    schema = cls.define_schema()
    assert schema.node_id == "MediaToolkit_ResizeImageForGemini"
    assert schema.display_name == "Gemini 图像尺寸适配"
    assert schema.category == "MediaToolkit/图像"
    assert schema.is_output_node is False
    assert schema.is_input_list is False
    assert schema.not_idempotent is False
    assert schema.hidden == []
    assert "fingerprint_inputs" not in cls.__dict__
    assert [x.id for x in schema.inputs] == ["preset_size", "fit", "pad_color", "image", "mask"]
    assert [x.get_io_type() for x in schema.inputs] == ["COMBO", "COMBO", "STRING", "IMAGE", "MASK"]
    assert [x.optional for x in schema.inputs] == [False, False, False, True, True]
    assert [x.id for x in schema.outputs] == ["image", "mask", "native_image", "native_mask"]
    assert [x.io_type for x in schema.outputs] == ["IMAGE", "MASK", "IMAGE", "MASK"]
    assert [x.is_output_list for x in schema.outputs] == [False, False, False, False]
    assert all(x.tooltip for x in schema.inputs + schema.outputs)
    manifest_ids = {row["new_id"] for row in MANIFEST}
    assert "MediaToolkit_ResizeImageForGemini" not in manifest_ids
    assert set(actual) - manifest_ids == set(NATIVE_ADDITIONS)
    info = cls.GET_NODE_INFO_V1()
    assert info["name"] == schema.node_id


def test_gemini_aspect_ratio_connects_to_api_combo():
    from comfy_execution.validation import validate_node_input
    from mediatoolkit.core.api_protocols import GEMINI_RATIOS
    from mediatoolkit.nodes.image.generate_image_by_api import GenerateImageByAPI

    actual = {cls.define_schema().node_id: cls for cls in NODE_CLASSES}
    node = actual["MediaToolkit_MatchGeminiAspectRatio"]
    assert issubclass(node, io.ComfyNode)
    schema = node.define_schema()
    assert schema.display_name == "Gemini 画面比例匹配"
    assert schema.category == "MediaToolkit/图像"
    assert schema.is_input_list and not schema.is_output_node
    image, mask, resolution = schema.inputs
    assert (image.id, image.io_type, image.optional) == ("image", "IMAGE", False)
    assert (mask.id, mask.io_type, mask.optional) == ("mask", "MASK", True)
    assert (resolution.id, resolution.io_type, resolution.optional) == ("resolution", "COMBO", True)
    assert resolution.options == ["1K", "2K", "4K", "8K"] and resolution.default == "2K"
    ratio, width, height = schema.outputs
    assert (ratio.id, ratio.io_type, ratio.is_output_list) == ("aspect_ratio", "COMBO", False)
    assert (width.id, height.id) == ("target_width", "target_height")
    assert not width.is_output_list and not height.is_output_list
    assert ratio.options == [item for item in GEMINI_RATIOS if item != "auto"]
    assert len(ratio.options) == 14
    assert schema.description and all(field.tooltip for field in schema.inputs + schema.outputs)

    info = node.GET_NODE_INFO_V1()
    assert list(info["input"]["required"]) == ["image"]
    assert set(info["input"]["optional"]) == {"mask", "resolution"}
    source, width_type, height_type = info["output"]
    assert width_type == height_type == "INT"
    assert validate_node_input(width_type, "INT")
    target = GenerateImageByAPI.GET_NODE_INFO_V1()["input"]["required"]["aspect_ratio"][0]
    assert source == target == "COMBO"
    assert validate_node_input(source, target)
    assert not validate_node_input("STRING", target)
