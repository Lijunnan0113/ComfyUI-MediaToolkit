import ast
import asyncio
import hashlib
import itertools
from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Dict, get_type_hints

SOURCE = Path(__file__).parents[2] / ".agents" / "sdk-reference" / "comfy_execution" / "caching.py"
SOURCE_SHA256 = "edc554b1348f4c5dae50c022b061399ab5be5e06872d73c5c1fedca9bba45ce2"


def official_cache_types(*, extra_nodes=None):
    source = SOURCE.read_bytes()
    assert hashlib.sha256(source).hexdigest() == SOURCE_SHA256
    names = {
        "CacheKeySet",
        "Unhashable",
        "to_hashable",
        "CacheKeySetInputSignature",
        "BasicCache",
    }
    tree = ast.parse(source)
    subset = ast.Module(
        body=[node for node in tree.body if getattr(node, "name", None) in names],
        type_ignores=[],
    )
    registry = {
        name: SimpleNamespace(NOT_IDEMPOTENT=name == "Submit") for name in ("Submit", "Fetch", "Relay", "Source")
    }
    registry.update(extra_nodes or {})
    namespace = {
        "asyncio": asyncio,
        "itertools": itertools,
        "ABC": ABC,
        "abstractmethod": abstractmethod,
        "Mapping": Mapping,
        "Sequence": Sequence,
        "DynamicPrompt": object,
        "nodes": SimpleNamespace(NODE_CLASS_MAPPINGS=registry),
        "include_unique_id_in_input": lambda _: False,
        "is_link": lambda value: isinstance(value, list) and len(value) == 2 and isinstance(value[0], str),
    }
    exec(compile(subset, str(SOURCE), "exec"), namespace)  # noqa: S102 - 固定 SHA256 的官方缓存类需要在模拟宿主中加载。
    return namespace["CacheKeySetInputSignature"], namespace["BasicCache"]


class Graph:
    def __init__(self, nodes):
        self.nodes = nodes

    def has_node(self, node_id):
        return node_id in self.nodes

    def get_node(self, node_id):
        return self.nodes[node_id]


class Fingerprints:
    def __init__(self, queue_number):
        self.queue_number = queue_number

    async def get(self, node_id):
        return self.queue_number if node_id == "relay" else False


async def simulate_queues(topology, cache_enabled=True):
    key_type, cache_type = official_cache_types()
    source = {"class_type": "Source", "inputs": {"file": "unchanged.mp4"}}
    submit = {"class_type": "Submit", "inputs": {"prompt": "same", "base_video": ["source", 0]}}
    fetch = {"class_type": "Fetch", "inputs": {"task_id": ["submit", 0]}}
    relay = {"class_type": "Relay", "inputs": {"selected": "video_1", "video_1": ["source", 0]}}
    if topology == "Submit→Fetch→Relay":
        relay["inputs"]["video_1"] = ["fetch", 0]
        execution_order = ["source", "submit", "fetch", "relay"]
    else:
        submit["inputs"]["base_video"] = ["relay", 0]
        execution_order = ["source", "relay", "submit"]
    graph = Graph({"source": source, "submit": submit, "fetch": fetch, "relay": relay})
    cache = cache_type(key_type)
    total_posts = 0
    posts_per_queue = []
    for queue in (1, 2, 3):
        await cache.set_prompt(graph, execution_order, Fingerprints(queue))
        cache.clean_unused()
        before = total_posts
        for node_id in execution_order:
            if cache_enabled and cache.get_local(node_id) is not None:
                continue
            if node_id == "relay" and queue == 1:
                break
            if node_id == "submit":
                total_posts += 1
            cache.set_local(node_id, ("unchanged-media",))
        posts_per_queue.append(total_posts - before)
    return posts_per_queue


def test_submit_fetch_relay_keeps_submit_cache_for_three_queues():
    assert asyncio.run(simulate_queues("Submit→Fetch→Relay")) == [1, 0, 0]


def test_relay_submit_reposts_after_confirmation_with_ancestor_fingerprint():
    assert asyncio.run(simulate_queues("Relay→Submit")) == [0, 1, 1]


def test_disabling_cache_cannot_guarantee_no_repeated_post():
    assert asyncio.run(simulate_queues("Submit→Fetch→Relay", False)) == [1, 1, 1]
    assert asyncio.run(simulate_queues("Relay→Submit", False)) == [0, 1, 1]


