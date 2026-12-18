"""Phase 5 API 架构对照补强：能力表/前端元数据/凭据副作用时序契约。"""

from __future__ import annotations

import pytest
from comfy_api.latest import io
from mediatoolkit.core import api_credentials
from mediatoolkit.core.api_http import DEFAULT_BASE_URL, resolve_api_key
from mediatoolkit.nodes.image.generate_image_by_api import GenerateImageByAPI

from .api_pipeline_support import RecordingTransport
from .test_api_pipeline_a import chat_ok, gemini_ok, images_ok, run_branch, run_node


def test_schema_branches_and_frontend_metadata_match_protocol_capabilities():
    schema = GenerateImageByAPI.define_schema()
    by_id = {field.id: field for field in schema.inputs}

    generic_ratios = [
        "auto", "1:1", "2:3", "3:2", "4:3", "3:4", "4:5", "9:16", "16:9", "9:21", "21:9",
    ]
    expected_ratios = {
        ("v1beta/models", ""): [
            "auto", "1:1", "2:3", "3:2", "3:4", "4:3", "4:5", "5:4",
            "9:16", "16:9", "21:9", "1:4", "4:1", "1:8", "8:1",
        ],
        ("v1/images", "通用"): generic_ratios,
        ("v1/images", "GPT Image 2"): generic_ratios + ["1:3", "3:1"],
        ("v1/chat/completions", ""): generic_ratios,
        ("runninghub-/openapi/v2", ""): generic_ratios,
    }
    expected_auto_hint = {
        ("v1beta/models", ""): "不发送比例",
        ("v1/images", "通用"): "不发送比例",
        ("v1/images", "GPT Image 2"): "size=auto，分辨率档位不生效",
        ("v1/chat/completions", ""): "不追加比例约束",
        ("runninghub-/openapi/v2", ""): "不发送比例",
    }
    assert list(by_id["aspect_ratio"].options) == list(
        dict.fromkeys(ratio for ratios in expected_ratios.values() for ratio in ratios)
    )
    assert list(by_id["resolution"].options) == ["1K", "2K", "4K"]

    branches = {}
    leaf_fields = {}
    for protocol_option in by_id["api_format"].options:
        api_format = protocol_option.key
        plain_children = {
            child.id: child
            for child in protocol_option.inputs
            if not isinstance(child, io.DynamicCombo.Input)
        }
        dynamic_children = [child for child in protocol_option.inputs if isinstance(child, io.DynamicCombo.Input)]
        if dynamic_children:
            assert len(dynamic_children) == 1
            selector = dynamic_children[0]
            assert api_format == "v1/images"
            assert selector.id == "request_format"
            assert [option.key for option in selector.options] == ["通用", "GPT Image 2"]
            for format_option in selector.options:
                branch_id = (api_format, format_option.key)
                leafs = {**plain_children, **{child.id: child for child in format_option.inputs}}
                branches[branch_id] = set(leafs) | {selector.id}
                leaf_fields[branch_id] = leafs
        else:
            branch_id = (api_format, "")
            branches[branch_id] = set(plain_children)
            leaf_fields[branch_id] = plain_children

    linkage = by_id["api_format"].extra_dict["mediatoolkit"]
    metadata_formats = {protocol: set(formats) for protocol, formats in linkage["branches"].items()}
    schema_formats = {}
    for api_format, request_format in branches:
        schema_formats.setdefault(api_format, set()).add(request_format)
    assert schema_formats == metadata_formats
    assert set(branches) == set(expected_ratios)

    assert list(branches) == [
        ("v1beta/models", ""),
        ("v1/images", "通用"),
        ("v1/images", "GPT Image 2"),
        ("v1/chat/completions", ""),
        ("runninghub-/openapi/v2", ""),
    ]
    expected_branch_fields = {
        ("v1beta/models", ""): {"response_modalities", "thinking_level"},
        ("v1/images", "通用"): {"request_format"},
        ("v1/images", "GPT Image 2"): {"request_format", "quality", "moderation"},
        ("v1/chat/completions", ""): set(),
        ("runninghub-/openapi/v2", ""): {"quality"},
    }
    expected_metadata_active = {
        ("v1beta/models", ""): {
            "aspect_ratio", "resolution", "google_search", "response_modalities", "thinking_level",
        },
        ("v1/images", "通用"): {"aspect_ratio", "resolution", "request_format"},
        ("v1/images", "GPT Image 2"): {
            "aspect_ratio", "resolution", "request_format", "quality", "moderation",
        },
        ("v1/chat/completions", ""): {"aspect_ratio"},
        ("runninghub-/openapi/v2", ""): {"aspect_ratio", "resolution", "quality"},
    }
    expected_leaf_options = {
        ("v1beta/models", "", "response_modalities"): (["IMAGE", "IMAGE+TEXT"], "IMAGE"),
        ("v1beta/models", "", "thinking_level"): (["minimal", "medium", "high", "auto"], "auto"),
        ("v1/images", "GPT Image 2", "quality"): (["low", "medium", "high", "auto"], "medium"),
        ("v1/images", "GPT Image 2", "moderation"): (["auto", "low"], "auto"),
        ("runninghub-/openapi/v2", "", "quality"): (["medium", "high"], "medium"),
    }
    for branch_id, declared in branches.items():
        assert declared == expected_branch_fields[branch_id], branch_id
        metadata = linkage["branches"][branch_id[0]][branch_id[1]]
        assert set(metadata) == {"active_fields", "ratios", "auto_hint"}
        assert set(metadata["active_fields"]) == expected_metadata_active[branch_id]
        assert metadata["ratios"] == expected_ratios[branch_id]
        assert metadata["auto_hint"] == expected_auto_hint[branch_id]

    for (api_format, request_format), leafs in leaf_fields.items():
        for field_id, field in leafs.items():
            options, default = expected_leaf_options[(api_format, request_format, field_id)]
            assert list(field.options) == options
            assert field.default == default


