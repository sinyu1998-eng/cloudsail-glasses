"""CloudSail 商业语言引擎 / Business Language Engine (BLE)

分层说明（这是「自己的商业语言模型」可落地的真实形态，不是套壳）：

  L0 品牌层   —— 对外只有 CloudSail / 云帆，任何供应商名都不得出现在响应与界面里
  L1 语义层   —— 自有的商业领域词典、意图 schema、动作白名单、业务规则（核心资产）
  L2 推理层   —— 可插拔 provider：规则 / 自建端点 / 任意兼容端点 / 未来自有微调权重
  L3 语料层   —— 每轮真实指令自动落盘，为将来自有模型微调积累可审计语料

真正属于公司的是 L1 + L3；L2 只是可替换的推理后端，换供应商不改任何业务代码。
"""
import json
import os
import time
import urllib.request
from pathlib import Path

# ---------------------------------------------------------------- L0 品牌层
BRAND = {
    "name": "云帆商业语言引擎",
    "short": "云帆",
    "en": "CloudSail Business Language Engine",
    "code": "CS-BLE",
    "version": "0.1",
}

ENGINE_LABEL = "云帆商业引擎"          # 对外唯一可见的引擎名
ENGINE_LABEL_ONLINE = "云帆商业引擎 · 增强模式"

# ---------------------------------------------------------------- L1 语义层
# 动作 schema：对外中性命名。旧名只作为输入别名，绝不出现在响应里。
ACTIONS = {
    "business.task": "业务办理：把口述需求转为一条可执行业务任务",
    "system.status": "系统查阅：只读查看当前工作状态",
    "system.test": "自检：运行预置检查",
    "copilot.quote": "报价：从订单与价格表取数生成报价",
    "copilot.advice": "现场建议：结合订单与知识库给出建议",
    "copilot.negotiate": "谈判辅助：给出话术与让价边界",
}

ACTION_LABELS = {
    "business.task": "业务办理",
    "system.status": "状态查阅",
    "system.test": "系统自检",
    "copilot.quote": "报价",
    "copilot.advice": "现场建议",
    "copilot.negotiate": "谈判辅助",
}

# 旧名 → 新名。用于兼容历史数据与旧客户端，只进不出。
_ALIASES = {
    "agent.task": "business.task",
    "git.status": "system.status",
    "tests.run": "system.test",
}


def normalize_action(action) -> str:
    a = str(action or "").strip()
    a = _ALIASES.get(a, a)
    return a if a in ACTIONS else "business.task"


def action_label(action) -> str:
    return ACTION_LABELS.get(normalize_action(action), "业务办理")


# 自有商业领域词典 —— 跨境贸易 / 柔性定制场景的语义资产。
# 这是护城河：通用模型不懂「低于成本价要审批」「MOQ 与交期联动」，
# 但我们的语义层懂，而且这部分完全不依赖任何外部模型。
DOMAIN_LEXICON = {
    "报价": ["报价", "价格", "价钱", "报个价", "定价", "调价", "涨价", "降价", "折扣", "quote", "pricing"],
    "订单": ["订单", "下单", "接单", "交期", "出货", "发货", "逾期", "超期", "order", "delivery"],
    "产能": ["产能", "排产", "产线", "档期", "开工", "capacity", "moq", "起订量"],
    "验货": ["验货", "质检", "抽检", "拍照", "取证", "瑕疵", "次品", "inspection", "qc"],
    "客户": ["客户", "买家", "询盘", "跟进", "回复", "谈判", "客户资质", "buyer"],
    "成本": ["成本", "亏本", "毛利", "利润", "底价", "保本", "margin", "cost"],
    "定制": ["定制", "打样", "样品", "oem", "odm", "贴牌", "白牌", "印花", "绣标"],
}

# 意图规则：命中词典即得到确定性结论，不经过任何模型。
# 顺序即优先级。每条都是「业务规则」，可审计、可解释、可复现。
_INTENT_RULES = [
    ("copilot.quote", ["报价", "报个价", "给个价", "quote", "调价", "涨价", "降价", "改价格"]),
    ("copilot.negotiate", ["谈判", "让价", "还价", "底价", "话术", "怎么回", "怎么谈"]),
    ("copilot.advice", ["建议", "怎么看", "该不该", "合不合理", "有没有问题", "帮我看"]),
    ("system.status", ["仓库状态", "运行状态", "系统状态", "git status", "看仓库"]),
    ("system.test", ["跑测试", "跑一下测试", "pytest", "自检"]),
    # 编程类：口述里带「并跑测试」时主意图仍是业务办理，不能只跑自检
    ("business.task", ["写代码", "编程", "写个", "做个", "改一下", "重构", "修复", "实现",
                        "开发", "优化", "加一个", "加个", "帮我做", "帮我改"]),
]


def _rule_understand(text: str) -> dict:
    low = text.lower()
    for action, words in _INTENT_RULES:
        if any(w in text or w in low for w in words):
            return {"action": action, "task": text[:200]}
    return {"action": "business.task", "task": text[:200]}


def domain_hits(text: str) -> list:
    """返回命中的商业域，用于语料标注与后续微调分层。"""
    low = text.lower()
    return [d for d, words in DOMAIN_LEXICON.items()
            if any(w in text or w in low for w in words)]


