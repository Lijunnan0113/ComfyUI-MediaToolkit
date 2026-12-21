"""图像 API 的两种进程内凭据。画布可替换当前值，已排队的任务使用提交时的快照。"""

import hashlib
import json
import secrets
from collections import OrderedDict
from threading import Lock

REFILL = "⟦请重新填写 API Key⟧"
_LOCAL = "⟦mtk:local⟧"
_QUEUED = "⟦mtk:queue⟧"
_sessions = OrderedDict()
_queued = OrderedDict()
_lock = Lock()
_salt = secrets.token_bytes(32)


def _address(value):
    return value.strip().rstrip("/") if isinstance(value, str) else None


def _validate(value):
    if "•" in value or value.startswith(("mtk-rsa1:", "⟦")):
        raise ValueError("API Key 已失效或服务地址已变化，请重新填写完整密钥")
    if not value or not value.isascii() or not value.isprintable():
        raise ValueError("API Key 含无效字符，请重新填写")


def _remember(cache, key, value):
    # 画布绑定与已排队快照分别限量，清理画布不影响已提交任务。
    cache[key] = value
    cache.move_to_end(key)
    if len(cache) > 1024:
        cache.popitem(last=False)


def store_key(data):
    """同一工作流、节点和地址只保留当前绑定。清空时核对引用，避免旧标签页删除新值。"""
    if not isinstance(data, dict):
        raise ValueError
    workflow, node, value = (data.get(k) for k in ("workflow_id", "node_id", "api_key"))
    base = _address(data.get("base_url"))
    previous = data.get("previous", "")
    if not all(isinstance(v, str) for v in (workflow, node, value, previous)) or not workflow or not node or not base:
        raise ValueError
    scope = (workflow, node, base)
    value = value.strip()
    if value:
        _validate(value)
    with _lock:
        old = _sessions.get(scope)
        if not value:
            if old and old[0] == previous:
                del _sessions[scope]
            return ""
        reference = previous if old == (previous, value) else _LOCAL + secrets.token_urlsafe(24)
        _remember(_sessions, scope, (reference, value))
        return reference


def _snapshot(value, workflow, node_id, base):
    """仅入队回调可生成任务引用。相同输入的引用稳定，避免重复排队改变宿主缓存签名。"""
    with _lock:
        if value.startswith(_LOCAL):
            scope = (workflow, node_id.split(":")[-1], base)
            binding = _sessions.get(scope) if isinstance(workflow, str) else None
            if not binding or binding[0] != value:
                return REFILL
            _sessions.move_to_end(scope)
            value = binding[1]
        elif value.startswith(("⟦", "mtk-rsa1:")) or "•" in value:
            return REFILL
        signature = json.dumps([node_id, base, value]).encode()
        token = _QUEUED + hashlib.blake2s(signature, key=_salt, digest_size=16).hexdigest()
        _remember(_queued, token, (node_id, base, value))
        return token


def protect_prompt_keys(payload):
    """在 PromptServer 校验和存储 prompt 前替换本节点的直填值。连线仍由宿主解析。"""
    prompt = payload.get("prompt")
    if not isinstance(prompt, dict):
        return payload
    workflow = payload.get("extra_data")
    for field in ("extra_pnginfo", "workflow", "id"):
        workflow = workflow.get(field) if isinstance(workflow, dict) else None
    for node_id, node in prompt.items():
        if not isinstance(node, dict) or node.get("class_type") != "MediaToolkit_GenerateImageByAPI":
            continue
        inputs = node.get("inputs")
        value = inputs.get("api_key") if isinstance(inputs, dict) else None
        if not isinstance(value, str) or not value.strip():
            continue
        inputs["api_key"] = REFILL
        inputs["api_key"] = _snapshot(value.strip(), workflow, str(node_id), _address(inputs.get("base_url")))
    return payload


def resolve_submitted_key(value, base_url, node_id=None):
    """外部直填值和上游连线只用于本次调用，均不改写画布绑定。"""
    if value.startswith(_QUEUED):
        with _lock:
            snapshot = _queued.get(value)
        if not snapshot or snapshot[0] != str(node_id) or snapshot[1] not in (None, base_url):
            raise ValueError("API Key 已失效或服务地址已变化，请重新填写完整密钥")
        value = snapshot[2]
    _validate(value)
    return value
