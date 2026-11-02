import asyncio
from dataclasses import dataclass, field
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import torch
from mediatoolkit.core import workflow
from mediatoolkit.nodes.workflow.concatenate_strings import ConcatenateStrings
from mediatoolkit.nodes.workflow.delay_data import DelayData

from .test_video_ancestor_cache import Fingerprints, Graph, official_cache_types


@dataclass
class FakeClock:
    now: float = 100.0
    sleeps: list[float] = field(default_factory=list)

    def monotonic(self):
        return self.now

    def sleep(self, duration):
        assert 0 < duration <= 0.1
        self.sleeps.append(duration)
        self.now += duration


@pytest.fixture
def delay_environment(monkeypatch):
    clock = FakeClock()
    effects = SimpleNamespace(
        collect=Mock(),
        cuda_available=Mock(return_value=False),
        empty_cache=Mock(),
        ipc_collect=Mock(),
        allocated_peak=Mock(),
        cached_peak=Mock(),
        cancel_check=Mock(),
    )
    monkeypatch.setattr(workflow.time, "monotonic", clock.monotonic)
    monkeypatch.setattr(workflow.time, "sleep", clock.sleep)
    monkeypatch.setattr(workflow.gc, "collect", effects.collect)
    monkeypatch.setattr(workflow.torch.cuda, "is_available", effects.cuda_available)
    monkeypatch.setattr(workflow.torch.cuda, "empty_cache", effects.empty_cache)
    monkeypatch.setattr(workflow.torch.cuda, "ipc_collect", effects.ipc_collect)
    monkeypatch.setattr(workflow.torch.cuda, "reset_max_memory_allocated", effects.allocated_peak)
    monkeypatch.setattr(workflow.torch.cuda, "reset_max_memory_cached", effects.cached_peak)
    monkeypatch.setattr(workflow.model_management, "throw_exception_if_processing_interrupted", effects.cancel_check)
    return clock, effects


@pytest.mark.parametrize(
    "node,input_names,output_names,types",
    [
        (ConcatenateStrings, ["string1", "string2", "separator"], ["concatenated_string"], ["STRING"]),
        (DelayData, ["input_data", "delay_seconds"], ["output_data"], ["*"]),
    ],
)
def test_workflow_utilities_use_real_v3_schema_and_default_cache(node, input_names, output_names, types):
    schema = node.GET_SCHEMA()
    assert [item.id for item in schema.inputs] == input_names
    assert [item.id for item in schema.outputs] == output_names
    assert [item.io_type for item in schema.outputs] == types
    assert all(item.tooltip for item in schema.inputs + schema.outputs)
    assert not schema.is_output_node
    assert not schema.is_input_list
    assert not schema.not_idempotent
    assert all(not item.lazy for item in schema.inputs)
    assert "fingerprint_inputs" not in node.__dict__
    if node is ConcatenateStrings:
        assert all(item.default == "" and not item.multiline for item in schema.inputs)
    else:
        assert schema.inputs[0].io_type == "*"
        assert (schema.inputs[1].default, schema.inputs[1].min, schema.inputs[1].max, schema.inputs[1].step) == (5, 1, 100, 1)


@pytest.mark.parametrize(
    "string1,string2,separator,expected",
    [
        ("", "", "", ""),
        ("", "", "/", "/"),
        ("你好", "世界", "·", "你好·世界"),
        (" A ", " B ", "\n", " A \n B "),
    ],
)
def test_concatenate_preserves_order_empty_values_and_whitespace(string1, string2, separator, expected):
    assert ConcatenateStrings.execute(string1, string2, separator).result == (expected,)


@pytest.mark.parametrize("input_name", ["string1", "string2", "separator"])
@pytest.mark.parametrize("invalid", [None, 7, ["wrapped"]])
def test_concatenate_rejects_nontext_instead_of_stringifying(input_name, invalid):
    values = {"string1": "a", "string2": "b", "separator": ","}
    values[input_name] = invalid
    with pytest.raises(ValueError, match="必须是文本"):
        ConcatenateStrings.execute(**values)


@pytest.mark.parametrize("delay_seconds", [1, 100])
def test_delay_waits_requested_time_and_preserves_tensor_batch_object(delay_environment, delay_seconds):
    clock, effects = delay_environment
    data = torch.zeros(2, 3, 4, 3, dtype=torch.float64)
    output = DelayData.execute(data, delay_seconds).result[0]
    assert output is data
    assert clock.now == pytest.approx(100.0 + delay_seconds)
    effects.collect.assert_called_once_with(2)
    effects.empty_cache.assert_not_called()
    effects.ipc_collect.assert_not_called()
    assert effects.cancel_check.call_count >= len(clock.sleeps) + 3


