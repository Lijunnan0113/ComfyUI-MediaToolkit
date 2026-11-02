import math
from numbers import Integral, Real


def validate_parameters(node_class, values):
    for field in node_class.define_schema().inputs:
        if field.id not in values:
            continue
        value = values[field.id]
        kind = field.io_type
        if value is None and field.optional and kind not in ("INT", "FLOAT", "BOOLEAN", "STRING", "COMBO"):
            continue
        label = field.display_name or field.id
        if kind == "INT":
            if isinstance(value, bool) or not isinstance(value, Integral):
                raise ValueError(f"{label}必须是整数")
        elif kind == "FLOAT":
            if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(value):
                raise ValueError(f"{label}必须是有限数值")
        elif kind == "BOOLEAN" and not isinstance(value, bool):
            raise ValueError(f"{label}必须是布尔值")
        elif kind == "STRING" and not isinstance(value, str):
            raise ValueError(f"{label}必须是文本")
        elif kind == "COMBO" and field.options is not None and value not in field.options:
            raise ValueError(f"{label}必须从已声明选项中选择")
        if kind in ("INT", "FLOAT"):
            lower, upper = getattr(field, "min", None), getattr(field, "max", None)
            if lower is not None and value < lower or upper is not None and value > upper:
                raise ValueError(f"{label}超出允许范围 [{lower}, {upper}]")
