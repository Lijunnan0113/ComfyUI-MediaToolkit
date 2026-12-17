"""PromptBatchQueue 稳定指纹、局部随机与固定 SDK 缓存键回归。"""

import asyncio
import random

import pytest
from mediatoolkit.nodes.workflow.prompt_batch_queue import PromptBatchQueue

from tests.unit.test_video_ancestor_cache import official_cache_types, official_cache_types_with_hidden

BASE_INPUTS = {
    "prompt_text": "a\nb\nc\nd",
    "split_mode": "按行分割",
    "custom_separator": "---",
    "skip_blank": True,
    "strip_whitespace": True,
    "shuffle": False,
    "seed": 7,
    "prefix": "",
    "suffix": "",
    "min_chars": 0,
}
FIELD_CHANGES = [
    ("prompt_text", "中文第一行\n中文第二行"),
    ("split_mode", "按段落分割"),
    ("custom_separator", "::"),
    ("skip_blank", False),
    ("strip_whitespace", False),
    ("shuffle", True),
    ("seed", 8),
    ("prefix", "前"),
    ("suffix", "后"),
    ("min_chars", 1),
]


def _fingerprint(**overrides):
    return PromptBatchQueue.fingerprint_inputs(**{**BASE_INPUTS, **overrides})


@pytest.fixture(autouse=True)
def _restore_global_random_state():
    state = random.getstate()
    yield
    random.setstate(state)


@pytest.mark.parametrize("field,value", FIELD_CHANGES, ids=[field for field, _ in FIELD_CHANGES])
def test_fingerprint_changes_for_each_of_ten_inputs(field, value):
    base = _fingerprint()
    assert _fingerprint(**{field: value}) != base


def test_fingerprint_is_stable_and_omitted_defaults_equal_explicit():
    assert _fingerprint() == _fingerprint()
    omitted = PromptBatchQueue.fingerprint_inputs("hello", "按行分割")
    explicit = PromptBatchQueue.fingerprint_inputs(
        "hello", "按行分割", "---", True, True, False, 0, "", "", 0
    )
    assert omitted == explicit


def test_fingerprint_keeps_field_boundaries_language_newlines_and_types():
    assert _fingerprint(prompt_text="ab") != _fingerprint(prompt_text="a", prefix="b")
    assert _fingerprint(prompt_text="ab") != _fingerprint(prompt_text="a", suffix="b")
    assert _fingerprint(prefix="ab") != _fingerprint(prefix="a", suffix="b")
    assert _fingerprint(prompt_text="甲\n乙") != _fingerprint(prompt_text="甲", suffix="\n乙")
    assert _fingerprint(prompt_text="甲\\n乙") != _fingerprint(prompt_text="甲\n乙")
    assert _fingerprint(prompt_text="中文", custom_separator="|") != _fingerprint(
        prompt_text="中文|", custom_separator=""
    )
    assert _fingerprint(seed=1) != _fingerprint(seed="1")
    assert _fingerprint(min_chars=0) != _fingerprint(min_chars=False)
    assert _fingerprint(skip_blank=True) != _fingerprint(skip_blank=1)
    assert _fingerprint(prefix=None) != _fingerprint(prefix="")
    assert _fingerprint(prefix=None) != _fingerprint(prefix="None")


def test_fingerprint_handles_unresolved_link_none_for_all_fields():
    all_none = PromptBatchQueue.fingerprint_inputs(
        None, None, None, None, None, None, None, None, None, None
    )
    assert all_none == PromptBatchQueue.fingerprint_inputs(
        **{field: None for field in BASE_INPUTS}
    )
    assert all_none == PromptBatchQueue.fingerprint_inputs(
        None, None, None, None, None, None, None, None, None, None
    )
    assert _fingerprint(prefix=None) == _fingerprint(prefix=None)
    assert _fingerprint(prefix=None) != _fingerprint(prefix="")


def test_seeded_shuffle_is_deterministic_and_keeps_global_random_state():
    random.seed(123456)
    before = random.getstate()
    first = PromptBatchQueue.execute("a\nb\nc\nd", "按行分割", "---", True, True, True, 7, "", "", 0).result
    assert random.getstate() == before
    assert tuple(first[:2]) == (["d", "b", "a", "c"], 4)
    assert "随机种子: 7" in first[2]

    other_seed = PromptBatchQueue.execute("a\nb\nc\nd", "按行分割", "---", True, True, True, 8, "", "", 0).result
    assert random.getstate() == before
    assert other_seed[1] == 4

    again = PromptBatchQueue.execute("a\nb\nc\nd", "按行分割", "---", True, True, True, 7, "", "", 0).result
    assert again == first
    assert random.getstate() == before


