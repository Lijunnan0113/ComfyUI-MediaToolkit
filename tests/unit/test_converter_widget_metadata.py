import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]


def converter_module():
    spec = importlib.util.spec_from_file_location("review_workflow_converter", ROOT / "tools" / "convert_workflow.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def white_balance_workflow(slots):
    return {
        "version": 0.4,
        "nodes": [
            {
                "id": 7,
                "type": "WhiteBalanceNode",
                "widgets_values": [6, 0.15, False, False, True, "custom"],
                "inputs": slots,
            }
        ],
        "links": [],
    }


@pytest.mark.parametrize(
    "slot",
    [
        {"name": "linearize_gamma", "widget": {"name": "use_preset"}, "link": None},
        {"name": "unknown_label", "widget": {"name": "linearize_gamma"}, "link": None},
    ],
)
def test_converter_rejects_ambiguous_input_and_widget_name_metadata(slot):
    original = white_balance_workflow([{"name": "source_image", "link": None}, slot])
    with pytest.raises(ValueError, match="名称|控件"):
        converter_module().convert(original)
    assert original["nodes"][0]["inputs"][1] is slot


def test_converter_e02_preserves_widget_values_and_shifts_later_connected_slot():
    original = white_balance_workflow(
        [
            {"name": "source_image", "link": 1},
            {"name": "linearize_gamma", "widget": {"name": "linearize_gamma"}, "link": None},
            {"name": "use_preset", "widget": {"name": "use_preset"}, "link": 2},
        ]
    )
    original["links"] = [[1, 1, 0, 7, 0, "IMAGE"], [2, 2, 0, 7, 2, "BOOLEAN"]]
    result, _ = converter_module().convert(original)
    assert result["nodes"][0]["widgets_values"] == [6, 0.15, False, True, "custom"]
    assert result["nodes"][0]["inputs"][1]["name"] == "use_preset"
    assert result["links"][1][4] == 1
    assert original["nodes"][0]["widgets_values"] == [6, 0.15, False, False, True, "custom"]
    assert original["links"][1][4] == 2
