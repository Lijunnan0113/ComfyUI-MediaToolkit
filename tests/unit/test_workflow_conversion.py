import copy
import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("convert_workflow", ROOT / "tools/convert_workflow.py")
converter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(converter)


@pytest.mark.parametrize("gamma", [True, False])
def test_e02_positional_widgets_preserve_following_parameters(gamma):
    original = {
        "version": 0.4,
        "nodes": [
            {
                "id": 3,
                "type": "WhiteBalanceNode",
                "widgets_values": [6, 0.15, gamma, False, True, "242 242 242"],
                "properties": {"Node name for S&R": "WhiteBalanceNode"},
            }
        ],
        "links": [],
    }
    before = copy.deepcopy(original)
    result, report = converter.convert(original)
    node = result["nodes"][0]
    assert node["type"] == "MediaToolkit_ComputeWhiteBalance"
    assert node["widgets_values"] == [6, 0.15, False, True, "242 242 242"]
    assert original == before and report["converted"] == ["3"]


def test_e02_connected_widget_slot_indices_are_rebuilt():
    source = {
        "version": 1,
        "nodes": [
            {
                "id": 7,
                "type": "WhiteBalanceNode",
                "widgets_values": [6, 0.15, True, False, True, ""],
                "inputs": [
                    {"name": "source_image"},
                    {"name": "linearize_gamma", "link": None},
                    {"name": "use_preset", "link": 9},
                ],
            }
        ],
        "links": [[9, 1, 0, 7, 2, "BOOLEAN"]],
    }
    result, _ = converter.convert(source)
    assert [s["name"] for s in result["nodes"][0]["inputs"]] == ["source_image", "use_preset"]
    assert result["links"][0][4] == 1
    source["links"][0][4] = 1
    with pytest.raises(ValueError, match="外部连线"):
        converter.convert(source)


def test_api_prompt_uses_keys_and_preserves_links_output_order():
    source = {
        "10": {
            "class_type": "WhiteBalanceNode",
            "inputs": {
                "source_image": ["2", 0],
                "num_patches": 6,
                "sample_shrink": 0.15,
                "linearize_gamma": False,
                "use_preset": False,
                "custom_ref_values": "",
            },
        },
        "12": {
            "class_type": "WhiteBalanceCorrectorNode",
            "inputs": {"image": ["2", 0], "white_balance_matrix": ["10", 0]},
        },
        "99": {"class_type": "SaveImage", "inputs": {"images": ["12", 0]}},
    }
    result, report = converter.convert(source)
    assert "linearize_gamma" not in result["10"]["inputs"]
    assert result["10"]["inputs"]["use_preset"] is False
    assert result["12"]["inputs"]["white_balance_matrix"] == ["10", 0]
    assert report["untouched"] == ["SaveImage"] and report["warnings"]
    assert source["10"]["class_type"] == "WhiteBalanceNode"


def test_api_prompt_rejects_linked_linearize_gamma_instead_of_silently_dropping():
    source = {
        "10": {
            "class_type": "WhiteBalanceNode",
            "inputs": {
                "source_image": ["2", 0],
                "num_patches": 6,
                "sample_shrink": 0.15,
                "linearize_gamma": ["7", 0],
                "use_preset": False,
            },
        },
        "12": {"class_type": "WhiteBalanceCorrectorNode", "inputs": {"image": ["2", 0], "white_balance_matrix": ["10", 0]}},
    }
    with pytest.raises(ValueError, match="外部连线"):
        converter.convert(source)
    assert source["10"]["inputs"]["linearize_gamma"] == ["7", 0]


def test_unknown_matrix_is_rejected_without_guessed_fields():
    source = {
        "3": {
            "class_type": "ColorCorrectorNode",
            "inputs": {"correction_matrix": json.dumps({"matrix": [[1, 0, 0], [0, 1, 0], [0, 0, 1]], "poly_order": 1})},
        }
    }
    with pytest.raises(ValueError):
        converter.convert(source)
    assert "schema_version" not in json.loads(source["3"]["inputs"]["correction_matrix"])


@pytest.mark.parametrize(
    "source",
    [
        {"version": 2, "nodes": []},
        {"version": 1, "nodes": [], "definitions": {"subgraphs": [{}]}},
        {"version": 1, "nodes": [{"type": "WhiteBalanceNode", "id": 1, "widgets_values": [1]}]},
    ],
)
def test_unsupported_or_ambiguous_layout_is_not_guessed(source):
    with pytest.raises(ValueError):
        converter.convert(source)


def test_converter_preserves_source_and_refuses_overwrite(tmp_path):
    source = tmp_path / "old.json"
    destination = tmp_path / "new.json"
    source.write_text(
        json.dumps(
            {"version": 0.4, "nodes": [{"id": 1, "type": "MaxIntNode", "widgets_values": [10, 20]}], "links": []}
        ),
        encoding="utf-8",
    )
    original = source.read_bytes()
    report = converter.convert_file(source, destination)
    assert source.read_bytes() == original and report["source_sha256"] == hashlib.sha256(original).hexdigest()
    assert json.loads(destination.read_text())["nodes"][0]["widgets_values"] == [10, 20]
    with pytest.raises(FileExistsError):
        converter.convert_file(source, destination)
    with pytest.raises(FileExistsError):
        converter.convert_file(source, source)
