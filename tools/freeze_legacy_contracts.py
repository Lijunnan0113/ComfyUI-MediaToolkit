import argparse
import ast
import json
import logging
import os
from pathlib import Path
from types import SimpleNamespace

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
LOGGER = logging.getLogger(__name__)
# 旧源码顶层依赖的宿主模块名；仅这些名称缺失时允许跳过常量（审查 M18）。
HOST_DEPENDENCIES = ("folder_paths",)


def freeze(source, manifest_path=None):
    source = source.resolve()
    declarations = json.loads((manifest_path or ROOT / "resources/node_manifest.json").read_text(encoding="utf-8"))
    identifiers = [row["old_id"] for row in declarations]
    if len(set(identifiers)) != len(identifiers):
        raise ValueError("迁移清单包含重复旧节点ID")
    by_source = {}
    for row in declarations:
        path = (source / row["legacy_source"]).resolve()
        if not path.is_relative_to(source) or not path.is_file():
            raise ValueError("旧来源路径须为原目录内的现有文件")
        by_source.setdefault(path, set()).add(row["old_id"])
    records = {}
    for path, selected in by_source.items():
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        env = {
            "np": np,
            "os": os,
            "__file__": str(path),
            "folder_paths": SimpleNamespace(get_input_directory=lambda: str(ROOT / "tests/fixtures")),
        }
        for n in tree.body:
            if isinstance(n, ast.Assign):
                try:
                    exec(
                        compile(
                            ast.fix_missing_locations(ast.Module(body=[n], type_ignores=[])),
                            "<contract-constant>",
                            "exec",
                        ),
                        env,
                    )
                except (NameError, AttributeError) as error:
                    # 审查 M18：仅宿主依赖（folder_paths 等）缺失的属性可跳过并记录；
                    # 其余 NameError/AttributeError 上抛终止冻结，基线完整性可复核。
                    missing_host = isinstance(error, NameError) or (
                        isinstance(error, AttributeError) and isinstance(error.obj, SimpleNamespace)
                    )
                    if not missing_host:
                        raise
                    LOGGER.warning(
                        "跳过旧源码常量（宿主名称缺失 %s: %s），该常量不进入冻结契约：%s",
                        error.__class__.__name__,
                        error,
                        path.name,
                    )
        classes = {n.name: n for n in tree.body if isinstance(n, ast.ClassDef)}
        mapping = next(
            n.value
            for n in tree.body
            if isinstance(n, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == "NODE_CLASS_MAPPINGS" for t in n.targets)
        )
        for key, value in zip(mapping.keys, mapping.values):
            identifier = ast.literal_eval(key)
            if identifier not in selected:
                continue
            if identifier in records:
                raise ValueError("原始源码包含重复迁移节点")
            node = classes[value.id]
            body = [
                n
                for n in node.body
                if isinstance(n, ast.Assign) or isinstance(n, ast.FunctionDef) and n.name == "INPUT_TYPES"
            ]
            subset = ast.Module(
                body=[ast.ClassDef(name=node.name, bases=[], keywords=[], body=body, decorator_list=[])],
                type_ignores=[],
            )
            exec(compile(ast.fix_missing_locations(subset), "<frozen-contract>", "exec"), env)
            cls = env[node.name]
            inputs = cls.INPUT_TYPES()
            widgets = []
            for group in ("required", "optional"):
                for name, field in inputs.get(group, {}).items():
                    config = field[1] if len(field) > 1 else {}
                    if isinstance(field[0], list) or field[0] in ("INT", "FLOAT", "STRING", "BOOLEAN"):
                        if not config.get("forceInput", False):
                            widgets.append(name)
                            if config.get("control_after_generate"):
                                widgets.append(name + ":control_after_generate")
            records[identifier] = {
                "old_id": identifier,
                "source": path.relative_to(source).as_posix(),
                "old_class": node.name,
                "inputs": inputs,
                "outputs": cls.RETURN_TYPES,
                "output_names": getattr(cls, "RETURN_NAMES", cls.RETURN_TYPES),
                "output_root": getattr(cls, "OUTPUT_NODE", False),
                "input_list": getattr(cls, "INPUT_IS_LIST", False),
                "output_list": getattr(cls, "OUTPUT_IS_LIST", []),
                "function": cls.FUNCTION,
                "old_widget_ids": widgets,
                "special_methods": [
                    n.name
                    for n in node.body
                    if isinstance(n, ast.FunctionDef)
                    and n.name in ("IS_CHANGED", "VALIDATE_INPUTS", "check_lazy_status")
                ],
            }
    if set(records) != set(identifiers):
        raise ValueError("原始节点与明确迁移清单不一致，停止冻结")
    return [records[identifier] for identifier in identifiers]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="只读冻结可信旧源码的接口契约")
    parser.add_argument("source", type=Path)
    # 2026-12-13-migrate-haigc-psd：第二冻结源支持。--manifest 指定其他清单（默认主清单），
    # --output 指定输出 fixture（默认 legacy_contracts.json）；默认行为不变。
    parser.add_argument("--manifest", type=Path, default=ROOT / "resources/node_manifest.json")
    parser.add_argument("--output", type=Path, default=ROOT / "tests/fixtures/legacy_contracts.json")
    args = parser.parse_args()
    destination = args.output
    if destination.exists():
        raise FileExistsError("冻结契约已存在；不覆盖基线")
    destination.write_text(json.dumps(freeze(args.source, args.manifest), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
