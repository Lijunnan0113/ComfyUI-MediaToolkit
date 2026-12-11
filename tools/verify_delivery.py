import argparse
import hashlib
import json
import logging
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "resources/delivery_manifest.json"
LOGGER = logging.getLogger(__name__)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def create_manifest():
    paths = [
        ROOT / name
        for name in (
            "__init__.py",
            "extension.py",
            "README.md",
            "AGENTS.md",
            "重构方案.md",
            "pyproject.toml",
            "requirements.txt",
        )
    ]
    for folder, pattern in (
        ("nodes", "*.py"),
        ("core", "*.py"),
        ("tools", "*.py"),
        ("docs", "*.md"),
        ("web", "*.js"),
        ("resources", "*"),
    ):
        paths.extend(path for path in (ROOT / folder).rglob(pattern) if path.is_file() and path != MANIFEST)
    records = [{"path": path.relative_to(ROOT).as_posix(), "sha256": digest(path)} for path in sorted(set(paths))]
    MANIFEST.write_text(json.dumps(records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return len(records)


def verify_manifest():
    records = json.loads(MANIFEST.read_text(encoding="utf-8"))
    for record in records:
        path = (ROOT / record["path"]).resolve()
        if not path.is_relative_to(ROOT.resolve()) or not path.is_file() or digest(path) != record["sha256"]:
            raise ValueError(f"交付校验不匹配：{record['path']}")
    return len(records)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="核验交付源、资源与说明；不访问ComfyUI或运行节点")
    parser.add_argument("--create", action="store_true", help="维护者在完成验证后更新派生校验清单")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    count = create_manifest() if args.create else verify_manifest()
    LOGGER.info("交付校验通过：%s个文件", count)
