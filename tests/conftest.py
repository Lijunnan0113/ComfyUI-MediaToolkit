import importlib.util
import socket
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("mediatoolkit_sdk_harness", Path(__file__).with_name("sdk_harness.py"))
harness = importlib.util.module_from_spec(spec)
spec.loader.exec_module(harness)
harness.install_sdk()


@pytest.fixture(autouse=True)
def prohibit_outgoing_network(monkeypatch):
    def refuse_connection(*args, **kwargs):
        raise AssertionError("离线测试禁止真实HTTP网络连接；HTTP必须使用模拟响应")

    # urllib uses this boundary; Windows asyncio creates its internal socket pair directly.
    monkeypatch.setattr(socket, "create_connection", refuse_connection)


@pytest.fixture(autouse=True)
def isolate_local_files(tmp_path, monkeypatch):
    from mediatoolkit.core import api_credentials, photoshop_selection

    monkeypatch.setattr(api_credentials, "_sessions", api_credentials._sessions.copy())
    monkeypatch.setattr(api_credentials, "_queued", api_credentials._queued.copy())
    monkeypatch.setattr(photoshop_selection, "TOOL_MODE_PROFILE", tmp_path / "tool-mode.json")