def test_invalid_configuration_does_not_touch_credential_store(monkeypatch):
    monkeypatch.delenv("APIYI_API_KEY", raising=False)
    assert api_credentials.save_key("139", "saved-key-123456", DEFAULT_BASE_URL)
    before = api_credentials.STORE_FILE.read_bytes()
    cases = [
        ({"prompt": ["   "], "api_key": ["replacement-prompt-key"]}, "提示词"),
        ({"base_url": ["http://api.apiyi.com"], "api_key": ["replacement-base-key"]}, "HTTPS"),
        ({"model": [""], "api_key": ["replacement-model-key"]}, "模型名"),
        ({"aspect_ratio": ["7:5"], "api_key": ["replacement-ratio-key"]}, "画面比例"),
        ({"max_concurrency": [0], "api_key": ["replacement-concurrency-key"]}, "最大并发数"),
        ({"api_key": ["⟦请重新填写 API Key⟧"]}, "API Key"),
    ]
    for overrides, expected_message in cases:
        transport = RecordingTransport()
        with pytest.raises(ValueError, match=expected_message):
            run_node(transport, hidden_node_id="139", **overrides)
        assert transport.calls == []
        assert api_credentials.STORE_FILE.read_bytes() == before
        assert resolve_api_key("••••••••", "v1beta/models", DEFAULT_BASE_URL, node_id="139") == "saved-key-123456"


def test_google_search_fee_hint_follows_active_branch():
    transport = RecordingTransport(("generateContent", gemini_ok()))
    status = run_node(transport, google_search=[True]).result[2]
    assert "本次开启 Google 搜索工具，可能产生额外费用。" in status
    assert b"googleSearch" in transport.bodies("generateContent")[0]

    status_off = run_node(RecordingTransport(("generateContent", gemini_ok())), google_search=[False]).result[2]
    assert "额外费用" not in status_off

    for branch, response in (("chat", chat_ok()), ("images", images_ok())):
        transport = RecordingTransport(("", response))
        status_other = run_branch(transport, branch, google_search=[True]).result[2]
        assert "Google 搜索" not in status_other and "额外费用" not in status_other


