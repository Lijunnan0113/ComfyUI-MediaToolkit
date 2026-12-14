import copy
import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
MIGRATED_IDS = {
    "StringConcatenator": "MediaToolkit_ConcatenateStrings",
    "DelayNode": "MediaToolkit_DelayData",
    "MaskOneDetector": "MediaToolkit_DetectWhiteMaskPixel",
    "MaskImageExtractor": "MediaToolkit_CreateRGBAFromMask",
}
CYCLIST_IDS = (
    "CyclistLoopStart",
    "CyclistLoopEnd",
    "CyclistLoopCondition",
    "CyclistVariableSet",
    "CyclistVariableGet",
    "CyclistDataAccumulator",
    "CyclistNestedLoopStart",
)


@pytest.fixture
def converter():
    spec = importlib.util.spec_from_file_location("legacy_utilities_converter", ROOT / "tools/convert_workflow.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def ui_workflow():
    return {
        "version": 0.4,
        "nodes": [
            {
                "id": 10,
                "type": "StringConcatenator",
                "widgets_values": ["左", "右", " / "],
                "inputs": [
                    {"name": "string1", "type": "STRING", "widget": {"name": "string1"}, "link": 100},
                    {"name": "string2", "type": "STRING", "widget": {"name": "string2"}, "link": None},
                    {"name": "separator", "type": "STRING", "widget": {"name": "separator"}, "link": 101},
                ],
                "outputs": [{"name": "concatenated_string", "type": "STRING", "slot_index": 0, "links": [102]}],
                "properties": {"Node name for S&R": "StringConcatenator"},
            },
            {
                "id": 11,
                "type": "DelayNode",
                "widgets_values": [5],
                "inputs": [
                    {"name": "input_data", "type": "*", "link": 102},
                    {"name": "delay_seconds", "type": "INT", "widget": {"name": "delay_seconds"}, "link": 103},
                ],
                "outputs": [{"name": "output_data", "type": "*", "slot_index": 0, "links": [104]}],
            },
            {
                "id": 12,
                "type": "MaskOneDetector",
                "widgets_values": [],
                "inputs": [{"name": "mask", "type": "MASK", "link": 105}],
                "outputs": [{"name": "result", "type": "INT", "slot_index": 0, "links": [106]}],
            },
            {
                "id": 13,
                "type": "MaskImageExtractor",
                "widgets_values": [],
                "inputs": [
                    {"name": "image", "type": "IMAGE", "link": 107},
                    {"name": "mask", "type": "MASK", "link": 108},
                ],
                "outputs": [{"name": "rgba_image", "type": "IMAGE", "slot_index": 0, "links": [109]}],
            },
        ],
        "links": [
            [100, 1, 0, 10, 0, "STRING"],
            [101, 1, 1, 10, 2, "STRING"],
            [102, 10, 0, 11, 0, "STRING"],
            [103, 1, 2, 11, 1, "INT"],
            [104, 11, 0, 20, 0, "STRING"],
            [105, 2, 1, 12, 0, "MASK"],
            [106, 12, 0, 20, 1, "INT"],
            [107, 2, 0, 13, 0, "IMAGE"],
            [108, 2, 1, 13, 1, "MASK"],
            [109, 13, 0, 20, 2, "IMAGE"],
        ],
    }


@pytest.fixture
def api_prompt():
    return {
        "10": {
            "class_type": "StringConcatenator",
            "inputs": {"separator": " / ", "string2": "右", "string1": ["1", 2]},
        },
        "11": {"class_type": "DelayNode", "inputs": {"delay_seconds": 5, "input_data": ["10", 0]}},
        "12": {"class_type": "MaskOneDetector", "inputs": {"mask": ["2", 1]}},
        "13": {"class_type": "MaskImageExtractor", "inputs": {"mask": ["2", 1], "image": ["2", 0]}},
        "20": {
            "class_type": "ExternalSink",
            "inputs": {"rgba": ["13", 0], "white_detected": ["12", 0], "delayed": ["11", 0]},
        },
    }


@pytest.mark.parametrize("version", [0.4, 1.0])
def test_ui_preserves_widget_values_connected_slots_and_output_indices(converter, ui_workflow, version):
    ui_workflow["version"] = version
    before = copy.deepcopy(ui_workflow)
    result, report = converter.convert(ui_workflow)
    for old_node, new_node in zip(before["nodes"], result["nodes"], strict=True):
        assert new_node["type"] == MIGRATED_IDS[old_node["type"]]
        assert new_node["widgets_values"] == old_node["widgets_values"]
        assert new_node["inputs"] == old_node["inputs"]
        assert new_node["outputs"] == old_node["outputs"]
    assert result["links"] == before["links"]
    assert result["nodes"][0]["properties"]["Node name for S&R"] == "MediaToolkit_ConcatenateStrings"
    assert report["converted"] == ["10", "11", "12", "13"]
    assert report["untouched"] == []
    assert ui_workflow == before


@pytest.mark.parametrize("wrapped", [False, True])
def test_api_preserves_input_keys_link_output_indices_and_external_consumers(converter, api_prompt, wrapped):
    source = {"prompt": api_prompt} if wrapped else api_prompt
    before = copy.deepcopy(source)
    result, report = converter.convert(source)
    converted_prompt = result["prompt"] if wrapped else result
    for node_id, old_node in api_prompt.items():
        expected_class = MIGRATED_IDS.get(old_node["class_type"], old_node["class_type"])
        assert converted_prompt[node_id]["class_type"] == expected_class
        assert converted_prompt[node_id]["inputs"] == old_node["inputs"]
    assert report["converted"] == ["10", "11", "12", "13"]
    assert report["untouched"] == ["ExternalSink"]
    assert source == before


@pytest.mark.parametrize("separator", ["", " / ", "\n"])
def test_string_separator_is_preserved_in_both_formats(converter, ui_workflow, api_prompt, separator):
    ui_workflow["nodes"][0]["widgets_values"][2] = separator
    api_prompt["10"]["inputs"]["separator"] = separator
    converted_ui, _ = converter.convert(ui_workflow)
    converted_api, _ = converter.convert(api_prompt)
    assert converted_ui["nodes"][0]["widgets_values"] == ["左", "右", separator]
    assert converted_api["10"]["inputs"]["separator"] == separator


@pytest.mark.parametrize("document_kind", ["ui", "api"])
def test_delay_and_rgba_semantic_changes_are_reported(converter, ui_workflow, api_prompt, document_kind):
    source = ui_workflow if document_kind == "ui" else api_prompt
    _, report = converter.convert(source)
    assert any("DelayNode" in warning and "统计" in warning and "缓存" in warning for warning in report["warnings"])
    assert any("MaskImageExtractor" in warning and "半透明" in warning for warning in report["warnings"])


@pytest.mark.parametrize("document_kind", ["ui", "api"])
def test_all_seven_excluded_cyclist_nodes_are_preserved_and_reported(converter, document_kind):
    if document_kind == "ui":
        source = {
            "version": 0.4,
            "nodes": [
                {"id": i, "type": old_id, "widgets_values": ["scope", 3], "properties": {"custom": "kept"}}
                for i, old_id in enumerate(CYCLIST_IDS, 1)
            ],
            "links": [[1, 1, 0, 2, 0, "STRING"]],
        }
    else:
        source = {
            str(i): {"class_type": old_id, "inputs": {"loop_id": "scope", "data": ["1", 0]}}
            for i, old_id in enumerate(CYCLIST_IDS, 1)
        }
    before = copy.deepcopy(source)
    result, report = converter.convert(source)
    assert result == before
    assert source == before
    assert report["converted"] == []
    assert report["untouched"] == list(CYCLIST_IDS)
    assert any("保留" in warning and "兼容" in warning for warning in report["warnings"])


@pytest.mark.parametrize(
    ("old_id", "widgets"),
    [("StringConcatenator", []), ("DelayNode", []), ("MaskOneDetector", [1]), ("MaskImageExtractor", [1])],
)
def test_ambiguous_legacy_utility_widget_layouts_are_rejected(converter, old_id, widgets):
    source = {"version": 0.4, "nodes": [{"id": 1, "type": old_id, "widgets_values": widgets}], "links": []}
    before = copy.deepcopy(source)
    with pytest.raises(ValueError, match="控件位置布局"):
        converter.convert(source)
    assert source == before


def test_white_background_api_delay_path_keeps_five_seconds_and_passthrough_output(converter):
    source = {
        "574": {"class_type": "HAIGC_Layer", "inputs": {}},
        "1119": {"class_type": "DelayNode", "inputs": {"delay_seconds": 5, "input_data": ["574", 0]}},
        "1068": {"class_type": "easy forLoopEnd", "inputs": {"initial_value1": ["1119", 0]}},
    }
    before = copy.deepcopy(source)
    result, report = converter.convert(source)
    assert result["1119"] == {
        "class_type": "MediaToolkit_DelayData",
        "inputs": {"delay_seconds": 5, "input_data": ["574", 0]},
    }
    assert result["1068"] == before["1068"]
    # 2026-12-13-migrate-haigc-psd：HAIGC_Layer 已入 manifest，转换器按新契约映射为构建PSD图层数据。
    assert result["574"] == {"class_type": "MediaToolkit_BuildPSDLayers", "inputs": {}}
    assert report["converted"] == ["574", "1119"]
    assert report["untouched"] == ["easy forLoopEnd"]
    assert source == before


def test_converting_all_four_utility_nodes_preserves_original_file(converter, ui_workflow, tmp_path):
    source = tmp_path / "legacy_utilities.json"
    destination = tmp_path / "migrated_utilities.json"
    source.write_text(json.dumps(ui_workflow, ensure_ascii=False), encoding="utf-8")
    original = source.read_bytes()
    report = converter.convert_file(source, destination)
    assert source.read_bytes() == original
    assert report["source_sha256"] == hashlib.sha256(original).hexdigest()
    assert report["converted"] == ["10", "11", "12", "13"]
    result = json.loads(destination.read_text(encoding="utf-8"))
    assert [node["type"] for node in result["nodes"]] == list(MIGRATED_IDS.values())
    assert result["links"] == ui_workflow["links"]
    assert [node["widgets_values"] for node in result["nodes"]] == [
        node["widgets_values"] for node in ui_workflow["nodes"]
    ]