# ---------------------------------------------------------------- L2 推理层
# 统一使用中性环境变量 CS_*；兼容旧变量，但旧变量值永不下发到前端。
LLM_KEY = os.getenv("CS_LLM_KEY", "").strip() or os.getenv("LLM_KEY", "").strip()
LLM_BASE = (os.getenv("CS_LLM_BASE", "").strip()
            or os.getenv("LLM_BASE", "").strip()).rstrip("/")
LLM_MODEL = os.getenv("CS_LLM_MODEL", "").strip() or os.getenv("LLM_MODEL", "").strip()
LLM_TIMEOUT = float(os.getenv("CS_LLM_TIMEOUT", "12") or 12)
# 三者齐备才启用外部推理；否则一律走自有本地语义引擎（完全离线）。
LLM_READY = bool(LLM_KEY and LLM_BASE and LLM_MODEL)
if LLM_READY is False:
    LLM_KEY = ""


def prompt_for() -> str:
    """系统提示词由自有动作 schema 生成 —— 动作定义只维护一份。"""
    lines = ["你是云帆商业语言引擎的意图解析器。用户口述一句业务需求，你只输出一个 JSON 对象，不要解释。",
             "可选 action 只能是：" + "、".join(ACTIONS.keys()),
             'JSON 格式：{"action":"business.task","task":"简短明确的任务描述"}',
             "要求：task 保留真实意图与关键名词（产品名、数量、客户、百分比），不超过 200 字；",
             "不要编造数字；不确定的一律归为 business.task。"]
    return "\n".join(lines)


class _CompatibleEndpoint:
    """任意 LLM 兼容推理端点（自建 / 私有云 / 第三方均可），可随时替换。"""

    def infer(self, text: str):
        if not LLM_KEY:
            return None
        body = {
            "model": LLM_MODEL,
            "messages": [
                {"role": "system", "content": prompt_for()},
                {"role": "user", "content": text},
            ],
            "temperature": 0,
            "response_format": {"type": "json_object"},
        }
        headers = {"Content-Type": "application/json",
                   "Authorization": "Bearer " + LLM_KEY}
        for attempt in (0, 1):
            if attempt:  # 兼容不支持 response_format 的端点
                body.pop("response_format", None)
            try:
                req = urllib.request.Request(
                    LLM_BASE + "/chat/completions",
                    data=json.dumps(body).encode("utf-8"),
                    headers=headers, method="POST")
                with urllib.request.urlopen(req, timeout=LLM_TIMEOUT) as resp:
                    out = json.loads(resp.read().decode("utf-8", "ignore"))
                obj = json.loads(out["choices"][0]["message"]["content"])
                if isinstance(obj, dict):
                    return {
                        "action": normalize_action(obj.get("action")),
                        "task": str(obj.get("task") or text)[:200],
                    }
            except Exception:
                continue
        return None


class _RuleEngine:
    """自有的确定性语义引擎：永不失败、永不联网、完全可解释。"""

    def infer(self, text: str):
        return _rule_understand(text)


# provider 注册表：未来接入自有微调权重，只需新增一个 infer 实现并在此注册。
_PROVIDERS = {
    "rule": _RuleEngine,
    "endpoint": _CompatibleEndpoint,
}

# 未配置时走规则；配置后先试推理端点，失败自动降级到规则（保证永不返回错误）。
_PRIMARY = "endpoint" if LLM_READY else "rule"


def engine_label(engine: str = "") -> str:
    """对外引擎标签：绝不暴露供应商名。"""
    if engine == "enhanced" or LLM_READY:
        return ENGINE_LABEL_ONLINE
    return ENGINE_LABEL


def public_status() -> dict:
    """对外状态：只报能力，不报实现、不报模型名、不报内网 IP。"""
    return {
        "engine": engine_label(),
        "engineCode": BRAND["code"],
        "version": BRAND["version"],
        "online": True,
        "semantic": True,           # 自有语义层可用
        "enhanced": bool(LLM_READY),  # 是否启用增强推理（不说明是谁）
        "speech": bool(LLM_READY),    # 语音转写能力
        "needsToken": False,        # 由上层覆盖
        "capabilities": [{"id": k, "label": ACTION_LABELS[k]} for k in ACTIONS],
    }


# ---------------------------------------------------------------- L3 语料层
_CORPUS = Path(__file__).parent / "corpus.jsonl"


def record(text: str, intent: dict, engine: str, source: str = "console"):
    """每轮真实指令落盘，作为未来自有模型微调的语料。失败不影响主链路。"""
    if os.getenv("CS_CORPUS", "1") != "1":
        return
    try:
        rec = {
            "ts": int(time.time()),
            "source": source,
            "text": text[:500],
            "action": intent.get("action"),
            "task": intent.get("task"),
            "domains": domain_hits(text),
            "engine": engine,
        }
        with _CORPUS.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass


# ---------------------------------------------------------------- 统一入口
def understand(text: str, source: str = "console"):
    """返回 (intent, engine)。保证永不抛异常、永不依赖单一供应商。"""
    text = (text or "").strip()
    if not text:
        return {"action": "business.task", "task": ""}, "local"
    intent = None
    engine = "local"
    if _PRIMARY != "rule":
        try:
            intent = _PROVIDERS[_PRIMARY]().infer(text)
        except Exception:
            intent = None
        if intent:
            engine = "enhanced"
    if not intent:
        intent = _PROVIDERS["rule"]().infer(text)
        engine = "local"
    intent["action"] = normalize_action(intent.get("action"))
    record(text, intent, engine, source)
    return intent, engine
