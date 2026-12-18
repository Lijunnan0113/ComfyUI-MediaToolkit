"""Photoshop 对象选择：原图框坐标到 ps-select BBox 的纯转换与 PNG 掩码交接。"""

import logging
import shutil
import stat
import sys
import tempfile
from pathlib import Path

import numpy as np
import torch
from PIL import Image

from .tensors import require_normalized_tensor

logger = logging.getLogger(__name__)
TOOL_MODE_PROFILE = Path(__file__).resolve().parents[1] / "tool-mode.json"


def _to_python_int(value: object, label: str) -> int:
    is_numpy_integer = isinstance(value, np.integer) and value.dtype.kind in ("i", "u")
    if isinstance(value, (bool, np.bool_)) or not (isinstance(value, int) or is_numpy_integer):
        raise ValueError(f"{label} 必须是 Python int 或 NumPy 整数（不接受布尔、浮点数或字符串），实际为 {type(value).__name__}。")
    return int(value)


def crop_box_to_bbox(crop_box: list | tuple, width: int, height: int) -> tuple[int, int, int, int]:
    """把原图坐标 [x1, y1, x2, y2] 转为 (left, top, width, height)。

    区间为 [x1, x2) × [y1, y2)，不做扩框、裁剪或端点补偿。原库数值校验不接受
    NumPy 整数，且无符号整数逆序相减会回绕，因此先统一转为 Python int 再检查
    范围并计算差值（PS-02，设计 §2）。
    """
    if not isinstance(crop_box, (list, tuple)):
        raise ValueError(
            f"crop_box 必须是包含四个坐标 [x1, y1, x2, y2] 的 list 或 tuple，实际为 {type(crop_box).__name__}。"
        )
    if len(crop_box) != 4:
        raise ValueError(f"crop_box 必须恰好包含 4 个坐标 [x1, y1, x2, y2]，实际长度为 {len(crop_box)}。")
    coordinates = [_to_python_int(value, f"crop_box[{index}]") for index, value in enumerate(crop_box)]
    x1, y1, x2, y2 = coordinates
    image_width = _to_python_int(width, "width")
    image_height = _to_python_int(height, "height")
    if not 0 <= x1 < x2 <= image_width:
        raise ValueError(
            f"crop_box 横向范围非法：要求 0 <= x1 < x2 <= width，width={image_width}，实际 x1={x1}、x2={x2}。"
        )
    if not 0 <= y1 < y2 <= image_height:
        raise ValueError(
            f"crop_box 纵向范围非法：要求 0 <= y1 < y2 <= height，height={image_height}，实际 y1={y1}、y2={y2}。"
        )
    return (x1, y1, x2 - x1, y2 - y1)


def _load_ps_select():
    """执行期检查平台并惰性导入专机安装的 ps-select 0.1.3（PS-03）。

    缺少依赖不阻止模块导入；仅在 64 位 Windows 且原包可用时返回模块。
    """
    if sys.platform != "win32" or sys.maxsize <= 2**32:
        raise ValueError("Photoshop 对象选择仅在 64 位 Windows 宿主上可用，当前平台不支持实际执行。")
    try:
        import ps_select
    except ImportError as error:
        raise ValueError(f"未安装 ps-select 0.1.3，无法执行 Photoshop 对象选择：{error}") from error
    return ps_select


def _tool_mode_options():
    """仅文件缺失时使用原库默认模式。校准内容和安装信息由 ps-select 校验。"""
    try:
        info = TOOL_MODE_PROFILE.stat()
    except FileNotFoundError:
        return {}
    except OSError as error:
        raise ValueError(f"无法访问 Photoshop 校准文件 {TOOL_MODE_PROFILE}：{error}") from error
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(f"Photoshop 校准路径必须是普通文件：{TOOL_MODE_PROFILE}")
    return {"tool_mode_profile": TOOL_MODE_PROFILE}


