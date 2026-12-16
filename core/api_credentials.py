"""浏览器直填的 API Key 仅可由本次宿主进程在原服务地址使用。"""

import asyncio
import base64
from threading import Lock

PREFIX = "mtk-rsa1:"
_key_lock = Lock()
_private_key = None


def _get_private_key():
    from cryptography.hazmat.primitives.asymmetric import rsa

    global _private_key
    # 多节点同时首次请求公钥时，所有调用必须拿到同一把钥匙。
    with _key_lock:
        if _private_key is None:
            _private_key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
        return _private_key


async def public_key_response(request):
    from aiohttp import web

    try:
        from cryptography.hazmat.primitives import serialization
    except ImportError:
        raise web.HTTPServiceUnavailable(text="请安装 cryptography 后重启 ComfyUI") from None

    key = await asyncio.to_thread(_get_private_key)
    data = key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    return web.Response(text=base64.b64encode(data).decode("ascii"), headers={"Cache-Control": "no-store"})


def masked_key_error(value):
    if isinstance(value, str) and "•" in value:
        return "API Key 含遮罩，请在节点中重新填写完整密钥。仅默认 API易 Gemini 可清空后使用 APIYI_API_KEY"
    return None


def decode_api_key(value, base_url):
    """保留外部 API 客户端直填。密文和遮罩解析失败时绝不作为原始 Key 发送。"""
    if error := masked_key_error(value):
        raise ValueError(error)
    if not value.startswith(PREFIX):
        return value
    try:
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import padding
    except ImportError:
        raise ValueError("API Key 解密需要 cryptography，请安装节点依赖后重启 ComfyUI") from None

    try:
        data = base64.b64decode(value.removeprefix(PREFIX), validate=True)
        digest = hashes.SHA256()
        oaep = padding.OAEP(mgf=padding.MGF1(digest), algorithm=digest, label=base_url.encode())
        return _get_private_key().decrypt(data, oaep).decode()
    except ValueError:
        raise ValueError("API Key 密文已失效或服务地址已改变，请重新填写") from None
