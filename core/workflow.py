import gc
import logging
import time

import torch
from comfy import model_management

logger = logging.getLogger(__name__)


def wait_after_memory_cleanup(delay_seconds):
    model_management.throw_exception_if_processing_interrupted()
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
        model_management.throw_exception_if_processing_interrupted()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(0.1, remaining))
    model_management.throw_exception_if_processing_interrupted()
