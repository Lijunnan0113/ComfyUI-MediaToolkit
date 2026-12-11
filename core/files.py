import hashlib
import logging
import re
from pathlib import Path

IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tiff", ".tif")

logger = logging.getLogger(__name__)


def user_folder(value):
    return Path(value.strip().strip('"').strip("'")) if value.strip().strip('"').strip("'") else None


def natural_key(name):
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", name)]


def folder_images(folder):
    """枚举图片文件；目录不可访问按空结果处理（契约），但记录警告（审查 M13，不静默假报成功）。"""
    if folder is None or not folder.is_dir():
        return []
    try:
        candidates = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS]
    except OSError as error:
        logger.warning("图片文件夹不可访问，按无图处理：%s（%s）", folder, error)
        return []
    try:
        return sorted(candidates, key=lambda p: natural_key(p.name))
    except OSError as error:
        logger.warning("图片文件夹排序失败，按无图处理：%s（%s）", folder, error)
        return []


def file_identity(path):
    if not path.is_file():
        return "missing"
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def input_path(name):
    import folder_paths

    root = Path(folder_paths.get_input_directory()).resolve()
    path = Path(folder_paths.get_annotated_filepath(name)).resolve()
    if not path.is_relative_to(root):
        raise ValueError("图片必须位于 ComfyUI input 目录")
    return path
