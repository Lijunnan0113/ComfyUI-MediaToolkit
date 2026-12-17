"""NB-01 全包静态依赖检查：核心反向导入、节点模块互相导入与跨节点 execute 调用。

只解析本包运行源码（`__init__.py`、`extension.py`、`nodes/`、`core/`）；测试代码直接
调用节点不受限制。仅约束可静态判定的依赖关系：不设文件/函数行数限制，不禁止 core
使用宿主 SDK、宿主路径、中断接口或读取传入类 Schema。
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PACKAGE_PREFIX = "mediatoolkit"


def _package_files(root: Path) -> list[Path]:
    candidates = [root / "__init__.py", root / "extension.py"]
    candidates += sorted((root / "nodes").rglob("*.py"))
    candidates += sorted((root / "core").rglob("*.py"))
    return [path for path in candidates if path.is_file()]


def _module_name(path: Path, root: Path) -> tuple[str, bool]:
    parts = list(path.relative_to(root).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
        return ".".join(parts), True
    return ".".join(parts), False


def _strip_package_prefix(name: str) -> str:
    if name == PACKAGE_PREFIX:
        return ""
    if name.startswith(PACKAGE_PREFIX + "."):
        return name[len(PACKAGE_PREFIX) + 1 :]
    return name


def _resolve_from_import(current: str, is_package: bool, node: ast.ImportFrom) -> str:
    if node.level == 0:
        return _strip_package_prefix(node.module or "")
    parts = current.split(".") if current else []
    package_parts = parts if is_package else parts[:-1]
    drop = node.level - 1
    base = package_parts[: len(package_parts) - drop] if drop <= len(package_parts) else []
    if node.module:
        base = base + node.module.split(".")
    return ".".join(base)


def _is_node_module(name: str) -> bool:
    return name == "nodes" or name.startswith("nodes.")


def _is_extension(name: str) -> bool:
    return name == "extension" or name.startswith("extension.")


class _DependencyScanner:
    """解析 AST 并报告三类违规：reverse_import、node_module_import、cross_node_execute。"""

    def __init__(self, root: Path):
        self.root = root
        self.violations: list[dict] = []
        self.trees: dict[Path, ast.Module] = {}
        self.node_classes_by_module: dict[str, set[str]] = {}
        self.node_class_owner: dict[str, str] = {}

    def _add(self, kind: str, path: str, line: int, target: str) -> None:
        self.violations.append({"kind": kind, "file": path, "line": line, "target": target})

    def _parse(self) -> None:
        for path in _package_files(self.root):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            self.trees[path] = tree
            module, _ = _module_name(path, self.root)
            if not _is_node_module(module):
                continue
            for item in tree.body:
                if not isinstance(item, ast.ClassDef):
                    continue
                is_node = any(
                    isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) and child.name == "define_schema"
                    for child in item.body
                )
                if is_node:
                    self.node_classes_by_module.setdefault(module, set()).add(item.name)
                    self.node_class_owner[item.name] = module

    def _collect_bindings(self, tree: ast.Module, module: str, is_package: bool, rel: str) -> dict[str, str]:
        bindings: dict[str, str] = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                target = _resolve_from_import(module, is_package, node)
                for alias in node.names:
                    if alias.name == "*":
                        continue
                    bindings[alias.asname or alias.name] = alias.name
                    self._check_import_target(module, rel, node.lineno, target, alias.name)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    target = _strip_package_prefix(alias.name)
                    self._check_import_target(module, rel, node.lineno, target, None)
        return bindings

    def _check_import_target(self, module: str, rel: str, line: int, target: str, symbol: str | None) -> None:
        # `from .. import nodes` / `from mediatoolkit import nodes`：目标为空时别名本身是包根模块名
        full = f"{target}.{symbol}" if symbol and target else (symbol or target)
        if module.startswith("core") and (_is_node_module(full) or _is_extension(full)):
            self._add("reverse_import", rel, line, full)
        elif _is_node_module(module):
            if _is_extension(full):
                self._add("reverse_import", rel, line, full)
            elif _is_node_module(full) and full != module:
                self._add("node_module_import", rel, line, full)

    def _check_call(
        self, call: ast.Call, module: str, rel: str, bindings: dict[str, str], enclosing_class: str | None
    ) -> None:
        func = call.func
        if not (isinstance(func, ast.Attribute) and func.attr == "execute"):
            return
        base = func.value
        target_class: str | None = None
        if isinstance(base, ast.Name):
            name = base.id
            if name in bindings:
                if bindings[name] in self.node_class_owner:
                    target_class = bindings[name]
            elif name in self.node_class_owner:
                target_class = name
        elif isinstance(base, ast.Attribute) and base.attr in self.node_class_owner:
            target_class = base.attr
        if target_class is None:
            return
        owner = self.node_class_owner[target_class]
        if owner == module and target_class == enclosing_class:
            return
        self._add("cross_node_execute", rel, call.lineno, target_class)

    def _walk(self, node: ast.AST, module: str, rel: str, bindings: dict[str, str], enclosing: str | None) -> None:
        if isinstance(node, ast.ClassDef):
            for child in node.body:
                self._walk(child, module, rel, bindings, node.name)
            return
        if isinstance(node, ast.Call):
            self._check_call(node, module, rel, bindings, enclosing)
        for child in ast.iter_child_nodes(node):
            self._walk(child, module, rel, bindings, enclosing)

    def scan(self) -> list[dict]:
        self._parse()
        for path, tree in self.trees.items():
            module, is_package = _module_name(path, self.root)
            rel = path.relative_to(self.root).as_posix()
            bindings = self._collect_bindings(tree, module, is_package, rel)
            self._walk(tree, module, rel, bindings, None)
        return self.violations


def scan_package(root: Path) -> list[dict]:
    return _DependencyScanner(root).scan()


def _write(root: Path, relative: str, content: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


NODE_A = """
def _private_helper():
    return 1