def test_no_shuffle_max_seed_and_empty_result_leave_global_random_state():
    random.seed(98765)
    before = random.getstate()
    fixed = PromptBatchQueue.execute("a\nb\nc\nd", "按行分割", "---", True, True, False, 7, "", "", 0).result
    assert fixed[0] == ["a", "b", "c", "d"]
    assert random.getstate() == before

    max_seed = 0xFFFFFFFFFFFFFFFF
    first = PromptBatchQueue.execute("a\nb\nc\nd", "按行分割", "---", True, True, True, max_seed, "", "", 0).result
    assert random.getstate() == before
    second = PromptBatchQueue.execute("a\nb\nc\nd", "按行分割", "---", True, True, True, max_seed, "", "", 0).result
    assert second == first
    assert random.getstate() == before

    empty = PromptBatchQueue.execute("  \n  ", "按行分割", "---", True, True, True, 7, "", "", 0).result
    assert tuple(empty) == (["无有效提示词"], 0, "提示词列表为空")
    assert random.getstate() == before


@pytest.mark.parametrize(
    "args,expected",
    [
        (
            ("a\nb\nc\nd", "按行分割", "---", True, True, False, 0, "", "", 0),
            (
                ["a", "b", "c", "d"],
                4,
                "=== 提示词批量队列 ===\n分割方式: 按行分割\n提示词数量: 4\n随机顺序: 否\n"
                "✨ 工作流将自动运行 4 次\n每次运行使用一个提示词",
            ),
        ),
        (
            (" a \n \n bb \n ccc ", "按行分割", "---", True, True, False, 0, "<", ">", 2),
            (
                ["<bb>", "<ccc>"],
                2,
                "=== 提示词批量队列 ===\n分割方式: 按行分割\n提示词数量: 2\n随机顺序: 否\n"
                "最少字符数: 2\n前缀: <\n后缀: >\n✨ 工作流将自动运行 2 次\n每次运行使用一个提示词",
            ),
        ),
        (
            ("a::b::c::", "按分隔符分割", "::", True, True, False, 0, "", "", 0),
            (
                ["a", "b", "c"],
                3,
                "=== 提示词批量队列 ===\n分割方式: 按分隔符分割\n提示词数量: 3\n随机顺序: 否\n"
                "✨ 工作流将自动运行 3 次\n每次运行使用一个提示词",
            ),
        ),
        (
            ("a\n\nb\nc", "按段落分割", "---", True, True, False, 0, "", "", 0),
            (
                ["a", "b\nc"],
                2,
                "=== 提示词批量队列 ===\n分割方式: 按段落分割\n提示词数量: 2\n随机顺序: 否\n"
                "✨ 工作流将自动运行 2 次\n每次运行使用一个提示词",
            ),
        ),
        (
            (" a \n \n b ", "按行分割", "---", False, False, False, 0, "", "", 0),
            (
                [" a ", " ", " b "],
                3,
                "=== 提示词批量队列 ===\n分割方式: 按行分割\n提示词数量: 3\n随机顺序: 否\n"
                "✨ 工作流将自动运行 3 次\n每次运行使用一个提示词",
            ),
        ),
        (
            ("a\nb\nc\nd", "按行分割", "---", True, True, True, 7, "<", ">", 0),
            (
                ["<d>", "<b>", "<a>", "<c>"],
                4,
                "=== 提示词批量队列 ===\n分割方式: 按行分割\n提示词数量: 4\n随机顺序: 是\n"
                "随机种子: 7\n前缀: <\n后缀: >\n✨ 工作流将自动运行 4 次\n每次运行使用一个提示词",
            ),
        ),
    ],
    ids=["lines", "filter-prefix", "separator", "paragraph", "keep-blank", "shuffle-prefix"],
)
def test_split_filter_prefix_suffix_and_info_unchanged(args, expected):
    assert tuple(PromptBatchQueue.execute(*args).result) == expected


class _Producer:
    NOT_IDEMPOTENT = False

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"value": ("STRING", {})}, "optional": {}, "hidden": {}}


class _Graph:
    def __init__(self, nodes):
        self.nodes = nodes

    def has_node(self, node_id):
        return node_id in self.nodes

    def get_node(self, node_id):
        return self.nodes[node_id]


def _is_link(value):
    return isinstance(value, list) and len(value) == 2 and isinstance(value[0], str)


