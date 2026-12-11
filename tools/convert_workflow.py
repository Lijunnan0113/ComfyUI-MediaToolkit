import argparse
import copy
import hashlib
import importlib.util
import json
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOGGER = logging.getLogger(__name__)
MAPPING = {r["old_id"]: r for r in json.loads((ROOT / "resources/node_manifest.json").read_text(encoding="utf-8"))}
LEGACY = {
    r["old_id"]: r for r in json.loads((ROOT / "tests/fixtures/legacy_contracts.json").read_text(encoding="utf-8"))
}


# 审查 L7：协议模块只加载一次并复用；循环内 _matrix_check 不再重复 exec 整个 core/color.py。
_PROTOCOL_MODULE_NAME = "mediatoolkit_matrix_protocol"


def _load_matrix_protocol():
    if _PROTOCOL_MODULE_NAME in sys.modules:
        return sys.modules[_PROTOCOL_MODULE_NAME]
    spec = importlib.util.spec_from_file_location(
        _PROTOCOL_MODULE_NAME,
        ROOT / "core/color.py",
        # color.py 顶层有包内相对导入（from .tensors …）；先注册模块名，
        # 相对导入才能解析为 mediatoolkit_matrix_protocol.tensors
        submodule_search_locations=[str(ROOT / "core")],
    )
    protocol = importlib.util.module_from_spec(spec)
    sys.modules[_PROTOCOL_MODULE_NAME] = protocol
    spec.loader.exec_module(protocol)
    return protocol


def _matrix_check(values):
    for name, kind in (("correction_matrix", "color_correction"), ("white_balance_matrix", "white_balance")):
        value = values.get(name)
        if value and isinstance(value, str):
            _load_matrix_protocol().parse_matrix(value, kind)


def _record_conversion(report, node_id, mapping):
    report["converted"].append(str(node_id))
    if warning := mapping.get("migration_warning"):
        report["warnings"].append(f"节点 {node_id}（{mapping['old_id']}）：{warning}")


def _contains_subgraphs(document):
    if isinstance(document, dict):
        return (
            bool(document.get("subgraphs"))
            or any(k in ("subgraph", "subgraph_id") for k in document)
            or any(_contains_subgraphs(v) for v in document.values())
        )
    return isinstance(document, list) and any(_contains_subgraphs(v) for v in document)


def convert(document):
    if not isinstance(document, dict) or _contains_subgraphs(document):
        raise ValueError("只支持平面UI工作流或API prompt；子图需单独人工迁移")
    result = copy.deepcopy(document)
    report = {"converted": [], "untouched": [], "warnings": []}
    if "nodes" not in result:
        prompt = result.get("prompt", result)
        if not isinstance(prompt, dict) or not all(
            isinstance(n, dict) and "class_type" in n and "inputs" in n for n in prompt.values()
        ):
            raise ValueError("无法识别API prompt格式")
        for node_id, node in prompt.items():
            old = node["class_type"]
            if old not in MAPPING:
                report["untouched"].append(old)
                continue
            values = node["inputs"]
            _matrix_check(values)
            if old == "WhiteBalanceNode":
                if isinstance(values.get("linearize_gamma"), list):
                    raise ValueError("linearize_gamma有外部连线，需人工移除后转换")
                values.pop("linearize_gamma", None)
            node["class_type"] = MAPPING[old]["new_id"]
            _record_conversion(report, node_id, MAPPING[old])
    else:
        if result.get("version") not in (0.4, 1, 1.0, "0.4", "1.0"):
            raise ValueError("未验证的UI workflow版本；仅支持0.4与1.0平面格式")
        if not isinstance(result["nodes"], list):
            raise ValueError("nodes必须是列表")
        schemas = {
            r["node_id"]: r for r in json.loads((ROOT / "resources/schema_manifest.json").read_text(encoding="utf-8"))
        }
        for node in result["nodes"]:
            old = node.get("type")
            if old not in MAPPING:
                report["untouched"].append(old)
                continue
            for slot in node.get("inputs", []):
                widget = slot.get("widget")
                if isinstance(widget, dict) and widget.get("name") != slot.get("name"):
                    raise ValueError(f"{old}的输入名称与控件名称不一致，不能猜测转换")
            widgets = node.get("widgets_values", [])
            ids = LEGACY[old]["old_widget_ids"]
            if not isinstance(widgets, list) or len(widgets) != len(ids):
                raise ValueError(f"{old}的控件位置布局不符；不能猜测转换")
            values = dict(zip(ids, widgets))
            _matrix_check(values)
            if old == "WhiteBalanceNode":
                values.pop("linearize_gamma", None)
                slots = node.get("inputs", [])
                removed = [i for i, s in enumerate(slots) if s.get("name") == "linearize_gamma"]
                if removed:
                    for link in result.get("links", []):
                        if not isinstance(link, list) or len(link) < 6:
                            raise ValueError("仅支持数组形式UI链接")
                        if link[3] == node.get("id") and link[4] in removed:
                            raise ValueError("linearize_gamma有外部连线，需人工移除后转换")
                        if link[3] == node.get("id"):
                            link[4] -= sum(i < link[4] for i in removed)
                    node["inputs"] = [s for i, s in enumerate(slots) if i not in removed]
            new = MAPPING[old]["new_id"]
            fields = schemas[new]["inputs"]
            widget_ids = []
            for field in fields:
                if field["io_type"] in ("INT", "FLOAT", "STRING", "BOOLEAN", "COMBO") and not field.get("forceInput"):
                    widget_ids.append(field["id"])
                    if field.get("control_after_generate"):
                        widget_ids.append(field["id"] + ":control_after_generate")
            if any(name not in values for name in widget_ids):
                raise ValueError("新旧控件布局不匹配，停止转换")
            node["widgets_values"] = [values[name] for name in widget_ids]
            node["type"] = new
            properties = node.get("properties", {})
            if properties.get("Node name for S&R") == old:
                properties["Node name for S&R"] = new
            for key in ("cnr_id", "aux_id"):
                if key in properties:
                    report["warnings"].append(f"节点{node.get('id')}保留来源属性{key}，请手动核实；未伪造Registry归属")
            _record_conversion(report, node.get("id"), MAPPING[old])
    if report["untouched"]:
        report["warnings"].append("未识别或非本包节点已保留；不承诺这些节点兼容")
    return result, report


def convert_file(source, destination):
    if source.resolve() == destination.resolve() or destination.exists():
        raise FileExistsError("只输出新副本，不覆盖源文件或现有目标")
    original = source.read_bytes()
    digest = hashlib.sha256(original).hexdigest()
    converted, report = convert(json.loads(original.decode("utf-8-sig")))
    with destination.open("x", encoding="utf-8") as stream:
        json.dump(converted, stream, ensure_ascii=False, indent=2)
    if hashlib.sha256(source.read_bytes()).hexdigest() != digest:
        raise RuntimeError("源文件在转换期间改变，请复核")
    report["source_sha256"] = digest
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="将可信旧节点工作流转换为新副本；不部署、不解密、不覆盖原文件")
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    report = convert_file(args.source, args.destination)
    LOGGER.info("%s", json.dumps(report, ensure_ascii=False))