class NodeA:
    @classmethod
    def define_schema(cls):
        return None

    @classmethod
    def execute(cls):
        return _private_helper()
"""

CORE_HELPERS = """
import folder_paths
from comfy_api.latest import io

def shared():
    return 1

class Ordinary:
    def execute(self):
        return 2
"""


def test_detects_reverse_and_cross_node_violations_with_line_and_target(tmp_path):
    _write(tmp_path, "nodes/node_a.py", NODE_A)
    _write(tmp_path, "nodes/node_b.py", """
from . import node_a
from .node_a import NodeA as Alias

class NodeB:
    @classmethod
    def define_schema(cls):
        return None

    @classmethod
    def execute(cls):
        Alias.execute()
        node_a.NodeA.execute()
        from .node_a import NodeA as Inline
        Inline.execute()
""")
    _write(tmp_path, "core/bad.py", """
from ..nodes.node_a import NodeA
from ..extension import NODE_CLASSES

def later():
    from ..nodes.node_b import NodeB as Inline
""")
    _write(tmp_path, "extension.py", "from .nodes.node_a import NodeA\nNODE_CLASSES = (NodeA,)\n")
    _write(tmp_path, "__init__.py", "")

    violations = scan_package(tmp_path)
    by_kind: dict[str, list[dict]] = {}
    for item in violations:
        by_kind.setdefault(item["kind"], []).append(item)

    reverse = by_kind.get("reverse_import", [])
    assert {item["file"] for item in reverse} == {"core/bad.py"}
    assert any(item["line"] == 2 and "nodes.node_a" in item["target"] for item in reverse)
    assert any(item["line"] == 3 and "extension" in item["target"] for item in reverse)
    assert any(item["line"] == 6 and "nodes.node_b" in item["target"] for item in reverse)

    node_imports = by_kind.get("node_module_import", [])
    assert any(
        item["file"] == "nodes/node_b.py" and item["line"] == 2 and "node_a" in item["target"]
        for item in node_imports
    )

    calls = [item for item in by_kind.get("cross_node_execute", []) if item["file"] == "nodes/node_b.py"]
    assert sorted(item["line"] for item in calls) == [12, 13, 15]
    assert all(item["target"] == "NodeA" for item in calls)


def test_detects_package_root_import_forms(tmp_path):
    _write(tmp_path, "nodes/node_a.py", NODE_A)
    _write(tmp_path, "extension.py", "NODE_CLASSES = ()\n")
    _write(tmp_path, "__init__.py", "")
    _write(tmp_path, "core/bad_root.py", """
from .. import nodes
from .. import extension as ext
from mediatoolkit import nodes
from mediatoolkit import extension as mt_ext
""")
    violations = scan_package(tmp_path)
    reverse = [item for item in violations if item["kind"] == "reverse_import"]
    assert {item["file"] for item in reverse} == {"core/bad_root.py"}
    assert sorted(item["line"] for item in reverse) == [2, 3, 4, 5]
    assert sum("nodes" in item["target"] for item in reverse) == 2
    assert sum("extension" in item["target"] for item in reverse) == 2


def test_allows_legitimate_host_adapters_and_document_scope(tmp_path):
    _write(tmp_path, "nodes/node_a.py", NODE_A)
    _write(tmp_path, "core/helpers.py", CORE_HELPERS)
    _write(tmp_path, "nodes/node_c.py", """
from ..core.helpers import shared, Ordinary

class NodeC:
    @classmethod
    def define_schema(cls):
        return None

    @classmethod
    def execute(cls):
        helper = Ordinary()
        return shared() + helper.execute()
""")
    _write(tmp_path, "extension.py", "from .nodes.node_a import NodeA\nfrom .nodes.node_c import NodeC\nNODE_CLASSES = (NodeA, NodeC)\n")
    _write(tmp_path, "__init__.py", "")
    _write(tmp_path, "core/host_adapter.py", "import folder_paths\nfrom comfy_api.latest import io\n")
    _write(tmp_path, "nodes/node_d.py", "from .. import core\n")

    assert scan_package(tmp_path) == []


def test_repository_package_has_no_dependency_violations():
    assert scan_package(ROOT) == []
