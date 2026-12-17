import uuid
from fractions import Fraction

import pytest
import torch
from comfy_api.latest import InputImpl, Types, io
from comfy_execution.utils import CurrentNodeContext
from mediatoolkit.nodes.video.h3_regeneration import (
    FetchH3Regeneration,
    SubmitH3FirstFrameRegeneration,
    SubmitH3ReferenceRegeneration,
    SubmitH3TextRegeneration,
)
from mediatoolkit.nodes.video.select_video_with_confirmation import SelectVideoWithConfirmation


@pytest.mark.parametrize(
    "node,output_types,is_root",
    [
        (SubmitH3TextRegeneration, ["STRING"], True),
        (SubmitH3FirstFrameRegeneration, ["STRING"], True),
        (SubmitH3ReferenceRegeneration, ["STRING"], True),
        (FetchH3Regeneration, ["VIDEO", "STRING", "STRING"], True),
        (SelectVideoWithConfirmation, ["VIDEO", "INT"], False),
    ],
)
def test_real_sdk_schema_validation_and_output_root_contract(node, output_types, is_root):
    schema = node.GET_SCHEMA()
    assert [output.io_type for output in schema.outputs] == output_types
    assert schema.is_output_node is is_root
    assert not schema.is_api_node
    assert all(field.tooltip for field in schema.inputs + schema.outputs)
    assert all(not field.lazy for field in schema.inputs)


def relay_clone(workflow_id):
    return SelectVideoWithConfirmation.PREPARE_CLASS_CLONE(
        {
            "hidden_inputs": {
                io.Hidden.unique_id: "7",
                io.Hidden.extra_pnginfo: {"workflow": {"id": workflow_id}},
            }
        }
    )


def test_relay_node_uses_sdk_hidden_and_real_execution_context(monkeypatch):
    import comfy.model_management

    class Interrupted(Exception):
        pass

    monkeypatch.setattr(comfy.model_management, "InterruptProcessingException", Interrupted, raising=False)
    node = relay_clone(str(uuid.uuid4()))
    chosen = InputImpl.VideoFromComponents(Types.VideoComponents(torch.zeros(1, 8, 8, 3), Fraction(24)))
    with CurrentNodeContext("q1", "7"):
        with pytest.raises(Interrupted):
            node.execute("video_1", chosen)
        with pytest.raises(Interrupted, match="重入"):
            node.execute("video_1", chosen)
    with CurrentNodeContext("q2", "7"):
        result = node.execute("video_1", chosen)
    assert result.result[0] is chosen
    assert result.result[1] == 1
    with CurrentNodeContext("q3", "7"):
        assert node.execute("video_1", chosen).result[0] is chosen
    with CurrentNodeContext("q4", "7"):
        with pytest.raises(Interrupted, match="不能放行"):
            node.execute("video_1")


def test_relay_node_missing_workflow_identity_is_explicit(monkeypatch):
    import comfy.model_management

    monkeypatch.setattr(comfy.model_management, "InterruptProcessingException", RuntimeError, raising=False)
    node = SelectVideoWithConfirmation.PREPARE_CLASS_CLONE({"hidden_inputs": {io.Hidden.extra_pnginfo: {}}})
    with CurrentNodeContext("q1", "7"):
        with pytest.raises(ValueError, match="workflow.id"):
            node.execute("video_1")


def test_relay_fingerprint_does_not_depend_on_resolved_upstream_inputs():
    """审计 T3 修复：重执行策略（架构与开发规范 §8，视频确认每轮重查）须以参数组合验证。

    fingerprint_inputs 收到官方签名传入的已解析/未解析（None）链接输入时都返回随机 hex：
    断言不同 selected 与上游参数组合下指纹互不相等——即指纹不读取链接输入值（读取相等
    输入将产生相等指纹），每次 Queue 重新执行。
    """
    resolved = InputImpl.VideoFromComponents(Types.VideoComponents(torch.zeros(1, 8, 8, 3), Fraction(24)))
    combinations = [
        {},
        {"selected": "video_1", "video_1": None, "video_2": None, "video_3": None},
        {"selected": "video_2", "video_1": resolved, "video_2": None, "video_3": None},
        {"selected": "video_1", "video_1": resolved, "video_2": resolved, "video_3": None},
    ]
    fingerprints = [SelectVideoWithConfirmation.fingerprint_inputs(**combination) for combination in combinations]
    assert len(set(fingerprints)) == len(combinations)
    # 相同输入组合重复调用也不复用缓存签名（每次 Queue 重执行）。
    assert SelectVideoWithConfirmation.fingerprint_inputs(**combinations[2]) != fingerprints[2]


def test_relay_list_index_isolates_confirmations_for_list_execution(monkeypatch):
    """审计 T6：list/批量执行时确认键含 list_index——同节点不同 list_index 不串确认。

    官方 CurrentNodeContext(prompt_id, node_id, list_index)；确认键
    (workflow_id, execution_node_id, list_index)（core/video.py:53）。默认 None 的既有
    用例不覆盖该维度；本用例验证 index=0 与 index=1 各自独立走首次确认流程。
    """
    import comfy.model_management

    class Interrupted(Exception):
        pass

    monkeypatch.setattr(comfy.model_management, "InterruptProcessingException", Interrupted, raising=False)
    node = relay_clone(str(uuid.uuid4()))
    chosen = InputImpl.VideoFromComponents(Types.VideoComponents(torch.zeros(1, 8, 8, 3), Fraction(24)))

    with CurrentNodeContext("q1", "7", list_index=0):
        with pytest.raises(Interrupted):
            node.execute("video_1", chosen)  # index 0 首次确认
    with CurrentNodeContext("q1", "7", list_index=1):
        with pytest.raises(Interrupted):
            node.execute("video_1", chosen)  # index 1 独立首次确认，不受 index 0 pending 影响
    with CurrentNodeContext("q2", "7", list_index=0):
        assert node.execute("video_1", chosen).result[0] is chosen  # index 0 第二次 Queue 确认放行
    # index 1 仍在 q1 pending：不同 Queue（q2）可以确认，q2 内重入不能确认自己。
    with CurrentNodeContext("q2", "7", list_index=1):
        assert node.execute("video_1", chosen).result[0] is chosen
    with CurrentNodeContext("q3", "7", list_index=1):
        assert node.execute("video_1", chosen).result[0] is chosen  # 已确认后同上下文复用
