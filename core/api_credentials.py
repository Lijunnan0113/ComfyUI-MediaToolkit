"""直填 API Key 的遮罩解析与节点本机记录（参照 ComfyUI-relayapi 的输入与显示分离）。"""

import json
import logging
import os
import tempfile
from pathlib import Path
from threading import Lock

MASK_CHARACTER = "•"
LEGACY_CIPHER_PREFIX = "mtk-rsa1:"
STORE_FILE = Path(__file__).resolve().parent.parent / "api_key_store.json"

_store_lock = Lock()
logger = logging.getLogger(__name__)


def has_mask(value):
    return isinstance(value, str) and MASK_CHARACTER in value


def masked_key_error(value):
    if has_mask(value):
        return "API Key 仅剩遮罩，请重新填写完整密钥"
    return None


def _node_key(node_id):
    if node_id is None:
        return None
    text = str(node_id).strip()
    return text or None


def _load_nodes():
    try:
        payload = json.loads(STORE_FILE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        logger.warning("API Key 本机记录无法读取，将按未保存处理。")
        return {}
    nodes = payload.get("nodes") if isinstance(payload, dict) else None
    return nodes if isinstance(nodes, dict) else {}


def _write_nodes(nodes):
    temp_path = None
    try:
        STORE_FILE.parent.mkdir(parents=True, exist_ok=True)
        handle, temp_name = tempfile.mkstemp(prefix=STORE_FILE.name + ".", suffix=".tmp", dir=STORE_FILE.parent)
        temp_path = Path(temp_name)
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump({"nodes": nodes}, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        try:
            temp_path.chmod(0o600)
        except OSError:
            pass
        os.replace(temp_path, STORE_FILE)
    except OSError:
        logger.warning("API Key 本机记录无法写入，重新打开工作流后可能需要重新填写。")
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def lookup_saved_key(node_id, base_url=None):
    node_key = _node_key(node_id)
    if node_key is None:
        return None
    with _store_lock:
        entry = _load_nodes().get(node_key)
    if not isinstance(entry, dict):
        return None
    stored_key = entry.get("api_key")
    if not isinstance(stored_key, str) or not stored_key or has_mask(stored_key):
        return None
    if base_url is not None and entry.get("base_url") != base_url:
        return None
    return stored_key


def has_saved_key(node_id):
    return lookup_saved_key(node_id) is not None


def save_key(node_id, api_key, base_url):
    node_key = _node_key(node_id)
    if node_key is None:
        return
    with _store_lock:
        nodes = _load_nodes()
        if nodes.get(node_key) == {"api_key": api_key, "base_url": base_url}:
            return
        nodes[node_key] = {"api_key": api_key, "base_url": base_url}
        _write_nodes(nodes)


def forget_key(node_id):
    node_key = _node_key(node_id)
    if node_key is None:
        return
    with _store_lock:
        nodes = _load_nodes()
        if node_key in nodes:
            del nodes[node_key]
            _write_nodes(nodes)


def resolve_submitted_key(value, base_url, node_id=None):
    """解析提交的直填值：明文直接使用并记录，遮罩只从同节点同地址的记录恢复。"""
    if has_mask(value):
        stored = lookup_saved_key(node_id, base_url)
        if stored is None:
            raise ValueError("API Key 仅剩遮罩或服务地址已改变，请重新填写完整密钥")
        return stored
    if value.startswith(LEGACY_CIPHER_PREFIX):
        raise ValueError("旧版 API Key 密文占位已失效，请重新填写完整密钥")
    if not value or not value.isascii() or not value.isprintable():
        raise ValueError("API Key 含无效字符，请重新填写")
    save_key(node_id, value, base_url)
    return value
