import ast
import asyncio
import hashlib
import itertools
from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import SimpleNamespace

SOURCE = Path(__file__).parents[2] / ".agents" / "sdk-reference" / "comfy_execution" / "caching.py"
SOURCE_SHA256 = "edc554b1348f4c5dae50c022b061399ab5be5e06872d73c5c1fedca9bba45ce2"


def official_cache_types():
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
