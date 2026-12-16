"""手动离线对照。python -m pytest -q -s tests/integration/benchmark_api_image.py"""

import base64
import gc
import hashlib
import json
import sys
import threading
import tracemalloc
from time import perf_counter

import numpy as np
import torch

from .api_pipeline_support import RecordingTransport
from .test_api_pipeline_a import gemini_ok, run_node


def test_gemini_batch_benchmark(monkeypatch):
    pixels = np.random.default_rng(51).integers(0, 256, (5, 680, 680, 3), dtype=np.uint8)
    images = {"image_1": [torch.from_numpy(pixels).float() / 255]}
    response = gemini_ok()
    original_encode, original_dump = base64.b64encode, json.dumps
    lock = threading.Lock()

    def encode(value, *args, **kwargs):
        with lock:
            counts["base64"] += 1
        return original_encode(value, *args, **kwargs)

    def dump(value, *args, **kwargs):
        if isinstance(value, dict) and "contents" in value:
            with lock:
                counts["json"] += 1
        return original_dump(value, *args, **kwargs)

    monkeypatch.setattr(base64, "b64encode", encode)
    monkeypatch.setattr(json, "dumps", dump)
    for limit in (1, 3):
        for iteration in range(6):
            gate = threading.Barrier(limit, timeout=10)
            records = []
            counts = {"base64": 0, "json": 0}

            def opener(request, timeout):
                arrival = perf_counter()
                digest = hashlib.sha256(request.data).hexdigest()
                with lock:
                    records.append((arrival, len(request.data), digest))
                    first_wave = len(records) <= limit
                if first_wave:
                    gate.wait()
                return response

            transport = RecordingTransport()
            transport.opener = opener
            gc.collect()
            if iteration:
                tracemalloc.start()
            try:
                start = perf_counter()
                output = run_node(transport, images=images, image_count=[3], max_concurrency=[limit])
                total = perf_counter() - start
                peak = tracemalloc.get_traced_memory()[1]
            finally:
                tracemalloc.stop()
            assert len(output.result[0]) == len(records) == 3
            assert len({item[1:] for item in records}) == 1
            if iteration:
                arrival, size, digest = min(records)
                data = dict(limit=limit, run=iteration, total_ms=total * 1000, prep_ms=(arrival - start) * 1000,
                            size=size, sha256=digest, peak_mib=peak / 2**20, sent=len(records), **counts)
                sys.stdout.write(original_dump(data) + "\n")
