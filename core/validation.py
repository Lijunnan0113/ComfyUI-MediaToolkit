import math
from numbers import Integral, Real

WIDGET_KINDS = ("INT", "FLOAT", "BOOLEAN", "STRING", "COMBO")


def validate_parameters(node_class, values):
    for field in node_class.define_schema().inputs:
        if field.id not in values:
            continue
        value = values[field.id]
        kind = field.io_type
        label = field.display_name or field.id
        # widget 标量校验先行：任一非法参数在触碰媒体输入与模型资源前就该报错
        # （test_threshold_api_range_is_checked_before_model_resource_access 锁定该顺序）。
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
        # 审查 M5：必填媒体类输入（IMAGE/MASK/VIDEO/AUDIO 等）为 None 时，旧逻辑放行到
        # 节点主体并以裸 AttributeError 崩溃；此处显式给出可理解的中文错误。
        # AnyType（io_type '*'）按契约保留任意对象（含 None）透传（DelayData 语义）。
        if value is None and not field.optional and kind not in WIDGET_KINDS and kind != "*":
            raise ValueError(
                f"{label}输入为 None：上游节点输出了空值（如缺图/缺掩码路径），"
                "请检查上游输出或改接可选输入"
            )
        if value is None and field.optional and kind not in WIDGET_KINDS:
            continue
        if kind not in WIDGET_KINDS and value is not None:
            continue
