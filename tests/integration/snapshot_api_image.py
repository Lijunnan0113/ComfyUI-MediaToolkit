"""显式运行，比对结构调整前后的请求与三输出。只输出测试编号和摘要。"""

import hashlib
import json
import sys

from .api_pipeline_support import BLUE, RED, FakeResponse, RecordingTransport
from .test_api_pipeline_a import BRANCHES, chat_ok, gemini_ok, images_ok, run_branch, three_references
from .test_api_pipeline_b import RunningHubTransport


def digest(data):
    return hashlib.sha256(data).hexdigest()


def test_request_output_snapshot():
    records = {}
    for branch in BRANCHES:
        for refs in (False, True):
            factory = {"gemini": gemini_ok, "chat": chat_ok}.get(branch, images_ok)
            responses = [FakeResponse(500, {}), factory(RED), factory(BLUE)]
            if branch == "gemini":
                for number, response in enumerate(responses[1:], 2):
                    payload = json.loads(response._body)
                    payload["candidates"][0]["content"]["parts"].append({"text": str(number)})
                    responses[number - 1] = FakeResponse(200, payload)
            tr = RunningHubTransport(fail_create_at={1}) if branch == "runninghub" else RecordingTransport(("", responses))
            images, text, status = run_branch(
                tr, branch, image_count=[3], max_concurrency=[1], images=three_references() if refs else {}
            ).result
            assert len(images) == 2 and "成功编号：2、3" in status
            trace = {
                "calls": [(url, digest(body or b""), timeout) for url, body, timeout in tr.calls],
                "images": [(list(img.shape), str(img.dtype), digest(img.numpy().tobytes())) for img in images],
                "response": text, "status": status,
            }
            records[f"{branch}-{int(refs)}"] = digest(json.dumps(trace, sort_keys=True).encode())
    sys.stdout.write(json.dumps(records, sort_keys=True) + "\n")
