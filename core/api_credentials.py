"""图像 API 的两种进程内凭据。画布可替换当前值，已排队的任务使用提交时的快照。"""

import hashlib
import json
import secrets
from collections import OrderedDict
from threading import Lock

REFILL = "⟦请重新填写 API Key⟧"
_LOCAL = "⟦mtk:local⟧"
_QUEUED = "⟦mtk:queue⟧"
_sessions = {}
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


def store_key(data):
    """仅由画布确认编辑时调用。浏览器保留随机引用，服务端不提供密钥读取接口。"""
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
        old = _sessions.get(previous)
        if old and old[0] == scope:
            if old[1] == value:
                return previous
            del _sessions[previous]
        if not value:
            return ""
        reference = _LOCAL + secrets.token_urlsafe(24)
        _sessions[reference] = (scope, value)
        return reference


def _snapshot(value, workflow, node_id, base):
    """仅入队回调可生成任务引用。相同输入的引用稳定，避免重复排队改变宿主缓存签名。"""
    with _lock:
        if value.startswith(_LOCAL):
            binding = _sessions.get(value)
            if not binding or binding[0] != (workflow, node_id.split(":")[-1], base):
                return REFILL
            value = binding[1]
        elif value.startswith(("⟦", "mtk-rsa1:")) or "•" in value:
            return REFILL
        signature = json.dumps([node_id, base, value]).encode()
        token = _QUEUED + hashlib.blake2s(signature, key=_salt, digest_size=16).hexdigest()
        _queued[token] = (node_id, base, value)
        _queued.move_to_end(token)
        # 按不同凭据计数，不按任务数增长。
        if len(_queued) > 1024:
            _queued.popitem(last=False)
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
