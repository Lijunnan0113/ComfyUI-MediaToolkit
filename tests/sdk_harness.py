import importlib.util
import sys
import tempfile
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SDK_ROOT = ROOT / ".agents" / "sdk-reference"
# 固定路径会跨进程残留测试文件并污染导出的文件选项；每进程独立宿主目录。
HOST_ROOT = Path(tempfile.mkdtemp(prefix="mediatoolkit-sdk-test-host-"))


def install_sdk():
    for folder in ("input", "output", "temp", "models"):
        (HOST_ROOT / folder).mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(SDK_ROOT))
    comfy = types.ModuleType("comfy")
    comfy.__path__ = []
    sys.modules["comfy"] = comfy
    for name in ("utils", "audio", "model_management", "cli_args"):
        module = types.ModuleType("comfy." + name)
        sys.modules[module.__name__] = module
        setattr(comfy, name, module)
    comfy.cli_args.args = types.SimpleNamespace(preview_size=512, disable_metadata=False)
    comfy.model_management.throw_exception_if_processing_interrupted = lambda: None
    paths = types.ModuleType("folder_paths")
    for folder in ("input", "output", "temp"):
        setattr(paths, "get_" + folder + "_directory", lambda folder=folder: str(HOST_ROOT / folder))
    paths.models_dir = str(HOST_ROOT / "models")
    paths.get_annotated_filepath = lambda name: str(HOST_ROOT / "input" / name)
    paths.exists_annotated_filepath = lambda name: (HOST_ROOT / "input" / name).is_file()
    # 与官方 folder_paths.get_save_image_path 同形（2026-12-13-savepsd-output-path：SavePSD 保存路径
    # 需要该函数存在；官方实现含子目录展开与越界校验，stub 简化为 output 内计数前缀）。
    def _get_save_image_path(filename_prefix, output_dir, image_width=0, image_height=0):
        import os
        import re as _re

        subfolder = os.path.dirname(os.path.normpath(filename_prefix))
        filename = os.path.basename(os.path.normpath(filename_prefix))
        full_output_folder = os.path.join(output_dir, subfolder)
        os.makedirs(full_output_folder, exist_ok=True)
        counter = 0
        for name in os.listdir(full_output_folder):
            match = _re.fullmatch(_re.escape(filename) + r"_(\d{5})_.*", name)
            if match:
                counter = max(counter, int(match.group(1)))
        return full_output_folder, filename, counter + 1, subfolder, filename_prefix

    paths.get_save_image_path = _get_save_image_path
    sys.modules["folder_paths"] = paths
    progress = types.ModuleType("comfy_execution.progress")
    progress.PreviewImageTuple = tuple
    progress.get_progress_state = lambda: types.SimpleNamespace(update_progress=lambda **kwargs: None)
    sys.modules["comfy_execution.progress"] = progress
    spec = importlib.util.spec_from_file_location(
        "mediatoolkit", ROOT / "__init__.py", submodule_search_locations=[str(ROOT)]
    )
    package = importlib.util.module_from_spec(spec)
    sys.modules["mediatoolkit"] = package
    if (ROOT / "extension.py").is_file():
        spec.loader.exec_module(package)
    # Pytest collects the hyphenated plugin directory as a bare __init__ module.
    sys.modules["__init__"] = package
    return package
