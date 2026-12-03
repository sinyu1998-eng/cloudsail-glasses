"""CloudSail 商业语言引擎（Business Language Engine）。

对外统一品牌，内部可插拔：规则 / 自建端点 / 任意兼容推理端点 / 未来自有微调模型。
业务代码只依赖 understand() 与 ACTIONS，不感知任何模型供应商。
"""
from .blm import (  # noqa: F401
    BRAND,
    ACTIONS,
    ACTION_LABELS,
    normalize_action,
    understand,
    engine_label,
    public_status,
    prompt_for,
)
