"""直填 API Key 的遮罩解析与节点本机记录（参照 ComfyUI-relayapi 的输入与显示分离与节点设置持久化）。"""

import json
import logging
import os
import tempfile
from pathlib import Path
from threading import Lock

BOUND_KEY_PREFIX = "⟦mtk:1⟧"
MASK_CHARACTER = "•"
LEGACY_CIPHER_PREFIX = "mtk-rsa1:"
STORE_FILE = Path(__file__).resolve().parent.parent / "api_key_store.json"

_store_lock = Lock()
logger = logging.getLogger(__name__)


def has_mask(value):
    return isinstance(value, str) and MASK_CHARACTER in value


def mask_matches(stored_key, submitted):
    """遮罩与已存密钥是否一致：长度须一致且非圆点字符逐位一致；全圆点旧版遮罩按兼容接受。"""
    if not isinstance(submitted, str) or MASK_CHARACTER not in submitted:
        return False
    if all(character == MASK_CHARACTER for character in submitted):
        return True
    if len(submitted) != len(stored_key):
        return False
    return all(
        character == MASK_CHARACTER or character == stored_key[index]
        for index, character in enumerate(submitted)
    )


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
        return None
    nodes = payload.get("nodes") if isinstance(payload, dict) else None
    if not isinstance(nodes, dict):
        logger.warning("API Key 本机记录形态不符合预期，将按未保存处理。")
        return None
    return nodes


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
        return True
    except OSError:
        logger.warning("API Key 本机记录无法写入，重新打开工作流后可能需要重新填写。")
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
        return False


def lookup_saved_key(node_id, base_url=None):
    node_key = _node_key(node_id)
    if node_key is None:
        return None
    with _store_lock:
        nodes = _load_nodes()
    if nodes is None:
        return None
    entry = nodes.get(node_key)
    if not isinstance(entry, dict):
        return None
    stored_key = entry.get("api_key")
    if not isinstance(stored_key, str) or not stored_key or has_mask(stored_key):
        return None
    if base_url is not None and entry.get("base_url") != base_url:
        return None
    return stored_key


def save_key(node_id, api_key, base_url):
    node_key = _node_key(node_id)
    if node_key is None:
        return False
    with _store_lock:
        nodes = _load_nodes()
        if nodes is None:
            logger.warning("API Key 本机记录无法读取，未覆盖已有文件。")
            return False
        if nodes.get(node_key) == {"api_key": api_key, "base_url": base_url}:
            return True
        nodes[node_key] = {"api_key": api_key, "base_url": base_url}
        written = _write_nodes(nodes)
    if written:
        logger.info("API Key 已按节点 %s 写入本机记录。", node_key)
    return written


def forget_key(node_id):
    node_key = _node_key(node_id)
    if node_key is None:
        return
    with _store_lock:
        nodes = _load_nodes()
        if not nodes or node_key not in nodes:
            return
        del nodes[node_key]
        _write_nodes(nodes)


def resolve_submitted_key(value, base_url, node_id=None):
    """解析提交的直填值：明文直接使用并按节点 ID 与地址记录，遮罩只在记录匹配时恢复。"""
    # 仅浏览器新填的明文携带地址。实际连线值在执行时才确定，核对通过前不能写记录。
    if value.startswith(BOUND_KEY_PREFIX):
        try:
            pair = json.loads(value[len(BOUND_KEY_PREFIX):])
        except (ValueError, RecursionError):
            pair = None
        if not (isinstance(pair, list) and len(pair) == 2 and pair[0] == base_url and isinstance(pair[1], str)):
            raise ValueError("API Key 服务地址已变化或绑定无效，请重新填写完整密钥")
        value = pair[1].strip()
    if has_mask(value):
        stored = lookup_saved_key(node_id, base_url)
        if stored is None or not mask_matches(stored, value):
            raise ValueError("API Key 仅剩遮罩且与本机记录不匹配（节点或服务地址已变化），请重新填写完整密钥")
        logger.info("API Key 按节点 %s 从本机记录恢复。", _node_key(node_id))
        return stored
    if value.startswith(LEGACY_CIPHER_PREFIX):
        raise ValueError("旧版 API Key 密文占位已失效，请重新填写完整密钥")
    if not value or not value.isascii() or not value.isprintable():
        raise ValueError("API Key 含无效字符，请重新填写")
    save_key(node_id, value, base_url)
    return value
