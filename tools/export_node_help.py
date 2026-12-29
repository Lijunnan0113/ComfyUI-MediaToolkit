import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _escape_markdown_cell(value):
    return str(value).replace("|", r"\|").replace("\n", "<br>")


def export(nodes):
    records = []
    for node in nodes:
        schema = node.define_schema()
        inputs = [dict(field.as_dict(), id=field.id, io_type=field.io_type) for field in schema.inputs]
        outputs = [
            dict(field.as_dict(), id=field.id, io_type=field.io_type, tooltip=field.tooltip) for field in schema.outputs
        ]
        records.append(
            {
                "node_id": schema.node_id,
                "display_name": schema.display_name,
                "description": schema.description,
                "category": schema.category,
                "inputs": inputs,
                "outputs": outputs,
                "is_output_node": schema.is_output_node,
                "is_input_list": schema.is_input_list,
                "not_idempotent": schema.not_idempotent,
                "hidden": [str(h.value) for h in schema.hidden],
            }
        )
        lines = [
            f"# {schema.display_name}",
            "",
            f"`{schema.node_id}` · {schema.category}",
            "",
            schema.description,
            "",
            "以下说明由原生 Schema 生成。",
            "",
            "## 输入",
            "",
            "| 参数 | 类型 | 默认值 | 说明 |",
            "|---|---|---|---|",
        ]
        for field in inputs:
            default = _escape_markdown_cell(field.get("default", "—"))
            text = _escape_markdown_cell(field["tooltip"])
            lines.append(f"| {field['id']} | {field['io_type']} | {default} | {text} |")
        lines += ["", "## 输出", "", "| 槽位 | 端口 | 类型 | 说明 |", "|---|---|---|---|"]
        for index, field in enumerate(outputs):
            lines.append(f"| {index} | {field['id']} | {field['io_type']} | {field['tooltip'].replace('|', '/')} |")
        (ROOT / "docs/nodes" / (schema.node_id + ".md")).write_text("\n".join(lines) + "\n", encoding="utf-8")
    (ROOT / "resources/schema_manifest.json").write_text(
        json.dumps(records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    mapping = json.loads((ROOT / "resources/node_manifest.json").read_text(encoding="utf-8"))
    by_id = {r["node_id"]: r for r in records}
    lines = [
        "# 节点迁移映射",
        "",
        "从 resources/node_manifest.json 与原生 Schema 生成；输出槽位不变，运行时不注册旧 ID。",
        "",
        "| 旧 ID | 新 ID | 显示名 |",
        "|---|---|---|",
    ]
    lines += [f"| {r['old_id']} | {r['new_id']} | {by_id[r['new_id']]['display_name']} |" for r in mapping]
    (ROOT / "docs/节点迁移映射.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    spec = importlib.util.spec_from_file_location("sdk_harness", ROOT / "tests/sdk_harness.py")
    harness = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(harness)
    harness.install_sdk()
    from mediatoolkit.extension import NODE_CLASSES

    export(NODE_CLASSES)