class _QueueFingerprints:
    def __init__(self, graph):
        self.graph = graph
        self.inputs = []
        self.digests = []

    async def get(self, node_id):
        node = self.graph.get_node(node_id)
        if node["class_type"] != "PromptBatchQueue":
            return False
        values = {key: (None if _is_link(value) else value) for key, value in node["inputs"].items()}
        digest = PromptBatchQueue.fingerprint_inputs(**values)
        self.inputs.append(values)
        self.digests.append(digest)
        return [digest]


def _prompt_graph(overrides=None, linked_prefix=None):
    inputs = {**BASE_INPUTS, **(overrides or {})}
    nodes = {"prompt": {"class_type": "PromptBatchQueue", "inputs": inputs}}
    if linked_prefix is not None:
        nodes["producer"] = {"class_type": "Producer", "inputs": {"value": linked_prefix}}
        inputs["prefix"] = ["producer", 0]
    return _Graph(nodes)


def _sdk_types():
    _, cache_type = official_cache_types()
    namespace = official_cache_types_with_hidden()
    namespace["nodes"].NODE_CLASS_MAPPINGS.update(
        {"PromptBatchQueue": PromptBatchQueue, "Producer": _Producer}
    )
    return namespace["CacheKeySetInputSignature"], cache_type


def _resolve_prompt_inputs(graph, node):
    resolved = {}
    for key, value in node["inputs"].items():
        if _is_link(value):
            resolved[key] = graph.get_node(value[0])["inputs"]["value"]
        else:
            resolved[key] = value
    return resolved


async def _simulate(key_type, cache_type, graphs, execution_order=("prompt",)):
    cache = cache_type(key_type)
    records = []
    for graph in graphs:
        fingerprints = _QueueFingerprints(graph)
        await cache.set_prompt(graph, list(execution_order), fingerprints)
        cache.clean_unused()
        executed = []
        outputs = {}
        for node_id in execution_order:
            cached = cache.get_local(node_id)
            if cached is not None:
                outputs[node_id] = cached
                continue
            executed.append(node_id)
            node = graph.get_node(node_id)
            if node_id == "prompt":
                result = PromptBatchQueue.execute(**_resolve_prompt_inputs(graph, node)).result
            else:
                result = node["inputs"]["value"]
            cache.set_local(node_id, result)
            outputs[node_id] = result
        records.append(
            {
                "executed": executed,
                "key": cache.cache_key_set.get_data_key("prompt"),
                "fingerprint_inputs": fingerprints.inputs,
                "fingerprint": fingerprints.digests[0],
                "prompt_output": outputs["prompt"],
            }
        )
    return records


def test_fixed_sdk_separates_fingerprint_full_key_and_simulated_executions():
    key_type, cache_type = _sdk_types()
    same = asyncio.run(_simulate(key_type, cache_type, [_prompt_graph(), _prompt_graph()]))
    assert [len(record["executed"]) for record in same] == [1, 0]
    assert same[0]["fingerprint"] == same[1]["fingerprint"] == _fingerprint()
    assert same[0]["key"] == same[1]["key"]
    expected = PromptBatchQueue.execute(**BASE_INPUTS).result
    assert same[0]["prompt_output"] == expected
    assert same[1]["prompt_output"] == expected

    for field, value in FIELD_CHANGES:
        records = asyncio.run(
            _simulate(key_type, cache_type, [_prompt_graph(), _prompt_graph(), _prompt_graph({field: value})])
        )
        assert [len(record["executed"]) for record in records] == [1, 0, 1], field
        assert records[2]["fingerprint"] != records[0]["fingerprint"], field
        assert records[2]["key"] != records[0]["key"], field
        expected = PromptBatchQueue.execute(**{**BASE_INPUTS, field: value}).result
        assert records[2]["prompt_output"] == expected, field


def test_fixed_sdk_link_uses_upstream_signature_when_fingerprint_sees_none():
    key_type, cache_type = _sdk_types()
    graphs = [
        _prompt_graph(linked_prefix="p"),
        _prompt_graph(linked_prefix="p"),
        _prompt_graph(linked_prefix="q"),
    ]
    records = asyncio.run(_simulate(key_type, cache_type, graphs, execution_order=("producer", "prompt")))
    assert [record["executed"] for record in records] == [
        ["producer", "prompt"],
        [],
        ["producer", "prompt"],
    ]
    assert all(record["fingerprint_inputs"][0]["prefix"] is None for record in records)
    assert records[0]["fingerprint"] == records[1]["fingerprint"] == records[2]["fingerprint"]
    assert records[0]["key"] == records[1]["key"] != records[2]["key"]
    assert records[0]["prompt_output"][0] == ["pa", "pb", "pc", "pd"]
    assert records[1]["prompt_output"] == records[0]["prompt_output"]
    assert records[2]["prompt_output"][0] == ["qa", "qb", "qc", "qd"]