@pytest.mark.parametrize("data", [None, "text", {"samples": [1, 2]}, ["a", "b"], object()])
def test_delay_preserves_arbitrary_data_object(delay_environment, data):
    assert DelayData.execute(data, 1).result[0] is data


@pytest.mark.parametrize("invalid", [True, False, 0, 101, 1.5, "5", [5]])
def test_invalid_delay_fails_before_any_cleanup_or_wait(delay_environment, invalid):
    clock, effects = delay_environment
    with pytest.raises(ValueError):
        DelayData.execute(object(), invalid)
    effects.collect.assert_not_called()
    effects.cuda_available.assert_not_called()
    effects.cancel_check.assert_not_called()
    assert clock.sleeps == []


def test_delay_clears_cuda_caches_without_resetting_peak_statistics(delay_environment):
    _, effects = delay_environment
    effects.cuda_available.return_value = True
    DelayData.execute(object(), 1)
    effects.empty_cache.assert_called_once_with()
    effects.ipc_collect.assert_called_once_with()
    effects.allocated_peak.assert_not_called()
    effects.cached_peak.assert_not_called()


@pytest.mark.parametrize("failure", ["collect", "cuda_available", "empty_cache", "ipc_collect"])
def test_cleanup_failure_warns_and_still_waits_and_returns_original(delay_environment, caplog, failure):
    clock, effects = delay_environment
    effects.cuda_available.return_value = True
    getattr(effects, failure).side_effect = RuntimeError("simulated cleanup error")
    data = object()
    assert DelayData.execute(data, 1).result[0] is data
    assert clock.now == pytest.approx(101.0)
    assert "simulated cleanup error" in caplog.text
    assert "继续等待" in caplog.text


class Cancelled(Exception):
    pass


def test_cancel_before_cleanup_prevents_memory_side_effects(delay_environment):
    clock, effects = delay_environment
    effects.cancel_check.side_effect = Cancelled("already cancelled")
    with pytest.raises(Cancelled):
        DelayData.execute(object(), 5)
    effects.collect.assert_not_called()
    effects.cuda_available.assert_not_called()
    assert clock.sleeps == []


def test_cancel_during_wait_stops_within_one_sleep_segment(delay_environment):
    clock, effects = delay_environment

    def cancel_when_elapsed():
        if clock.now >= 100.2:
            raise Cancelled("cancel during wait")

    effects.cancel_check.side_effect = cancel_when_elapsed
    with pytest.raises(Cancelled):
        DelayData.execute(object(), 100)
    assert 100.2 <= clock.now <= 100.3
    effects.collect.assert_called_once_with(2)


def test_cancel_after_deadline_is_checked_before_return(delay_environment, monkeypatch):
    clock, effects = delay_environment
    ticks = iter([100.0, 101.0])
    monkeypatch.setattr(workflow.time, "monotonic", lambda: next(ticks))
    effects.cancel_check.side_effect = [None, None, Cancelled("cancel after deadline")]
    with pytest.raises(Cancelled, match="after deadline"):
        DelayData.execute(object(), 1)
    assert clock.sleeps == []


def test_clock_advancing_past_deadline_never_requests_negative_sleep(delay_environment, monkeypatch):
    clock, _ = delay_environment
    ticks = iter([100.0, 100.95, 101.2])
    monkeypatch.setattr(workflow.time, "monotonic", lambda: next(ticks))
    DelayData.execute(object(), 1)
    assert clock.sleeps == pytest.approx([0.05])


def test_default_official_cache_skips_repeat_delay_and_downstream_submission(delay_environment):
    clock, effects = delay_environment
    key_type, cache_type = official_cache_types()
    key_type.get_immediate_node_signature.__globals__["nodes"].NODE_CLASS_MAPPINGS["Delay"] = DelayData
    graph = Graph(
        {
            "source": {"class_type": "Source", "inputs": {"file": "unchanged.mp4"}},
            "delay": {"class_type": "Delay", "inputs": {"input_data": ["source", 0], "delay_seconds": 1}},
            "submit": {"class_type": "Submit", "inputs": {"base_video": ["delay", 0]}},
        }
    )
    cache = cache_type(key_type)
    posts = []
    data = object()

    async def run_queues():
        for queue in (1, 2, 3):
            await cache.set_prompt(graph, ["source", "delay", "submit"], Fingerprints(queue))
            cache.clean_unused()
            for node_id in ("source", "delay", "submit"):
                if cache.get_local(node_id) is not None:
                    continue
                result = DelayData.execute(data, 1).result if node_id == "delay" else (data,)
                if node_id == "submit":
                    posts.append(queue)
                cache.set_local(node_id, result)
        return cache.get_local("delay")

    assert asyncio.run(run_queues())[0] is data
    assert posts == [1]
    assert clock.now == pytest.approx(101.0)
    effects.collect.assert_called_once_with(2)
