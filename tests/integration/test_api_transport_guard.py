"""连接前 DNS 校验与受控诊断回归（IMG-09）。

覆盖本机 TUN/代理 fake-ip 占位段放行、字面 IP 与其他非全局解析拒绝，
以及校验拒绝文本不被通用异常分支改写成异常类型名。全部离线模拟。
"""

import socket
import urllib.request

import pytest
from mediatoolkit.core import api_http
from mediatoolkit.core.api_http import TransportError, _ensure_connection_destination, validate_base_url

from .test_api_pipeline_a import run_node

GEMINI_URL = "https://api.apiyi.com/v1beta/models/gemini-nano-banana-2.1:generateContent"


def _resolved(*pairs):
    """把 (address, family) 转成 socket.getaddrinfo 返回形态。"""
    entries = []
    for address, family in pairs:
        sockaddr = (address, 443, 0, 0) if family == socket.AF_INET6 else (address, 443)
        entries.append((family, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", sockaddr))
    return entries


def _patch_resolution(monkeypatch, *pairs):
    monkeypatch.setattr(api_http.socket, "getaddrinfo", lambda *args, **kwargs: _resolved(*pairs))


def _scripted_transport(opener):
    return api_http.Transport(opener=opener, clock=lambda: 0.0, sleeper=lambda seconds: None, cancel_check=lambda: None)


def test_global_resolution_is_allowed(monkeypatch):
    _patch_resolution(monkeypatch, ("93.184.216.34", socket.AF_INET))
    _ensure_connection_destination(GEMINI_URL)


@pytest.mark.parametrize(
    "pair",
    [
        ("198.18.4.23", socket.AF_INET),
        ("198.19.255.254", socket.AF_INET),
        ("fc00::1", socket.AF_INET6),
    ],
)
def test_local_proxy_fake_ip_resolution_is_allowed(monkeypatch, pair):
    _patch_resolution(monkeypatch, pair)
    _ensure_connection_destination(GEMINI_URL)


def test_mixed_global_and_fake_ip_resolution_is_allowed(monkeypatch):
    _patch_resolution(
        monkeypatch,
        ("fc00::1", socket.AF_INET6),
        ("198.18.0.7", socket.AF_INET),
        ("93.184.216.34", socket.AF_INET),
    )
    _ensure_connection_destination(GEMINI_URL)


@pytest.mark.parametrize(
    "pair",
    [
        ("127.0.0.1", socket.AF_INET),
        ("10.1.2.3", socket.AF_INET),
        ("192.168.1.2", socket.AF_INET),
        ("169.254.1.2", socket.AF_INET),
        ("100.64.1.2", socket.AF_INET),
        ("fd00::1", socket.AF_INET6),
        ("224.0.0.1", socket.AF_INET),
    ],
)
def test_non_global_resolution_is_rejected_with_controlled_reason(monkeypatch, pair):
    _patch_resolution(monkeypatch, pair)
    with pytest.raises(TransportError, match="请求地址解析到内网或本机，已拒绝连接"):
        _ensure_connection_destination(GEMINI_URL)


def test_any_private_address_in_resolution_is_rejected(monkeypatch):
    _patch_resolution(monkeypatch, ("93.184.216.34", socket.AF_INET), ("192.168.1.2", socket.AF_INET))
    with pytest.raises(TransportError, match="请求地址解析到内网或本机，已拒绝连接"):
        _ensure_connection_destination(GEMINI_URL)


def test_dns_failure_is_reported_as_controlled_transport_error(monkeypatch):
    def fail(*args, **kwargs):
        raise socket.gaierror("resolve failed")

    monkeypatch.setattr(api_http.socket, "getaddrinfo", fail)
    with pytest.raises(TransportError, match="请求地址域名解析失败，已拒绝连接"):
        _ensure_connection_destination(GEMINI_URL)


@pytest.mark.parametrize("url", ["https://198.18.0.7", "https://[fc00::1]"])
def test_literal_fake_ip_forms_remain_rejected(url):
    with pytest.raises(ValueError, match="不允许指向内网或本机"):
        validate_base_url(url, "v1beta/models")
    with pytest.raises(TransportError, match="不允许指向内网或本机"):
        _ensure_connection_destination(url + "/v1beta/models/x:generateContent")


def test_guarded_handler_passes_fake_ip_to_underlying_https(monkeypatch):
    sent = []
    _patch_resolution(monkeypatch, ("198.18.4.23", socket.AF_INET), ("fc00::1", socket.AF_INET6))
    monkeypatch.setattr(
        urllib.request.HTTPSHandler,
        "https_open",
        lambda self, request: sent.append(request.full_url) or "opened",
    )
    handler = api_http._GuardedHTTPSHandler()
    request = urllib.request.Request(GEMINI_URL, data=b"{}", method="POST")
    assert handler.https_open(request) == "opened"
    assert sent == [GEMINI_URL]
    _patch_resolution(monkeypatch, ("10.0.0.5", socket.AF_INET))
    with pytest.raises(TransportError, match="请求地址解析到内网或本机，已拒绝连接"):
        handler.https_open(request)


def test_post_and_download_propagate_guard_rejection_text():
    def rejecting_opener(request, timeout=None):
        raise TransportError("请求地址解析到内网或本机，已拒绝连接")

    transport = _scripted_transport(rejecting_opener)
    with pytest.raises(TransportError, match="请求地址解析到内网或本机，已拒绝连接"):
        api_http.post_json(transport, GEMINI_URL, "test-key", {"contents": []}, 10)
    with pytest.raises(TransportError, match="请求地址解析到内网或本机，已拒绝连接"):
        api_http.download_image_bytes(transport, "https://cdn.example/a.png")


def test_node_reports_guard_rejection_reason_node_wide(monkeypatch):
    monkeypatch.setattr(urllib.request, "getproxies", lambda: {})
    _patch_resolution(monkeypatch, ("10.0.0.5", socket.AF_INET))
    transport = api_http.default_transport()
    with pytest.raises(RuntimeError) as caught:
        run_node(transport)
    message = str(caught.value)
    assert "第 1 张：请求地址解析到内网或本机，已拒绝连接" in message
    assert "ValueError" not in message