def test_not_idempotent_contract_is_bound_to_real_payable_nodes():
    """审计 T4：付费防重契约须绑定真实节点类与官方缓存桥接，不得停留在假注册表模拟。

    官方 CacheKeySetInputSignature（caching.py:118）在 `class_def.NOT_IDEMPOTENT` 为真时
    把 node_id 并入签名，防止缓存命中吞掉付费 POST。V3 ComfyNode 的 NOT_IDEMPOTENT
    classproperty 从 define_schema() 的 not_idempotent 派生（_io.py:2382）。本用例对
    真实节点断言 schema 与桥接属性一致；从 schema 删除 not_idempotent=True 时本用例失败。
    """
    from mediatoolkit.nodes.video.h3_regeneration import (
        FetchH3Regeneration,
        SubmitH3FirstFrameRegeneration,
        SubmitH3ReferenceRegeneration,
        SubmitH3TextRegeneration,
    )
    from mediatoolkit.nodes.video.select_video_with_confirmation import SelectVideoWithConfirmation

    payable = [
        SubmitH3TextRegeneration,
        SubmitH3FirstFrameRegeneration,
        SubmitH3ReferenceRegeneration,
        FetchH3Regeneration,
        SelectVideoWithConfirmation,
    ]
    for node_class in payable:
        assert node_class.GET_SCHEMA().not_idempotent, node_class.__name__
        assert node_class.NOT_IDEMPOTENT, node_class.__name__

    # 官方缓存签名逻辑读取的正是这两个桥接面：把真实类放进官方注册表后，
    # include_unique_id_in_input 能经 INPUT_TYPES 桥接完成解析（V3 hidden 声明）。
    key_type, _cache_type = official_cache_types()
    namespace = key_type.get_immediate_node_signature.__globals__
    original_mapping = namespace["nodes"].NODE_CLASS_MAPPINGS
    try:
        namespace["nodes"].NODE_CLASS_MAPPINGS = {cls.__name__: cls for cls in payable}
        for node_class in payable:
            assert node_class.NOT_IDEMPOTENT
            hidden = node_class.INPUT_TYPES().get("hidden", {})
            assert isinstance(hidden, dict)
    finally:
        namespace["nodes"].NODE_CLASS_MAPPINGS = original_mapping


def official_cache_types_with_hidden():
    """加载官方缓存类与 include_unique_id_in_input（含模块级缓存声明）。"""
    source = SOURCE.read_bytes()
    assert hashlib.sha256(source).hexdigest() == SOURCE_SHA256
    names = {
        "NODE_CLASS_CONTAINS_UNIQUE_ID",
        "include_unique_id_in_input",
        "CacheKeySet",
        "Unhashable",
        "to_hashable",
        "CacheKeySetInputSignature",
    }
    tree = ast.parse(source)
    body = []
    for node in tree.body:
        name = getattr(node, "name", None)
        if name is None and isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            name = node.target.id
        if name in names:
            body.append(node)
    namespace = {
        "asyncio": asyncio,
        "itertools": itertools,
        "ABC": ABC,
        "abstractmethod": abstractmethod,
        "Mapping": Mapping,
        "Sequence": Sequence,
        "Dict": Dict,
        "nodes": SimpleNamespace(NODE_CLASS_MAPPINGS={}),
        "is_link": lambda value: isinstance(value, list) and len(value) == 2 and isinstance(value[0], str),
    }
    exec(compile(ast.Module(body=body, type_ignores=[]), str(SOURCE), "exec"), namespace)  # noqa: S102
    return namespace


def test_sdk_cache_module_annotations_resolve():
    # 主动求值，确保延迟解析注解的 Python 版本也能发现提取代码时遗漏的导入。
    module = ModuleType("sdk_cache")
    vars(module).update(official_cache_types_with_hidden())
    assert get_type_hints(module)["NODE_CLASS_CONTAINS_UNIQUE_ID"] == Dict[str, bool]


class _NodeGraph:
    def __init__(self, nodes):
        self._nodes = nodes

    def has_node(self, node_id):
        return node_id in self._nodes

    def get_node(self, node_id):
        return self._nodes[node_id]


class _NoChange:
    async def get(self, node_id):
        return False


async def _immediate_signature(namespace, node_class, node_id):
    key_type = namespace["CacheKeySetInputSignature"]
    graph = _NodeGraph({node_id: {"class_type": node_class.__name__, "inputs": {"prompt": "same"}}})
    cache = key_type(graph, [node_id], _NoChange())
    return await cache.get_immediate_node_signature(graph, node_id, {})


def test_v3_hidden_and_not_idempotent_cache_signature_behavior():
    """固定 SDK 行为：V3 INPUT_TYPES() hidden 值为元组，include_unique_id_in_input 返回 False；
    node_id 并入签名来自 not_idempotent=True；签名输入仅包含图的显式 inputs。"""
    from mediatoolkit.nodes.image.generate_image_by_api import GenerateImageByAPI
    from mediatoolkit.nodes.video.h3_regeneration import (
        FetchH3Regeneration,
        SubmitH3FirstFrameRegeneration,
        SubmitH3ReferenceRegeneration,
        SubmitH3TextRegeneration,
    )
    from mediatoolkit.nodes.video.select_video_with_confirmation import SelectVideoWithConfirmation

    namespace = official_cache_types_with_hidden()
    real = [
        SubmitH3TextRegeneration,
        SubmitH3FirstFrameRegeneration,
        SubmitH3ReferenceRegeneration,
        FetchH3Regeneration,
        SelectVideoWithConfirmation,
        GenerateImageByAPI,
    ]
    namespace["nodes"].NODE_CLASS_MAPPINGS = {cls.__name__: cls for cls in real}
    try:
        assert all(namespace["include_unique_id_in_input"](cls.__name__) is False for cls in real)
        for node_class in real:
            signature = asyncio.run(_immediate_signature(namespace, node_class, "node-7"))
            expected = [node_class.__name__, False]
            if node_class is not GenerateImageByAPI:
                expected.append("node-7")
            expected.append(("prompt", "same"))
            assert signature == expected, node_class.__name__
    finally:
        namespace["nodes"].NODE_CLASS_MAPPINGS = {}

    class V1Shape:
        @classmethod
        def INPUT_TYPES(cls):
            return {"hidden": {"unique_id": "UNIQUE_ID"}}

    namespace["nodes"].NODE_CLASS_MAPPINGS = {"V1Shape": V1Shape}
    assert namespace["include_unique_id_in_input"]("V1Shape") is True