def _read_mask_tensor(mask_path, image_width, image_height, work_dir):
    """解码本次返回的原尺寸 PNG 为 [1,H,W] CPU float32；非法掩码直接失败并保留现场。"""
    with Image.open(mask_path) as mask_image:
        if mask_image.format != "PNG":
            raise ValueError(f"ps-select 返回的掩码不是 PNG 格式：{mask_path}，工作目录已保留：{work_dir}")
        if mask_image.size != (image_width, image_height):
            raise ValueError(
                f"ps-select 掩码尺寸 {mask_image.size} 与原图 {(image_width, image_height)} 不一致，"
                f"工作目录已保留：{work_dir}"
            )
        # 原库输出等通道黑白 RGB；灰度强度就地除以 255，保留软边缘与框外像素（PS-04），
        # 避免再复制一份全尺寸 float32（6570×4380 约省百余 MiB 峰值）。
        mask_array = np.asarray(mask_image.convert("L"), dtype=np.float32)
        mask_array /= 255.0
    return torch.from_numpy(mask_array).unsqueeze(0)


def _write_input_png(image, input_path):
    """整图 float32 ×255 截断为 uint8 写 RGB PNG；量化截断（0.5→127），不改输入张量。"""
    pixels = image[0].detach().to(device="cpu", dtype=torch.float32).mul(255.0).to(torch.uint8).numpy()
    with Image.fromarray(pixels, mode="RGB") as input_image:
        input_image.save(input_path, format="PNG")


def _try_cleanup_own_dir(work_dir):
    """删除本次新建的独立工作目录；失败只告警并记录位置，不抛出清理异常。

    仅用于把工作区交给原库之前的准备步骤失败回滚，以及正常成功后的收尾清理。
    """
    try:
        shutil.rmtree(work_dir)
    except OSError as error:
        logger.warning("清理本次工作目录失败，目录已保留：%s；原因：%s", work_dir, error)


def _raise_with_work_dir_note(error, work_dir):
    """给异常附注本次工作目录后原样重抛；不包装、不丢失原始 traceback。"""
    error.add_note(f"本次工作目录已保留：{work_dir}")
    raise error