def test_credential_store_write_failure_preserves_existing_record_and_cleans_temp(tmp_path, monkeypatch):
    store = tmp_path / "api_key_store.json"
    monkeypatch.setattr(api_credentials, "STORE_FILE", store)
    assert api_credentials.save_key("139", "saved-key-123456", DEFAULT_BASE_URL)
    before = store.read_bytes()

    def fail_replace(source, target):
        raise OSError("disk full")

    monkeypatch.setattr(api_credentials.os, "replace", fail_replace)
    assert api_credentials.save_key("139", "replacement-key-999", DEFAULT_BASE_URL) is False
    assert store.read_bytes() == before
    assert sorted(path.name for path in tmp_path.iterdir()) == ["api_key_store.json"]
    assert api_credentials.lookup_saved_key("139", DEFAULT_BASE_URL) == "saved-key-123456"


def test_raw_external_dynamic_option_shapes_rejected_before_network(monkeypatch):
    def fail_transport(cls):
        raise AssertionError("动态选项校验失败时不应创建传输")

    monkeypatch.setattr(GenerateImageByAPI, "_transport", classmethod(fail_transport))
    base = {
        "prompt": "generate",
        "api_key": "test-key",
        "base_url": "https://relay.example",
        "model": "test-model",
        "image_count": 1,
        "aspect_ratio": "1:1",
        "resolution": "2K",
        "timeout_seconds": 360,
        "google_search": False,
    }
    for api_format in (
        None,
        [],
        {},
        {"api_format": "unknown"},
        {"api_format": "v1/images"},
        {"api_format": "v1/images", "request_format": "unknown"},
    ):
        with pytest.raises(ValueError):
            GenerateImageByAPI.execute(api_format=api_format, **base)


def test_progress_failures_do_not_affect_generation(monkeypatch):
    import sys

    import comfy_execution.progress as sdk_progress

    progress_calls = []
    original_progress = GenerateImageByAPI._progress

    def counting_progress(done, total, node_id=None):
        progress_calls.append((done, total, node_id))
        return original_progress(done, total, node_id)

    monkeypatch.setattr(GenerateImageByAPI, "_progress", staticmethod(counting_progress))

    with monkeypatch.context() as patch:
        patch.setitem(sys.modules, "comfy_execution.progress", None)
        transport = RecordingTransport(("generateContent", gemini_ok()))
        output = run_node(transport, image_count=[2], max_concurrency=[2])
        assert len(output.result[0]) == 2 and transport.count("generateContent") == 2
        lens = [(done, total) for done, total, _ in progress_calls]
        assert lens == [(1, 2), (2, 2)]
        assert len({node_id for _, _, node_id in progress_calls}) == 1

    progress_calls.clear()

    class _BrokenRegistry:
        def __init__(self):
            self.calls = []

        def update_progress(self, **kwargs):
            self.calls.append(kwargs)
            raise RuntimeError("progress registry failed")

    registry = _BrokenRegistry()
    monkeypatch.setattr(sdk_progress, "get_progress_state", lambda: registry)
    transport = RecordingTransport(("generateContent", gemini_ok()))
    output = run_node(transport, image_count=[2], max_concurrency=[2])
    assert len(output.result[0]) == 2 and transport.count("generateContent") == 2
    assert len(registry.calls) == 2
    assert [call["value"] for call in registry.calls] == [1, 2]
    lens = [(done, total) for done, total, _ in progress_calls]
    assert lens == [(1, 2), (2, 2)]
    assert len({node_id for _, _, node_id in progress_calls}) == 1
