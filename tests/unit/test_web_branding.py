import json
import re
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = json.loads((ROOT / "resources/schema_manifest.json").read_text(encoding="utf-8"))

EXPECTED_CATEGORIES = {
    "MediaToolkit/色彩",
    "MediaToolkit/图像",
    "MediaToolkit/掩码",
    "MediaToolkit/流程",
    "MediaToolkit/输入输出",
    "MediaToolkit/分割",
    "MediaToolkit/视频",
    "MediaToolkit/PSD",
}

BRANDING = ROOT / "web/media_toolkit_branding.js"


def test_node_manifest_categories_are_exactly_the_branding_palette_keys():
    categories = {record["category"] for record in MANIFEST}
    assert categories == EXPECTED_CATEGORIES, categories


def test_branding_palette_covers_every_registered_category():
    js = BRANDING.read_text(encoding="utf-8")
    # 提取 JS 对象字面量里带引号的 key，防止过期多余 key 逃过检查
    keys = set(re.findall(r"'(MediaToolkit/[^']+)':", js))
    assert keys == EXPECTED_CATEGORIES, keys


def test_branding_js_passes_node_offline_verification():
    node = shutil.which("node")
    if node is None:
        # 宿主无 node 时跳过浏览器外验证；节点注册不受影响。
        import pytest

        pytest.skip("node 不可用；前端 JS 离线验证跳过")
    subprocess.run([node, "--check", str(BRANDING)], check=True, cwd=ROOT)
    result = subprocess.run([node, str(ROOT / "tests/verify_branding_js.js")], capture_output=True, text=True, cwd=ROOT)
    assert result.returncode == 0, result.stdout + result.stderr


def test_web_directory_is_declared_and_shipped():
    init_text = (ROOT / "__init__.py").read_text(encoding="utf-8")
    assert "WEB_DIRECTORY" in init_text
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert 'web = "web"' in pyproject
    assert BRANDING.is_file()
