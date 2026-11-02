import importlib.util
import sys
import tempfile
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SDK_ROOT = ROOT / ".agents" / "sdk-reference"
HOST_ROOT = Path(tempfile.gettempdir()) / "mediatoolkit-sdk-test-host"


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
