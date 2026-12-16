"""直填 API Key 的遮罩解析与宿主进程内存记录（参照 ComfyUI-relayapi 的输入与显示分离）。"""

from threading import Lock

MASK_CHARACTER = "•"
LEGACY_CIPHER_PREFIX = "mtk-rsa1:"

_saved_keys = {}
_store_lock = Lock()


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


def lookup_saved_key(node_id, base_url=None):
    node_key = _node_key(node_id)
    if node_key is None:
        return None
    with _store_lock:
        entry = _saved_keys.get(node_key)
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
        _saved_keys[node_key] = {"api_key": api_key, "base_url": base_url}


def forget_key(node_id):
    node_key = _node_key(node_id)
    if node_key is None:
        return
    with _store_lock:
        _saved_keys.pop(node_key, None)


def resolve_submitted_key(value, base_url, node_id=None):
    """解析提交的直填值：明文直接使用并暂存进程内存，遮罩只从同节点同地址的记录恢复。"""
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
