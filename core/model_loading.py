import hashlib
import importlib.util
import json
import logging
import sys
import threading
import types
from pathlib import Path

logger = logging.getLogger(__name__)


class ModelCache:
    def __init__(self):
        self._models = {}
        self._lock = threading.RLock()

    def get(self, key, loader):
        with self._lock:
            if key not in self._models:
                self._models[key] = loader()
            return self._models[key]


_model_cache = ModelCache()


def file_digest(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


# 审查 M8：按 (路径, size, st_mtime_ns) 缓存文件 SHA-256；stat 未变复用上次哈希，
# stat 变化（含同路径权重替换）重新全量校验。语义与"替换即失效"一致。
_digest_cache = {}
_digest_cache_lock = threading.Lock()


def file_digest_cached(path):
    path = Path(path)
    stat = path.stat()
    key = (str(path.resolve()), stat.st_size, stat.st_mtime_ns)
    with _digest_cache_lock:
        cached = _digest_cache.get(key)
    if cached is not None:
        return cached
    digest = file_digest(path)
    with _digest_cache_lock:
        _digest_cache[key] = digest
    return digest


def architecture_identity(directory, weights):
    directory = Path(directory)
    weights = Path(weights)
    required = ("BiRefNet_config.py", "birefnet.py", "manifest.json")
    missing = [name for name in required if not (directory / name).is_file()]
    if missing:
        raise FileNotFoundError(
            "BiRefNet 配套 RMBG-2.0 架构资源未齐备：缺少 "
            + "、".join(missing)
            + f"。请按模型安装说明放入 {directory}；不会下载或改用其他框架。"
        )
    if not weights.is_file():
        raise FileNotFoundError(f"BiRefNet 权重文件不存在：{weights}")
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    if not all(manifest.get(field) for field in ("source", "revision", "license", "files", "weights_sha256")):
        raise ValueError("BiRefNet manifest.json 须记录 source、revision、license、files 和 weights_sha256。")
    identities = []
    for relative_name, expected_hash in sorted(manifest["files"].items()):
        code_path = (directory / relative_name).resolve()
        if not code_path.is_relative_to(directory.resolve()) or not code_path.is_file():
            raise ValueError(f"BiRefNet 架构清单文件不存在或越界：{relative_name}")
        actual_hash = file_digest_cached(code_path)
        if actual_hash != expected_hash:
            raise ValueError(f"BiRefNet 架构校验不匹配：{relative_name}")
        identities.append((relative_name, actual_hash))
    declared = dict(identities)
    if any(name not in declared for name in required[:2]):
        raise ValueError("BiRefNet 架构清单必须包含 BiRefNet_config.py 和 birefnet.py。")
    code_files = {str(path.relative_to(directory)).replace("\\", "/") for path in directory.rglob("*.py")}
    if code_files != set(declared):
        raise ValueError("BiRefNet 架构所有 Python 文件必须在清单中逐项记录，不能含未审来源的辅助代码。")
    weight_hash = file_digest_cached(weights)
    if weight_hash != manifest["weights_sha256"]:
        raise ValueError("BiRefNet 权重校验不匹配，请检查是否为同一 revision 的配套权重。")
    return (str(directory.resolve()), tuple(identities), weight_hash, manifest["revision"])


def import_architecture(directory, identity):
    package_name = "_mediatoolkit_birefnet_" + hashlib.sha256(repr(identity).encode()).hexdigest()[:16]
    module_name = package_name + ".birefnet"
    if module_name in sys.modules:
        return sys.modules[module_name], sys.modules[package_name + ".BiRefNet_config"]
    package = types.ModuleType(package_name)
    package.__path__ = [str(directory)]
    package.__package__ = package_name
    sys.modules[package_name] = package
    try:
        modules = []
        for name in ("BiRefNet_config", "birefnet"):
            qualified_name = package_name + "." + name
            spec = importlib.util.spec_from_file_location(qualified_name, Path(directory) / (name + ".py"))
            module = importlib.util.module_from_spec(spec)
            sys.modules[qualified_name] = module
            spec.loader.exec_module(module)
            modules.append(module)
    except Exception:
        for name in tuple(sys.modules):
            if name == package_name or name.startswith(package_name + "."):
                del sys.modules[name]
        raise
    return modules[1], modules[0]


def load_birefnet():
    import folder_paths
    import torch

    model_directory = Path(folder_paths.models_dir) / "MediaToolkit" / "BiRefNet"
    architecture_directory = model_directory / "architecture"
    weights = model_directory / "birefnet.safetensors"
    identity = architecture_identity(architecture_directory, weights)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    precision = "float16" if device == "cuda" else "float32"
    key = (*identity, device, precision)

    def load():
        from safetensors.torch import load_file

        architecture, configuration = import_architecture(architecture_directory, identity)
        model = architecture.BiRefNet(bb_pretrained=False, config=configuration.BiRefNetConfig())
        incompatible = model.load_state_dict(load_file(str(weights)), strict=False)
        logger.info(
            "BiRefNet 权重键检查：missing=%s，unexpected=%s", incompatible.missing_keys, incompatible.unexpected_keys
        )
        if incompatible.missing_keys or incompatible.unexpected_keys:
            raise RuntimeError("BiRefNet 架构与权重键不兼容，不能据 strict=False 宣称加载成功。")
        model.to(device)
        model.eval()
        if precision == "float16":
            model.half()
        logger.info("BiRefNet 加载完成：device=%s，precision=%s", device, precision)
        return model, device

    return _model_cache.get(key, load)