def select_photoshop_mask(image, crop_box, *, temp_root, check_interrupt):
    """按原图坐标框调用 ps-select 一次，回读全尺寸软掩码（PS-02～05）。

    image 为已解开宿主包装的单帧 [1,H,W,3] 浮点 RGB 张量；量化按 ×255 截断
    （0.5→127），不裁剪不缩放原图。仅接受 result.ok 且本次 mask_path 可解码的
    原尺寸 PNG。清理边界：把工作区交给原库之前的准备步骤失败时清理本次目录；
    一旦进入 select_by_bbox，失败、取消或状态不确定一律保留现场与原库诊断，
    不自动重试、不删除原库锁或运行目录（PS-03～05，设计 §3）。
    """
    require_normalized_tensor(image, "图像", (4,))
    if image.shape[0] != 1:
        raise ValueError(f"图像必须为单帧 [1,H,W,3]，实际批量为 {image.shape[0]}。")
    if image.shape[3] != 3:
        raise ValueError(f"图像必须为 RGB 三通道 [1,H,W,3]，实际通道数为 {image.shape[3]}。")
    image_height, image_width = int(image.shape[1]), int(image.shape[2])
    left, top, box_width, box_height = crop_box_to_bbox(crop_box, image_width, image_height)
    check_interrupt()
    ps_select = _load_ps_select()
    tool_options = _tool_mode_options()
    work_dir = Path(tempfile.mkdtemp(prefix="mediatoolkit-ps-", dir=str(temp_root)))
    try:
        # 以下准备步骤尚未把工作区交给原库：任一失败均回滚本次新建目录（设计 §3.6）。
        # 写入完成并关闭句柄后函数即返回，临时 uint8 像素数组随私有函数作用域释放
        # （6570×4380 约 82 MiB），不保留到原库调用期间。
        _write_input_png(image, work_dir / "input.png")
        check_interrupt()
        bbox = ps_select.BBox(left=left, top=top, width=box_width, height=box_height)
    except BaseException:
        # BaseException：宿主中断（如 KeyboardInterrupt/自定义 BaseException）也必须先
        # 清理再原样传播；清理异常只告警，不覆盖原始异常（PS-05）。
        _try_cleanup_own_dir(work_dir)
        raise
    # —— 唯一调用点：自此工作区归原库语义所有，失败或不确定时保留现场 ——
    try:
        result = ps_select.select_by_bbox(
            image_path=work_dir / "input.png",
            bbox=bbox,
            output_dir=work_dir,
            export_mask=True,
            close_document=True,
            **tool_options,
        )
    except BaseException as error:
        _raise_with_work_dir_note(error, work_dir)
    try:
        check_interrupt()
    except BaseException:
        # 宿主在同步调用期间请求取消：中断原样优先传播，不交付、不读取 Mask、不清理。
        # 固定 SDK 的 execution.py 对宿主中断走单独处理路径，可能跳过普通异常格式化，
        # 因此用标准日志保留可追溯证据：工作目录、原库诊断字段与 Worker 提示（PS-05）。
        logger.warning(
            "宿主在 ps-select 同步调用期间请求取消，本次工作目录已保留：%s；"
            "stage=%s；error_code=%s；run_directory=%s；pending_cleanup=%s%s",
            work_dir,
            getattr(result, "stage", None),
            getattr(result, "error_code", None),
            getattr(result, "run_directory", None),
            getattr(result, "pending_cleanup", False),
            "（后台 Worker 可能仍在运行：不要重复提交，等确认原任务结束后再重排队。）"
            if getattr(result, "pending_cleanup", False)
            else "",
        )
        raise
    if not result.ok:
        # 原库通过 SelectionResult 报告业务失败：保留其真实诊断字段，不翻译错误码，
        # 不扫描旧文件，不重试（PS-04）。TIMEOUT 且 pending_cleanup 表示后台 Worker
        # 可能仍在 Photoshop COM 调用中，仅如实传播该状态。
        stage = getattr(result, "stage", None)
        code = getattr(result, "error_code", None)
        diagnostics = [
            "Photoshop 对象选择失败。",
            f"阶段：{stage}",
            f"错误码：{code}",
            f"原因：{getattr(result, 'error', None)}",
        ]
        if code in ("TOOL_MODE_UNCONFIRMED", "INVALID_MODE_PROFILE"):
            if tool_options:
                diagnostics.append(f"请检查本机校准文件 {TOOL_MODE_PROFILE}，更换 Photoshop 版本或安装目录后需重新校准。")
            else:
                diagnostics.append(f"请用 ps-select calibrate 在本机校准，将生成的文件放到 {TOOL_MODE_PROFILE}。")
        elif tool_options and code == "OPERATION_FAILED" and stage == "preparing-desktop":
            # 原库在准备桌面时读取 JSON，解析失败与其他准备错误共用此错误码。
            diagnostics.append(f"若原因为文件读取或 JSON 解析失败，请检查本机校准文件 {TOOL_MODE_PROFILE}。")
        if getattr(result, "pending_cleanup", False):
            diagnostics.append("后台 Worker 可能仍在运行：不要重复提交，等确认原任务结束后再重排队。")
        run_directory = getattr(result, "run_directory", None)
        if run_directory:
            diagnostics.append(f"诊断目录：{run_directory}")
        cleanup_errors = getattr(result, "cleanup_errors", [])
        if cleanup_errors:
            diagnostics.append(f"原库清理诊断：{cleanup_errors}")
        diagnostics.append(f"本次工作目录已保留：{work_dir}")
        raise ValueError("\n".join(diagnostics))
    mask_path = getattr(result, "mask_path", None)
    if not mask_path:
        raise ValueError(
            f"ps-select 成功但未返回掩码路径，工作目录已保留：{work_dir}，"
            f"原库清理诊断：{getattr(result, 'cleanup_errors', [])}"
        )
    try:
        mask = _read_mask_tensor(mask_path, image_width, image_height, work_dir)
    except Exception as error:
        _raise_with_work_dir_note(error, work_dir)
    pending_cleanup = getattr(result, "pending_cleanup", False)
    cleanup_errors = getattr(result, "cleanup_errors", [])
    if pending_cleanup or cleanup_errors:
        # 原库成功但报告待清理或清理异常：保留现场供人工核查，不因诊断再次调用。
        logger.warning(
            "ps-select 报告待清理状态或清理诊断，本次工作目录已保留：%s；pending_cleanup=%s；清理诊断：%s",
            work_dir,
            pending_cleanup,
            cleanup_errors,
        )
        return mask
    _try_cleanup_own_dir(work_dir)
    return mask
