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
    first = SelectVideoWithConfirmation.fingerprint_inputs()
    second = SelectVideoWithConfirmation.fingerprint_inputs()
    assert first != second
