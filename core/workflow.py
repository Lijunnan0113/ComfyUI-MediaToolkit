import gc
import logging
import time

import torch

try:
    from comfy import model_management
except ImportError:  # 无宿主环境（独立加载/离线工具）不阻断导入；执行期惰性补导入，缺失即明确失败
    model_management = None

logger = logging.getLogger(__name__)

# 等待期间的取消检查间隔上限（秒）；§4 契约"取消检查间隔不超过 0.1 秒"（审查 L6 具名化）。
POLL_SLICE_SECONDS = 0.1


def _interrupt_check():
    global model_management
    if model_management is None:
        from comfy import model_management as _model_management

        model_management = _model_management
    model_management.throw_exception_if_processing_interrupted()


def wait_after_memory_cleanup(delay_seconds):
    _interrupt_check()
    try:
        gc.collect(2)
    except Exception as error:
        logger.warning("Python内存回收失败，继续等待: %s", error)
    try:
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
            torch.cuda.ipc_collect()
    except Exception as error:
        logger.warning("CUDA缓存清理失败，继续等待: %s", error)

    deadline = time.monotonic() + delay_seconds
    while True:
        _interrupt_check()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(POLL_SLICE_SECONDS, remaining))
    _interrupt_check()
