"""CloudSail 现场助手后端 · 山海坞创客松 Demo
跑法: pip install fastapi uvicorn && uvicorn main:app --host 0.0.0.0 --port 8000
眼镜/手机与电脑同一 Wi-Fi，眼镜端 app.js 里填电脑局域网 IP。
"""
import base64
import io
import json
import math
import os
import re
import secrets
import shlex
import socket
import struct
import subprocess
import time
import urllib.request
import uuid
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import BaseModel

from engine import (BRAND, ACTIONS, ACTION_LABELS, normalize_action,
                     understand, engine_label, public_status, prompt_for)

app = FastAPI(title="CloudSail Business Engine", docs_url=None, redoc_url=None,
              openapi_url=None)
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"]
)


@app.exception_handler(Exception)
async def _always_json_error(request: Request, exc: Exception):
    """任何未捕获异常都返回 JSON，保证前端永远能解析、且绝不泄露堆栈/供应商信息。"""
    return JSONResponse(status_code=500, content={
        "ok": False,
        "detail": "服务暂时不可用，请稍后重试",
        "engine": BRAND["code"],
    })


@app.exception_handler(404)
async def _not_found_json(request: Request, exc: Exception):
    if request.url.path.startswith("/api/"):
        return JSONResponse(status_code=404, content={"detail": "接口不存在"})
    return JSONResponse(status_code=404, content={"detail": "页面不存在"})

DB = Path(__file__).parent / "db.json"
DB.write_text(DB.read_text() if DB.exists() else json.dumps({
    "visits": [], "reports": [],
    "lines": [
        {"name": "1号线", "free": 62, "earliest": "明天"},
        {"name": "2号线", "free": 35, "earliest": "3天后"},
        {"name": "3号线", "free": 80, "earliest": "明天"},
    ],
}), encoding="utf-8")

data = json.loads(DB.read_text())


def save():
    DB.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


# ---------- 客户拜访 ----------
class Visit(BaseModel):
    company: str = ""
    person: str = ""
    product: str = ""
    qty: str = ""
    note: str = ""


@app.post("/api/visits")
def add_visit(v: Visit):
    data["visits"].append(v.model_dump())
    save()
    return {"ok": True, "total": len(data["visits"])}


@app.get("/api/visits")
def list_visits():
    return {"visits": data["visits"], "total": len(data["visits"])}


# ---------- 语音抽取兜底（无端侧 LLM 时用规则版） ----------
@app.post("/api/extract")
def extract(body: dict):
    text = body.get("text", "")
    m_qty = re.search(r"(\d+(?:\.\d+)?)\s*(件|个|套|台|箱|柜)", text)
    m_person = re.search(r"(?:找|找一下|联系人?是?)\s*([\u4e00-\u9fa5A-Za-z·]{2,4})(?:,|，|先生|女士|总)", text)
    company = ""
    m_co = re.search(r"([\u4e00-\u9fa5A-Za-z]+(?:公司|集团|贸易|工厂|Inc|Ltd|GmbH))", text)
    if m_co:
        company = m_co.group(1)
    return {
        "company": company,
        "person": m_person.group(1) if m_person else "",
        "product": text[:30],
        "qty": (m_qty.group(1) + m_qty.group(2)) if m_qty else "",
        "note": "",
    }


# ---------- 产能 ----------
@app.get("/api/capacity")
def capacity():
    return {"lines": data["lines"]}


NUM_CN = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
          "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


@app.post("/api/report")
def report(body: dict):
    text = body.get("text", "")
    m_line = re.search(r"([一二三123])\s*号?线", text)
    line = (m_line.group(1) if m_line in NUM_CN else m_line.group(1)) + "号线" if m_line else "未识别"
    m_out = re.search(r"(\d+(?:\.\d+)?)\s*(件|个|套|台)", text)
    output = m_out.group(1) + m_out.group(2) if m_out else ""
    issues = [k for k in ("停机", "故障", "缺料", "不良", "返工") if k in text]
    rec = {"line": line, "output": output, "issue": "、".join(issues), "raw": text}
    data["reports"].append(rec)
    if line != "未识别":
        for ln in data["lines"]:
            if ln["name"] == line:
                ln["free"] = max(0, ln["free"] - 2)  # demo: 占用一点余量
    save()
    return rec


# ---------- 报价（确定性计算：大模型不碰数字） ----------
class QuoteIn(BaseModel):
    cost: float          # 单件完全成本
    qty: int             # 数量
    urgency: str = "normal"   # normal | rush


@app.post("/api/quote")
def quote(q: QuoteIn):
    scale = 1.0 if q.qty >= 1000 else (1.03 if q.qty >= 500 else 1.08)
    base = q.cost * scale
    if q.urgency == "rush":
        base *= 1.04
    lead = 35 if q.urgency == "normal" else 28
    r = lambda m: round(base * m, 2)
    return {
        "ideal": r(1.22),      # 理想价 毛利~18%
        "deal": r(1.14),       # 可成交价 毛利~12%
        "floor": r(1.08),      # 底价 毛利~7%，低于此需老板审批
        "leadDays": lead,
        "leadRush": 28 if q.urgency == "normal" else 26,
        "currency": "CNY",
        "note": "数字由确定性公式计算，非大模型生成，可审计",
    }


# ---------- 商城 / 推送 / 翻译（创客松 Demo） ----------
data.setdefault("products", [
    {"sku": "cup-500",  "name": "不锈钢保温杯 500ml", "price": 39.0},
    {"sku": "bottle-1l", "name": "运动水壶 1L",       "price": 25.0},
    {"sku": "mask-50",  "name": "防护口罩 50 只",     "price": 19.9},
])
data.setdefault("orders", [])
data.setdefault("notifs", [])
data.setdefault("notif_seq", 0)
# BP 40 秒链路：采集记录 / 客户档案 / 报价建议留痕 / 底价审批
data.setdefault("customers", [])
data.setdefault("captures", [])
data.setdefault("quote_advice", [])
data.setdefault("approvals", [])
data.setdefault("customer_seq", 0)
data.setdefault("capture_seq", 0)
data.setdefault("quote_seq", 0)
data.setdefault("approval_seq", 0)
save()


@app.get("/api/products")
def products():
    return {"products": data["products"]}


NUM_CN_ORD = {"一": 1, "两": 2, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


@app.post("/api/orders")
def create_order(body: dict):
    text = body.get("text", "")
    m = re.search(r"(\d+|一|两|二|三|四|五|六|七|八|九|十)\s*(件|个|只|瓶|盒)?\s*(.+)", text)
    if not m:
        return {"ok": False, "msg": "请说'买两件保温杯'这样的句子"}
    qty_raw, _, name = m.group(1), m.group(2), m.group(3)
    qty = int(qty_raw) if qty_raw.isdigit() else NUM_CN_ORD.get(qty_raw, 1)
    prod = next((pp for pp in data["products"] if pp["name"].split(" ")[0] in name or any(w in name for w in pp["name"][:4])), None)
    if not prod:
        return {"ok": False, "msg": "没有找到商品：" + name[:12]}
    order = {
        "orderId": "SO" + str(int(time.time()) % 100000).zfill(5),
        "sku": prod["sku"], "name": prod["name"], "qty": qty,
        "total": round(prod["price"] * qty, 2), "raw": text,
        "ts": int(time.time()), "status": "pending", "stage": "待确认",
    }
    data["orders"].append(order); save()
    data["notif_seq"] += 1
    data["notifs"].append({"id": data["notif_seq"], "from": "商城",
                           "text": "订单 %s 已确认：%s ×%d" % (order["orderId"], order["name"], qty)})
    save()
    return {"ok": True, **order}


@app.get("/api/orders")
def list_orders():
    return {"orders": data["orders"]}


@app.post("/api/notifications")
def push_notif(body: dict):
    data["notif_seq"] += 1
    n = {"id": data["notif_seq"], "from": body.get("from", "总部"), "text": body.get("text", "")}
    data["notifs"].append(n); save()
    return {"ok": True, "id": n["id"]}


@app.get("/api/notifications")
def get_notifs(after: int = 0):
    return {"msgs": [n for n in data["notifs"] if n["id"] > after]}


# 简易翻译兜底（无端侧模型时）。target 传 "auto"：自动识别语种，中文→英语、其他→中文
@app.post("/api/translate")
def translate(body: dict):
    text = body.get("text", "")
    target = body.get("target", "英语")
    if target == "auto":
        src = detect_lang(text)
        target = "英语" if src == "中文" else "中文"
        return {"text": text, "target": target, "detected": src,
                "note": "fallback: 端侧模型不可用，请配置翻译API"}
    return {"text": text, "target": target, "note": "fallback: 端侧模型不可用，请配置翻译API"}


# ---------- 语种自动识别 + 交流洞察（合规：只分析对话内容，不做面部/生物特征分析） ----------
LANG_RULES = [
    ("韩语", lambda s: sum('\uac00' <= c <= '\ud7af' for c in s)),
    ("日语", lambda s: sum('\u3040' <= c <= '\u30ff' for c in s)),
    ("俄语", lambda s: sum('\u0400' <= c <= '\u04ff' for c in s)),
    ("阿拉伯语", lambda s: sum('\u0600' <= c <= '\u06ff' for c in s)),
    ("泰语", lambda s: sum('\u0e00' <= c <= '\u0e7f' for c in s)),
    ("印地语", lambda s: sum('\u0900' <= c <= '\u097f' for c in s)),
    ("中文", lambda s: sum('\u4e00' <= c <= '\u9fff' for c in s)),
]
LATIN_HINTS = {
    "英语": {"the", "and", "is", "we", "you", "can", "price", "need", "want", "please", "quality", "order"},
    "西班牙语": {"que", "de", "para", "precio", "como", "gracias", "necesito", "queremos"},
    "葡萄牙语": {"nao", "não", "obrigado", "preco", "preço", "quero", "por", "muito", "fazemos"},
    "法语": {"le", "les", "nous", "prix", "merci", "bonjour", "besoin"},
    "德语": {"und", "ich", "wir", "preis", "danke", "nicht", "brauchen"},
    "意大利语": {"che", "per", "prezzo", "grazie", "noi", "voglio"},
    "印尼语": {"saya", "kami", "harga", "terima", "kasih", "bisa", "mau"},
    "土耳其语": {"bir", "icin", "için", "fiyat", "tesekkur", "teşekkür", "istiyorum"},
    "越南语": {"cua", "của", "gia", "giá", "cam", "ơn", "chung"},
}


def detect_lang(text: str) -> str:
    for name, fn in LANG_RULES:
        if fn(text) >= 2:
            return name
    words = {w.strip(".,?!;:").lower() for w in text.split()}
    best, hits = "英语", 0
    for name, hints in LATIN_HINTS.items():
        n = len(words & hints)
        if n > hits:
            best, hits = name, n
    return best if hits else "英语"


POS_WORDS = ["感兴趣", "不错", "可以", "很好", "合作", "下单", "订", "样品寄", "看看样品",
             "interested", "good", "great", "like", "sample", "order", "deal", "ok"]
NEG_WORDS = ["太贵", "贵了", "考虑", "再看看", "不满意", "便宜点", "降价", "别家", "同行",
             "expensive", "high", "cheaper", "discount", "competitor", "maybe", "later"]
SIGNALS = [
    ("询价", ["价格", "多少钱", "报价", "price", "cost", "quote"]),
    ("问交期", ["交期", "多久", "什么时候", "lead time", "delivery", "how long"]),
    ("要样品", ["样品", "sample"]),
    ("谈定制", ["定制", "OEM", "logo", "custom", "印刷"]),
    ("谈付款", ["付款", "账期", "预付", "payment", "T/T", "LC"]),
    ("比价中", ["别家", "同行", "另一家", "competitor", "other supplier"]),
    ("大数量", ["万件", "柜", "批量", "container", "bulk"]),
]


@app.post("/api/insight")
def insight(body: dict):
    text = (body.get("text") or "").strip()
    if not text:
        return {"lang": "中文", "langLabel": "中文", "sentiment": "neutral", "interest": "—", "score": 0,
                "signals": [], "suggestion": "继续介绍产品卖点"}
    lang = detect_lang(text)
    low = text.lower()
    pos = sum(1 for w in POS_WORDS if w in low)
    neg = sum(1 for w in NEG_WORDS if w in low)
    score = max(0, min(100, 50 + 18 * pos - 20 * neg))
    sentiment = "positive" if score >= 65 else ("negative" if score <= 35 else "neutral")
    interest = "高" if score >= 65 else ("低" if score <= 35 else "中")
    signals = [name for name, kws in SIGNALS if any(k.lower() in low for k in kws)]
    if sentiment == "positive":
        sug = "意向高：当场报价并约定下一步（寄样/验厂）"
    elif "询价" in signals and sentiment == "neutral":
        sug = "客户在询价：报可成交价，主动问目标价"
    elif "比价中" in signals:
        sug = "客户在比价：强调交期与品控差异，不放底价"
    elif sentiment == "negative":
        sug = "有异议：先问顾虑（价格/交期/质量），不要急着让价"
    else:
        sug = "继续挖需求：问用途、数量和目标市场"
    rec = {"lang": lang, "langLabel": lang, "sentiment": sentiment, "interest": interest,
           "score": score, "signals": signals, "suggestion": sug, "raw": text, "ts": int(time.time())}
    data.setdefault("convos", []).append(rec)
    save()
    return rec


@app.get("/api/convos")
def list_convos():
    return {"convos": data.get("convos", [])[-50:]}


# ---------- 客户社媒档案 + 风险预警 ----------
# 演示版：按公司名做确定性生成（同一公司每次结果一致），正式版接真实数据源
import hashlib as _hashlib

SOCIAL_TPL = [
    ("LinkedIn",  "linkedin.com/company/{slug}"),
    ("Instagram", "instagram.com/{slug}"),
    ("TikTok",    "tiktok.com/@{slug}"),
    ("官网",       "www.{slug}.com"),
]

RISK_POOL = [
    "过去 12 个月有 1 笔应收逾期 30 天以上",
    "同时比价 3 家以上供应商，压价明显",
    "注册资本与询购量严重不匹配，警惕皮包公司",
    "近 9 个月更换过 1 次中国供应商，有切换意愿",
    "社媒粉丝量远低于其声称的采购规模",
    "主要联系人职位频繁变动，决策链不稳",
]


@app.get("/api/profile")
def profile(name: str = ""):
    name = name.strip() or "未知客户"
    h = _hashlib.md5(name.encode()).hexdigest()
    slug = "".join(ch for ch in name.lower() if ch.isascii() and ch.isalnum()) or ("c" + h[:6])
    n_risk = int(h[0], 16) % 3 + 1          # 1–3 条风险
    risks = [RISK_POOL[(int(h[i], 16) + j * 3) % len(RISK_POOL)] for j, i in enumerate(range(1, 1 + n_risk))]
    level = "B" if n_risk == 1 else ("C" if n_risk == 3 else "B")
    if n_risk == 3 and int(h[2], 16) % 2:
        level = "C"
    if n_risk == 1 and int(h[2], 16) % 3 == 0:
        level = "A"
    level_text = {"A": "A级 · 优质客户，建议重点跟进", "B": "B级 · 中腰部，按标准流程",
                  "C": "C级 · 高风险，谨慎投入"}[level]
    socials = [{"k": k, "v": v.format(slug=slug)} for k, v in SOCIAL_TPL]
    advice = {
        "A": "打法：优先安排二次会谈，可送样，报价给理想价。",
        "B": "打法：按底价 +3% 报价，不主动送样，先确认付款方式。",
        "C": "打法：只给公开价目表，坚持 30% 预付款，不放账期。",
    }[level]
    return {"company": name, "level": level, "levelText": level_text,
            "socials": socials, "risks": risks, "advice": advice}


# ---------- 识别（条码 / 名片门头 OCR）----------
# 演示版：返回确定性样例，正式版接真实 OCR/仓储条码数据
@app.get("/api/ocr")
def ocr(kind: str = "barcode"):
    if kind == "card":
        return {"big": "华信贸易 王建国 采购经理", "sub": "识别结果 · 名片（演示数据）"}
    return {"big": "SKU-CUP-500-SS", "sub": "识别结果 · 条码（演示数据）"}


# ---------- 语音 → 云帆商业语言引擎 → 任务执行 ----------
# 密钥只留在后端环境变量里，绝不下发到眼镜端；对外不暴露任何供应商名。
try:  # 装了 python-dotenv 时自动读 backend/.env，没装就纯用系统环境变量
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).parent / ".env")
except Exception:
    pass

# 中性配置名优先；旧名仅作向后兼容，不出现在任何对外文案或响应里。
def _cfg(name: str, legacy: str, default: str = "") -> str:
    return (os.getenv(name) or os.getenv(legacy) or default).strip()

LLM_KEY = _cfg("CS_LLM_KEY", "LLM_KEY")
LLM_BASE = _cfg("CS_LLM_BASE", "LLM_BASE", "http://127.0.0.1:8080/v1").rstrip("/")
LLM_MODEL = _cfg("CS_LLM_MODEL", "LLM_MODEL", "default")
# 任务执行通道：local | webhook | cli | cloud | desktop
EXEC_ADAPTER = _cfg("CS_EXEC_ADAPTER", "EXEC_ADAPTER", "local").lower()
# 旧配置值兼容映射到中性通道名
EXEC_ADAPTER = {
    "queue": "local", "openapi": "cloud", "desktop_cli": "desktop",
}.get(EXEC_ADAPTER, EXEC_ADAPTER)
EXEC_WEBHOOK_URL = _cfg("CS_EXEC_WEBHOOK", "EXEC_WEBHOOK_URL")
EXEC_CLI_TEMPLATE = _cfg("CS_EXEC_CLI", "EXEC_CLI_TEMPLATE")
EXEC_TOKEN = _cfg("CS_EXEC_TOKEN", "EXEC_TOKEN")
EXEC_CLOUD_BASE = _cfg("CS_EXEC_CLOUD", "EXEC_CLOUD_BASE", "https://api.example.com").rstrip("/")
EXEC_DESKTOP_BASE = _cfg("CS_EXEC_DESKTOP", "EXEC_DESKTOP_BASE", "http://127.0.0.1:8080").rstrip("/")
EXEC_DESKTOP_KEY = _cfg("CS_EXEC_DESKTOP_KEY", "EXEC_DESKTOP_KEY")
CS_INBOX_PATH = Path(_cfg("CS_INBOX", "CS_INBOX_PATH",
                            str(Path(__file__).parent / "task-queue.jsonl")))
CS_WORKSPACE = Path(_cfg("CS_REPO", "CS_WORKSPACE", str(Path(__file__).parent.parent)))
CS_TEST_COMMAND = _cfg("CS_TEST_COMMAND", "CS_TEST_COMMAND")
VOICE_API_TOKEN = _cfg("CS_API_TOKEN", "VOICE_API_TOKEN")
PLAN_TTL = 180  # 意图确认有效期（秒）

# 只有白名单动作能被执行；没有任意命令执行通道。动作定义来自自有语义层。
ALLOWED_ACTIONS = dict(ACTIONS)

PLANS = {}  # planId -> {action, task, ts, needsConfirm, source}


def _check_voice_token(request: Request):
    if not VOICE_API_TOKEN:
        return
    got = request.headers.get("x-voice-token", "")
    if not secrets.compare_digest(got, VOICE_API_TOKEN):
        raise HTTPException(status_code=401, detail="voice token 无效")


def _post_json(url: str, payload: dict, token: str = "") -> dict:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    if token:
        req.add_header("X-Voice-Token", token)
    with urllib.request.urlopen(req, timeout=12) as resp:
        raw = resp.read().decode("utf-8", "ignore") or "{}"
        return json.loads(raw)


# 意图解析统一走自有商业语言引擎；供应商选择、降级、语料沉淀都在 engine/ 内。
def _大模型_plan(text: str):
    """返回 (intent, engine)。engine 只有 local / enhanced，不含供应商名。"""
    return understand(text)


def _rule_plan(text: str) -> dict:
    """确定性兜底（离线可用）；保留同名以兼容旧调用点。"""
    return understand(text, source="fallback")[0]


def _confirm_text(action: str, task: str) -> str:
    label = ACTION_LABELS.get(normalize_action(action), "业务办理")
    return "云帆将为你「" + label + "」：" + task[:34] + "。确认请说“确认”。"


def _lan_ip() -> str:
    """取本机局域网 IP（不是 VPN 的 198.18.x.x），方便眼镜端确认 API_BASE。"""
    # macOS：直接读 Wi-Fi 接口，最可靠，不会被 VPN 路由误导
    try:
        p = subprocess.run(["ipconfig", "getifaddr", "en0"],
                           capture_output=True, text=True, timeout=3)
        ip = p.stdout.strip()
        if ip and not ip.startswith("127."):
            return ip
    except Exception:
        pass
    # 其他系统：UDP 连接私有地址试探（不产生真实流量）
    s = None
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 80))
        ip = s.getsockname()[0]
        return "" if ip.startswith(("127.", "198.18")) else ip
    except Exception:
        return ""
    finally:
        if s:
            s.close()


@app.get("/api/agent/config")
def agent_config():
    """对外状态：只报能力与自有引擎版本，不暴露模型供应商、内网 IP、桥接实现。"""
    s = public_status()
    s["needsToken"] = bool(VOICE_API_TOKEN)
    return s


@app.post("/api/agent/plan")
def agent_plan(body: dict, request: Request):
    """语音文本 → 结构化意图；只生成计划，不执行。"""
    _check_voice_token(request)
    text = (body.get("text") or "").strip()[:500]
    if not text:
        raise HTTPException(status_code=400, detail="语音内容为空")

    intent, engine = _大模型_plan(text)
    action = normalize_action(intent.get("action"))
    task = str(intent.get("task") or text)[:300]

    pid = uuid.uuid4().hex[:12]
    PLANS[pid] = {
        "action": action, "task": task, "ts": time.time(),
        "needsConfirm": True, "source": str(body.get("source") or "generic")[:20],
    }
    return {
        "planId": pid,
        "action": action,
        "actionLabel": ACTION_LABELS[action],
        "task": task,
        "risk": "confirm",
        "needsConfirm": True,
        "confirmText": _confirm_text(action, task),
        "engine": engine_label(engine),
    }


def _queue_task(task: str, source: str, action: str) -> str:
    CS_INBOX_PATH.parent.mkdir(parents=True, exist_ok=True)
    tid = "VT" + uuid.uuid4().hex[:8].upper()
    rec = {
        "id": tid, "ts": int(time.time()), "source": source,
        "action": action, "task": task, "status": "pending",
    }
    with CS_INBOX_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return tid


def _cloud_task_create(task: str, source: str) -> dict:
    """云端执行通道：创建一条云端任务。"""
    req = urllib.request.Request(
        EXEC_CLOUD_BASE + "/api/v2/tasks",
        data=json.dumps({"prompt": task, "name": "眼镜语音任务"},
                        ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + EXEC_TOKEN,
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=25) as resp:
        out = json.loads(resp.read().decode("utf-8", "ignore") or "{}")
    # 兼容直接返回与 {"code":0,"data":{...}} 两种信封
    d = out if "task_id" in out else out.get("data", out)
    tid = str(d.get("task_id") or "")
    if not tid:
        raise RuntimeError("Open API 未返回 task_id")
    data.setdefault("cloud_tasks", []).append({
        "taskId": tid, "ts": int(time.time()), "source": source,
        "task": task, "status": d.get("status", "working"),
    })
    save()
    return {
        "mode": "cloud",
        "message": "云端任务已创建 " + tid[-8:] + " ✓",
        "taskId": tid,
        "status": d.get("status", "working"),
    }


def _desktop_run(task: str, source: str) -> dict:
    """桌面执行通道：派发一条任务给本机执行器。"""
    rid = "VR" + uuid.uuid4().hex[:10]
    payload = {
        "id": rid,
        "type": "message",
        "source": {
            "platform": "generic",
            "sender": {"id": "glasses-" + source, "name": "CloudSail Glasses"},
            "conversation": {"id": rid, "type": "direct"},
        },
        "payload": {"text": task},
    }
    req = urllib.request.Request(
        EXEC_DESKTOP_BASE + "/api/v1/runs",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "X-Exec-Channel": "1",
            "Authorization": "Bearer " + EXEC_DESKTOP_KEY,
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=25) as resp:
        out = json.loads(resp.read().decode("utf-8", "ignore") or "{}")
    d = out.get("data", out)
    run_id = str(d.get("runId") or "")
    return {
        "mode": "desktop",
        "message": "执行器已启动 " + (run_id[:8] if run_id else rid) + " ✓",
        "runId": run_id or rid,
    }


def _dispatch(plan: dict) -> dict:
    action = normalize_action(plan["action"])
    task = plan["task"]

    if action == "system.status":
        try:
            p = subprocess.run(
                ["git", "-C", str(CS_WORKSPACE), "status", "--short"],
                capture_output=True, text=True, timeout=10,
            )
            lines = [x for x in p.stdout.splitlines() if x.strip()][:3]
            return {"mode": "local", "message": "仓库改动 " + str(len(p.stdout.splitlines())) + " 项；" + (lines[0][:60] if lines else "工作区干净")}
        except Exception as e:
            return {"mode": "local", "message": "读取仓库失败：" + str(e)[:60]}

    if action == "system.test":
        if not CS_TEST_COMMAND:
            return {"mode": "local", "message": "未配置自检命令，本次未运行"}
        try:
            p = subprocess.run(
                shlex.split(CS_TEST_COMMAND), cwd=str(CS_WORKSPACE),
                capture_output=True, text=True, timeout=120,
            )
            tail = (p.stdout + p.stderr).strip().splitlines()[-1] if (p.stdout + p.stderr).strip() else ""
            return {"mode": "local", "message": ("测试通过 " if p.returncode == 0 else "测试失败 ") + tail[:70]}
        except Exception as e:
            return {"mode": "local", "message": "测试执行失败：" + str(e)[:60]}

    # 业务任务：按配置的执行通道派发，任何通道不通都自动落本地队列，保证不丢指令。
    payload = {
        "id": "VT" + uuid.uuid4().hex[:8].upper(),
        "ts": int(time.time()), "source": plan["source"],
        "action": action, "task": task, "status": "pending",
    }
    if EXEC_ADAPTER == "cloud" and EXEC_TOKEN:
        try:
            return _cloud_task_create(task, plan["source"])
        except Exception:
            tid = _queue_task(task, plan["source"], action)
            return {"mode": "local", "message": "云端暂不可用，已转本地队列 " + tid}
    if EXEC_ADAPTER == "desktop" and EXEC_DESKTOP_KEY:
        try:
            return _desktop_run(task, plan["source"])
        except Exception:
            tid = _queue_task(task, plan["source"], action)
            return {"mode": "local", "message": "桌面执行器暂不可用，已转本地队列 " + tid}
    if EXEC_ADAPTER == "webhook" and EXEC_WEBHOOK_URL:
        try:
            _post_json(EXEC_WEBHOOK_URL, payload, VOICE_API_TOKEN)
            return {"mode": "cloud", "message": "已送达执行通道 ✓"}
        except Exception:
            tid = _queue_task(task, plan["source"], action)
            return {"mode": "local", "message": "通道暂不可用，已转本地队列 " + tid}
    if EXEC_ADAPTER == "cli" and EXEC_CLI_TEMPLATE:
        try:
            cmd = shlex.split(EXEC_CLI_TEMPLATE.replace("{task}", task))
            p = subprocess.run(cmd, cwd=str(CS_WORKSPACE), capture_output=True,
                               text=True, timeout=60)
            tail = (p.stdout or p.stderr).strip().splitlines()
            return {"mode": "local", "message": (tail[-1] if tail else "已交由执行器处理")[:70]}
        except Exception:
            tid = _queue_task(task, plan["source"], action)
            return {"mode": "local", "message": "执行器失败，已转本地队列 " + tid}
    tid = _queue_task(task, plan["source"], action)
    return {"mode": "local", "message": "任务已受理 " + tid + " ✓"}


@app.post("/api/agent/execute")
def agent_execute(body: dict, request: Request):
    """确认后执行计划；未确认的写入型动作一律拒绝。"""
    _check_voice_token(request)
    pid = (body.get("planId") or "").strip()
    plan = PLANS.get(pid)
    if not plan:
        raise HTTPException(status_code=404, detail="计划不存在或已使用")
    if time.time() - plan["ts"] > PLAN_TTL:
        PLANS.pop(pid, None)
        raise HTTPException(status_code=410, detail="计划已过期，请重新说一次")
    if body.get("confirm") is False:
        PLANS.pop(pid, None)
        return {"ok": False, "message": "已取消"}
    if plan["needsConfirm"] and body.get("confirm") is not True:
        raise HTTPException(status_code=409, detail="需要确认后才能执行")

    result = _dispatch(plan)
    data.setdefault("agent_log", []).append({
        "ts": int(time.time()), "action": plan["action"],
        "task": plan["task"], "source": plan["source"],
        "mode": result["mode"], "engine": engine_label("enhanced" if LLM_KEY else "local"),
    })
    save()
    PLANS.pop(pid, None)
    return {"ok": True, "message": result["message"],
            "mode": result["mode"], "action": plan["action"]}


@app.get("/api/agent/tasks")
def agent_tasks():
    """任务队列：兼容新旧队列文件；任何读取异常都返回空列表，绝不抛 500。"""
    lines = []
    for path in (CS_INBOX_PATH,
                 Path(__file__).parent / "inbox.jsonl"):
        try:
            lines += path.read_text(encoding="utf-8").splitlines()
        except Exception:
            continue
    tasks = []
    for line in lines[-40:]:
        try:
            rec = json.loads(line)
            rec["action"] = normalize_action(rec.get("action"))
            rec["actionLabel"] = ACTION_LABELS.get(rec["action"], "业务办理")
            tasks.append(rec)
        except Exception:
            continue
    return {"tasks": tasks[-20:]}


# ---------- 蓝牙音频设备极简轮次 ----------
# 手机只做：听写 → POST 本接口 → 朗读 speak 字段。
# 任何蓝牙耳机/耳麦/眼镜都能用，识别交给手机原生听写，不挑硬件、不依赖厂商 SDK。
VOICE_PENDING = {"planId": "", "ts": 0.0}  # 单机单用户，记住最近一个待确认计划
_CONFIRM_WORDS = ("确认", "执行", "确定", "可以", "就这么办", "yes", "go", "ok")
_CANCEL_WORDS = ("取消", "算了", "不要", "放弃", "停止", "cancel", "no")


@app.post("/api/voice/turn")
def voice_turn(body: dict, request: Request):
    """
    一句话轮次：输入 {"text":"...","source":"bluetooth"}，输出 {"speak":"..."}。
    新指令 → 生成计划并回读确认语；说“确认”→ 执行；说“取消”→ 撤销。
    """
    _check_voice_token(request)
    text = (body.get("text") or "").strip()[:500]
    if not text:
        return {"speak": "没听清，请再说一次", "state": "empty"}
    low = text.lower().strip("。.!！,， ")
    source = str(body.get("source") or "bluetooth")[:20]

    if any(w in low for w in _CANCEL_WORDS):
        pid = VOICE_PENDING["planId"]
        if pid in PLANS:
            PLANS.pop(pid, None)
        VOICE_PENDING["planId"] = ""
        return {"speak": "已取消", "state": "cancelled"}

    if any(w in low for w in _CONFIRM_WORDS):
        pid = VOICE_PENDING["planId"]
        if not pid or pid not in PLANS:
            return {"speak": "没有待确认的任务，请直接说你想做的事", "state": "no_pending"}
        plan = PLANS[pid]
        if time.time() - plan["ts"] > PLAN_TTL:
            PLANS.pop(pid, None)
            VOICE_PENDING["planId"] = ""
            return {"speak": "任务已过期，请重新说一次", "state": "expired"}
        result = _dispatch(plan)
        data.setdefault("agent_log", []).append({
            "ts": int(time.time()), "action": plan["action"], "task": plan["task"],
            "source": plan["source"], "mode": result["mode"],
            "engine": engine_label("enhanced" if LLM_KEY else "local"),
        })
        save()
        PLANS.pop(pid, None)
        VOICE_PENDING["planId"] = ""
        return {"speak": "已执行。" + result["message"], "state": "done",
                "mode": result["mode"], "action": plan["action"]}

    intent, engine = _大模型_plan(text)
    action = normalize_action(intent.get("action"))
    task = str(intent.get("task") or text)[:300]
    pid = uuid.uuid4().hex[:12]
    PLANS[pid] = {"action": action, "task": task, "ts": time.time(),
                  "needsConfirm": True, "source": source}
    VOICE_PENDING["planId"] = pid
    return {"speak": _confirm_text(action, task) + " 取消请说取消。",
            "state": "await_confirm", "planId": pid, "action": action,
            "actionLabel": ACTION_LABELS[action], "task": task,
            "engine": engine_label(engine)}


@app.post("/api/asr")
def asr(body: dict, request: Request):
    """把眼镜录到的音频（base64）转成文字。
    只处理本次请求的字节，不落盘、不保存原始音频。"""
    _check_voice_token(request)
    if not LLM_KEY:
        raise HTTPException(status_code=503, detail="语音转写当前不可用")
    audio_b64 = str(body.get("audioBase64") or "")
    if not audio_b64:
        raise HTTPException(status_code=400, detail="音频为空")
    try:
        raw = base64.b64decode(audio_b64)
    except Exception:
        raise HTTPException(status_code=400, detail="音频 base64 无效")
    if not raw:
        raise HTTPException(status_code=400, detail="音频为空")
    if len(raw) > 12 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="音频超过 12MB，请先压缩")

    filename = str(body.get("filename") or "voice.m4a")[:80].replace('"', "")
    lang = str(body.get("lang") or "zh")[:12]
    boundary = "----CloudSail" + uuid.uuid4().hex
    chunks = []
    chunks.append(("--" + boundary + "\r\n").encode())
    chunks.append(('Content-Disposition: form-data; name="file"; filename="'
                   + filename + '"\r\nContent-Type: application/octet-stream\r\n\r\n').encode())
    chunks.append(raw)
    chunks.append(("\r\n--" + boundary + "\r\n").encode())
    chunks.append(b'Content-Disposition: form-data; name="model"\r\n\r\ncs-asr\r\n')
    chunks.append(("--" + boundary + "\r\n").encode())
    chunks.append(('Content-Disposition: form-data; name="language"\r\n\r\n'
                   + lang + "\r\n").encode())
    chunks.append(("--" + boundary + "--\r\n").encode())
    req = urllib.request.Request(
        LLM_BASE + "/audio/transcriptions",
        data=b"".join(chunks),
        headers={"Content-Type": "multipart/form-data; boundary=" + boundary,
                 "Authorization": "Bearer " + LLM_KEY},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            out = json.loads(resp.read().decode("utf-8", "ignore") or "{}")
    except Exception:
        raise HTTPException(status_code=502, detail="语音转写暂不可用，请改用文字输入")
    return {"text": out.get("text", ""), "lang": lang}


@app.get("/api/agent/task/{task_id}")
@app.get("/api/agent/cloudtask/{task_id}", include_in_schema=False)  # 旧路径兼容
def task_status(task_id: str, request: Request):
    """代理查询云端任务状态，密钥不出后端。"""
    _check_voice_token(request)
    if not EXEC_TOKEN:
        raise HTTPException(status_code=503, detail="云端查询当前不可用")
    req = urllib.request.Request(
        EXEC_CLOUD_BASE + "/api/v2/tasks/" + quote(task_id, safe=""),
        headers={
            "Authorization": "Bearer " + EXEC_TOKEN,
            "Accept": "application/json",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            out = json.loads(resp.read().decode("utf-8", "ignore") or "{}")
    except Exception:
        raise HTTPException(status_code=502, detail="状态查询暂不可用")
    d = out if "task_id" in out else out.get("data", out)
    return {"taskId": d.get("task_id", task_id), "status": d.get("status", "unknown"),
            "name": d.get("name", ""), "link": d.get("link", "")}


# ---------- 手机/眼镜控制台（打开根路径即可操作） ----------
CONSOLE_HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1">
<title>云帆 · 商业语言引擎</title>
<meta name="robots" content="noindex,nofollow">
<meta name="referrer" content="no-referrer">
<style>
  :root{--bg:#0d1117;--card:#161b22;--line:#30363d;--fg:#e6edf3;--mut:#8b949e;--ok:#3fb950;--warn:#d29922;--bad:#f85149;--accent:#58a6ff}
  *{box-sizing:border-box}
  body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;padding:16px;max-width:640px;margin:0 auto}
  h1{font-size:19px;margin:0 0 4px} .sub{color:var(--mut);font-size:12px;margin-bottom:16px}
  .card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px;margin-bottom:12px}
  .row{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:8px}
  .chip{font-size:12px;padding:4px 9px;border-radius:999px;border:1px solid var(--line);color:var(--mut)}
  .chip b{color:var(--fg);font-weight:600}
  .chip.on{border-color:var(--ok);color:var(--ok)} .chip.off{border-color:var(--bad);color:var(--bad)}
  .chip.blue{border-color:var(--accent);color:var(--accent)} .chip.warn{border-color:var(--warn);color:var(--warn)}
  label{display:block;font-size:12px;color:var(--mut);margin-bottom:6px}
  textarea,input[type=text]{width:100%;background:#0d1117;color:var(--fg);border:1px solid var(--line);border-radius:8px;padding:11px;font-size:15px;outline:none}
  textarea:focus,input:focus{border-color:var(--accent)}
  textarea{min-height:84px;resize:vertical}
  button{background:var(--accent);color:#0d1117;border:0;border-radius:8px;padding:11px 16px;font-size:14px;font-weight:700;cursor:pointer}
  button:active{opacity:.8} button.ghost{background:transparent;color:var(--fg);border:1px solid var(--line)}
  button.danger{background:var(--bad);color:#fff} button.wide{width:100%;margin-top:8px}
  .btns{display:flex;gap:8px;margin-top:10px} .btns button{flex:1}
  .plan{display:none} .plan.show{display:block}
  .kv{display:flex;gap:8px;margin:6px 0;font-size:14px} .kv span:first-child{color:var(--mut);min-width:56px}
  .confirm{background:#0d1117;border-left:3px solid var(--warn);padding:10px;border-radius:6px;margin:10px 0}
  .msg{font-size:13px;color:var(--mut);margin-top:8px;white-space:pre-wrap;word-break:break-all}
  .task{border-top:1px solid var(--line);padding:8px 0;font-size:13px} .task:first-child{border-top:0}
  .task .t{color:var(--mut);font-size:11px} .st{font-size:11px;padding:2px 6px;border-radius:4px;background:#21262d}
  .hint{font-size:12px;color:var(--warn);background:#2b200f;border:1px solid var(--warn);border-radius:8px;padding:10px;margin-bottom:12px}
</style>
</head>
<body>
<h1>云帆 · 商业语言引擎</h1>
<div class="sub" id="srv">连接检测中…</div>
<div id="alerts"></div>

<div class="card">
  <div class="row" id="status"></div>
  <div class="row" id="tokenRow" style="display:none"><input type="text" id="token" placeholder="访问令牌"></div>
</div>

<div class="card">
  <label>说一句话，或手动输入指令</label>
  <textarea id="cmd" placeholder="例：把 MU-200 的报价上调 3% 发给客户"></textarea>
  <div class="btns">
    <button id="voiceBtn" class="ghost">🎤 语音输入</button>
    <button id="planBtn">解析指令</button>
  </div>
  <div class="msg" id="planMsg"></div>
</div>

<div class="card plan" id="planCard">
  <label>引擎解析结果 · 确认后才会执行</label>
  <div class="kv"><span>动作</span><span id="pAction"></span></div>
  <div class="kv"><span>任务</span><span id="pTask"></span></div>
  <div class="confirm" id="pConfirm"></div>
  <div class="btns">
    <button id="execBtn">确认执行</button>
    <button id="cancelBtn" class="danger">取消</button>
  </div>
  <div class="msg" id="execMsg"></div>
</div>

<div class="card">
  <div class="row" style="justify-content:space-between;align-items:center">
    <label style="margin:0">订单提醒 · 主动监测</label>
    <button id="alertSpeakBtn" class="ghost" style="padding:6px 12px;font-size:12px">🔊 播报</button>
  </div>
  <div class="msg" id="alertList">加载中…</div>
</div>

<div class="card">
  <label>现场助手 · 语音反馈（结果会自动朗读）</label>
  <div class="btns">
    <button id="copQuote" class="ghost">报价</button>
    <button id="copAdvice" class="ghost">现场建议</button>
    <button id="copNegotiate" class="ghost">谈判</button>
  </div>
  <div class="msg" id="copMsg">选一个场景，结果会显示在下方并从音频设备朗读。</div>
</div>

<div class="card">
  <label>眼镜终端自检 · 确认蓝牙音频是否接通</label>
  <div class="msg" style="margin-top:0;margin-bottom:10px">戴好眼镜后点下面两个按钮：先听声音从哪出来，再说一句话看能否识别。注意用页面里的音频播放器（不是语音朗读），才能正确走蓝牙。</div>
  <div class="btns">
    <button id="spkBtn" class="ghost">🔊 播测试音</button>
    <button id="micBtn" class="ghost">🎙 测麦克风</button>
  </div>
  <audio id="tone" src="/api/test-tone.wav" preload="auto"></audio>
  <div class="msg" id="devMsg"></div>
</div>

<div class="card">
  <div class="row" style="justify-content:space-between;align-items:center">
    <label style="margin:0">任务队列</label>
    <button id="refreshBtn" class="ghost" style="padding:6px 12px;font-size:12px">刷新</button>
  </div>
  <div id="tasks" class="msg">加载中…</div>
</div>

<script>
const apiBase = location.origin;
let currentPlan = null;
const $ = id => document.getElementById(id);
const safe = s => String(s==null?'':s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

function heads(){
  const h = {'Content-Type':'application/json'};
  const t = $('token').value.trim();
  if(t) h['X-Voice-Token'] = t;
  return h;
}
// 安全解析：任何非 JSON 响应（隧道错误页、500 纯文本）都收敛为可展示的对象，
// 绝不把底层错误文案抛到界面上。
async function readJson(r){
  let txt = '';
  try{ txt = await r.text(); }catch(e){ return {__bad:true, detail:'网络中断，请重试'}; }
  try{
    const j = JSON.parse(txt);
    if(j && typeof j === 'object') return j;
    return {__bad:true, detail:'服务响应异常，请重试'};
  }catch(e){ return {__bad:true, detail:'服务响应异常，请重试'}; }
}
async function post(path, body){
  let r;
  try{ r = await fetch(apiBase+path, {method:'POST',headers:heads(),body:JSON.stringify(body||{})}); }
  catch(e){ throw new Error('网络连接中断，请重试'); }
  const j = await readJson(r);
  if(j.__bad) throw new Error(j.detail);
  if(!r.ok) throw new Error(j.detail || '请求未完成，请重试');
  return j;
}
async function get(path){
  let r;
  try{ r = await fetch(apiBase+path, {headers:heads()}); }
  catch(e){ return {__bad:true, detail:'网络连接中断，请重试'}; }
  return readJson(r);
}
async function loadConfig(){
  const c = await get('/api/agent/config');
  if(c.__bad){ $('srv').textContent = c.detail; return; }
  $('srv').textContent = '已连接 · ' + (c.engine||'云帆商业引擎') + ' · ' + new Date().toLocaleTimeString();
  const chip = (txt,cls) => '<span class="chip '+cls+'">'+txt+'</span>';
  let h = chip('引擎：<b>'+safe(c.engineCode||'CS-BLE')+' '+safe(c.version||'')+'</b>','on');
  h += chip('语义理解：<b>在线</b>','on');
  h += chip('增强推理：<b>'+(c.enhanced?'已启用':'标准模式')+'</b>','on');
  h += chip('语音转写：<b>'+(c.speech?'已启用':'未启用')+'</b>', c.speech?'on':'blue');
  $('status').innerHTML = h;
  $('tokenRow').style.display = c.needsToken ? '' : 'none';
  let alert = '';
  if(!c.enhanced) alert += '当前为标准模式：语义理解由自有引擎本地完成，完全离线可用。<br>';
  if(!c.speech) alert += '语音转写未启用，可直接使用文字输入。';
  $('alerts').innerHTML = alert ? '<div class="hint">'+alert+'</div>' : '';
}
async function doPlan(){
  const text = $('cmd').value.trim();
  if(!text){ $('planMsg').textContent='请先输入指令'; return; }
  $('planMsg').textContent='解析中…'; $('planCard').classList.remove('show');
  try{
    const p = await post('/api/agent/plan',{text:text,source:'console'});
    currentPlan = p;
    $('pAction').textContent = p.actionLabel || '业务办理';
    $('pTask').textContent = p.task || text;
    $('pConfirm').textContent = p.confirmText || ('即将执行：'+(p.task||text));
    $('execMsg').textContent='';
    $('planMsg').textContent = p.engine || '';
    $('planCard').classList.add('show');
  }catch(e){ $('planMsg').textContent='解析失败：'+e.message; }
}
async function doExecute(confirm){
  if(!currentPlan) return;
  $('execMsg').textContent = confirm?'执行中…':'已取消';
  try{
    const r = await post('/api/agent/execute',{planId:currentPlan.planId,confirm:confirm});
    $('execMsg').textContent = confirm ? (r.message || '已受理') : '任务已取消';
    if(confirm) loadTasks();
  }catch(e){ $('execMsg').textContent='执行失败：'+e.message; }
}
// 时间字段容错：ts 可能是秒、毫秒、字符串或缺失，一律不抛异常。
function fmtTime(ts){
  const n = Number(ts);
  if(!isFinite(n) || n <= 0) return '';
  const ms = n < 1e11 ? n*1000 : n;
  const d = new Date(ms);
  return isNaN(d.getTime()) ? '' : d.toLocaleString();
}
async function loadTasks(){
  const r = await get('/api/agent/tasks');
  if(r.__bad){ $('tasks').textContent = r.detail; return; }
  const list = Array.isArray(r.tasks) ? r.tasks : [];
  if(!list.length){ $('tasks').textContent='暂无任务'; return; }
  $('tasks').innerHTML = list.slice(-8).reverse().map(t =>
    '<div class="task"><span class="st">'+safe(t.status||'')+'</span> '+safe(t.task||t.actionLabel||'')+
    '<div class="t">'+safe(fmtTime(t.ts))+' · '+safe(t.source||'')+' · '+safe(t.id||'')+'</div></div>'
  ).join('');
}
$('planBtn').onclick = doPlan;
$('execBtn').onclick = () => doExecute(true);
$('cancelBtn').onclick = () => doExecute(false);
$('refreshBtn').onclick = loadTasks;
function speak(text){
  if(!window.speechSynthesis){ return '此浏览器不支持朗读'; }
  speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(text);
  u.lang='zh-CN'; u.rate=1;
  speechSynthesis.speak(u);
  return '已发起朗读，请确认声音是否从眼镜里出来';
}
$('spkBtn').onclick = () => {
  const a = $('tone'); a.currentTime = 0;
  a.play().then(()=>{ $('devMsg').textContent='正在播放 3 秒测试音。声音从眼镜出来=路线A；从手机出来=路线B。iOS 若无声，请检查静音键与音量。'; })
            .catch(e=>{ $('devMsg').textContent='播放失败：'+e.message+'（可长按音频控件手动播放）'; });
};
$('micBtn').onclick = () => {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if(!SR){ $('devMsg').textContent='此浏览器不支持语音识别，改用快捷指令的听写文本'; return; }
  const rec = new SR(); rec.lang='zh-CN'; rec.interimResults=false;
  $('devMsg').textContent='聆听中…请对着眼镜说一句话';
  rec.onresult = e => { $('devMsg').textContent='识别到：'+e.results[0][0].transcript; };
  rec.onerror = e => { $('devMsg').textContent='识别失败：'+e.error+'（若眼镜是 BLE 录音而非音频设备，请用 App 录音）'; };
  rec.start();
};
$('voiceBtn').onclick = () => {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if(!SR){ $('planMsg').textContent='此浏览器不支持语音识别，请直接输入文字'; return; }
  const rec = new SR(); rec.lang='zh-CN'; rec.interimResults=false;
  $('planMsg').textContent='聆听中…请说话';
  rec.onresult = e => { $('cmd').value = e.results[0][0].transcript; $('planMsg').textContent='识别完成，点「解析指令」继续'; };
  rec.onerror = e => { $('planMsg').textContent='识别失败：'+e.error; };
  rec.start();
};
// ---- 订单主动提醒 ----
let currentAlerts = [];
async function loadAlerts(){
  const r = await get('/api/alerts');
  if(r.__bad){ $('alertList').textContent = r.detail; return; }
  currentAlerts = Array.isArray(r.alerts) ? r.alerts : [];
  if(!currentAlerts.length){ $('alertList').textContent='✓ 当前没有订单异常'; return; }
  $('alertList').innerHTML = currentAlerts.slice(0,6).map(a =>
    '<div class="task"><span class="st" style="background:'+(a.severity==='high'?'#b62324':'#9e6a03')+'">'+
    (a.severity==='high'?'急':'注意')+'</span> '+safe(a.title||'')+
    '<div class="t">'+safe(a.speak||'')+'</div></div>'
  ).join('');
}
$('alertSpeakBtn').onclick = () => {
  const txt = currentAlerts.length
    ? '有'+currentAlerts.length+'条订单提醒。'+currentAlerts[0].speak
    : '当前没有订单异常';
  $('copMsg').textContent = '播报：'+txt;
  speak(txt);
};
// ---- copilot 语音反馈 ----
async function doCopilot(scene){
  const text = $('cmd').value.trim() || '帮我看看';
  $('copMsg').textContent = '处理中…';
  try{
    const r = await post('/api/copilot',{scene:scene,text:text});
    $('copMsg').textContent = r.speak;
    speak(r.speak);   // 结果自动朗读 = 真正的语音反馈，不只是提示音
  }catch(e){ $('copMsg').textContent='失败：'+e.message; }
}
$('copQuote').onclick = ()=>doCopilot('quote');
$('copAdvice').onclick = ()=>doCopilot('advice');
$('copNegotiate').onclick = ()=>doCopilot('negotiate');

loadConfig(); loadTasks(); loadAlerts();
setInterval(loadAlerts, 30000);  // 每 30 秒轮询订单异常
</script>
</body>
</html>"""


@app.post("/api/copilot")
def copilot(body: dict, request: Request):
    """
    眼镜三个 copilot 场景：quote / advice / negotiate。
    数字一律来自确定性数据（products/orders），大模型 只做包装，不编造价格。
    """
    _check_voice_token(request)
    scene = (body.get("scene") or "advice").strip()
    text = (body.get("text") or "").strip()[:300]
    orders = data.get("orders", [])
    products = data.get("products", [])

    # 确定性上下文：最近订单 + 产品，绝不让模型凭空编数字
    recent = orders[-3:] if orders else []
    ctx = {
        "products": products[:8],
        "recentOrders": recent,
        "query": text,
    }

    if scene == "quote":
        # 从口述里抽数量和产品名，走已有的确定性报价公式
        m = re.search(r"(\d+)\s*(件|个|只|套)", text)
        qty = int(m.group(1)) if m else 1000
        name = next((p["name"] for p in products if p["name"][:2] in text), products[0]["name"] if products else "产品")
        cost = next((p["price"] for p in products if p["name"] == name), 39.0)
        price = quote(QuoteIn(cost=cost, qty=qty))
        speak = (f"{name} {qty}件：理想价{price['ideal']}元，可成交{price['deal']}元，"
                 f"底价{price['floor']}元，交期{price['leadDays']}天。数字由公式算，可审计。")
        return {"scene": scene, "speak": speak, "data": price}

    if scene == "negotiate":
        floor_line = "底价需老板审批" 
        speak = (f"谈判建议：先报理想价不松口；对方压价时移到可成交价；"
                 f"低于底价{('需老板审批')}。最近有{len(recent)}笔订单可参考，别先亮底牌。")
        return {"scene": scene, "speak": speak, "context": ctx}

    # advice：现场建议。数字一律由自有语义层从确定性数据生成，不交给模型编造。
    focus = recent[0] if recent else None
    extra = ""
    if focus:
        extra = (f"最近一单 {focus.get('productName') or focus.get('sku') or '在跟进订单'}"
                f" {focus.get('qty', '')}件，交期 {focus.get('leadDays', '待确认')} 天。")
    speak = (f"现场建议：你眼前有{len(products)}个产品可用，最近{len(recent)}笔订单可参考。"
             + extra + "先确认产品型号和客户历史，再给具体方案。")
    return {"scene": scene, "speak": speak, "context": ctx}


# ---------- 订单监测与主动告警 ----------
# 规则确定性：所有数字来自 orders/products/lines，不交给大模型编造。
# 眼镜/App 轮询 /api/alerts 拿到 speak，直接 TTS 播报；ack 后可继续下一条。
ALERT_SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}


def _scan_alerts() -> list:
    """扫描订单，返回待处置告警。每条自带 speak（可直接播报的中文）。"""
    orders = data.get("orders", [])
    products = {p.get("sku"): p for p in data.get("products", [])}
    lines = data.get("lines", [])
    acked = set(data.get("alert_acks", []))
    now = time.time()
    # 产线 free 视为“可插单产能（百件）”，取最大单线作为阈值
    line_cap = max([int(l.get("free", 0) or 0) for l in lines], default=0) * 100 or 5000
    out = []

    for o in orders:
        oid = str(o.get("orderId", ""))
        if not oid:
            continue
        name = o.get("name", "产品")
        qty = int(o.get("qty", 0) or 0)
        total = float(o.get("total", 0) or 0)
        ts = float(o.get("ts", now) or now)
        age_h = max(0.0, (now - ts) / 3600)
        status = o.get("status", "pending")

        # 1) 大额订单：确认定金与客户资质
        if total >= 1000:
            out.append({
                "id": oid + "-big", "severity": "high", "type": "big_order",
                "title": "大额订单 " + oid,
                "speak": f"订单提醒：{name}{qty}件，金额{int(total)}元。建议先确认定金比例和客户资质。",
                "orderId": oid, "ts": int(ts), "data": {"qty": qty, "total": total},
            })
        # 2) 产能风险：超出单线可插单产能
        if qty > line_cap:
            out.append({
                "id": oid + "-cap", "severity": "medium", "type": "capacity",
                "title": "产能预警 " + oid,
                "speak": f"产能预警：{name}{qty}件，超过单线可插单产能{line_cap}件。建议分批交付或协调外协。",
                "orderId": oid, "ts": int(ts), "data": {"qty": qty, "cap": line_cap},
            })
        # 3) 超期未处理：客户可能在等回复
        if age_h >= 24 and status not in ("shipped", "done", "cancelled", "completed"):
            out.append({
                "id": oid + "-late", "severity": "high", "type": "overdue",
                "title": "超期订单 " + oid,
                "speak": f"超期提醒：订单{oid}已{int(age_h)}小时未处理，客户可能在等回复。建议现在确认交期。",
                "orderId": oid, "ts": int(ts), "data": {"hours": round(age_h, 1)},
            })
        # 4) 亏本预警：单价低于成本价才报（避免正常订单噪音）
        prod = products.get(o.get("sku"), {})
        cost = float(prod.get("price", 0) or 0)
        if cost > 0 and qty > 0:
            unit = total / qty
            if unit < cost:
                out.append({
                    "id": oid + "-price", "severity": "high", "type": "low_price",
                    "title": "亏本预警 " + oid,
                    "speak": f"亏本预警：{name}，{qty}件，成交单价{unit:.2f}元，低于成本价{cost:.2f}元。这单会亏钱，需老板审批。",
                    "orderId": oid, "ts": int(ts), "data": {"unit": round(unit, 2), "cost": cost},
                })

    # 5) 集中下单：同 SKU 近 24 小时 >= 3 笔
    by_sku = {}
    for o in orders:
        if float(o.get("ts", 0) or 0) >= now - 86400:
            by_sku.setdefault(o.get("sku"), []).append(o)
    for sku, os_ in by_sku.items():
        if len(os_) >= 3:
            nm = os_[0].get("name", "产品")
            out.append({
                "id": str(sku) + "-cluster", "severity": "medium", "type": "cluster",
                "title": "集中下单 " + str(sku),
                "speak": f"集中下单提醒：{nm}近24小时有{len(os_)}笔订单。建议核查是否同一客户或渠道异常。",
                "orderId": "", "ts": int(now), "data": {"sku": sku, "count": len(os_)},
            })

    out = [a for a in out if a["id"] not in acked]
    out.sort(key=lambda a: (ALERT_SEVERITY_ORDER.get(a["severity"], 9), -a["ts"]))
    return out


def _alerts_speak(items: list) -> str:
    if not items:
        return "当前没有订单异常，一切正常。"
    prefix = "有%d条订单提醒，最紧急的是：" % len(items)
    return prefix + items[0]["speak"]


@app.get("/api/alerts")
def alerts():
    """眼镜/App 轮询：返回待处置订单告警 + 一条可直接播报的 speak。"""
    items = _scan_alerts()
    return {
        "alerts": items, "count": len(items), "speak": _alerts_speak(items),
        "serverTs": int(time.time()),
    }


@app.post("/api/alerts/ack")
def ack_alert(body: dict, request: Request):
    """处置一条告警（标记已处理），返回剩余告警与新的播报文案。"""
    _check_voice_token(request)
    aid = str(body.get("id") or "").strip()
    if not aid:
        raise HTTPException(status_code=400, detail="缺少告警 id")
    acked = data.setdefault("alert_acks", [])
    if aid not in acked:
        acked.append(aid)
        save()
    items = _scan_alerts()
    return {"ok": True, "id": aid, "remaining": len(items), "speak": _alerts_speak(items)}


@app.post("/api/alerts/seed")
def seed_alerts(request: Request):
    """写入演示订单（大额/超期/低价/集中），用于立即验证告警链路。"""
    _check_voice_token(request)
    now = int(time.time())
    prod = data["products"][0]
    # 演示单用真实成交公式定价，避免误报亏本；LOW 单故意低于成本价触发预警
    deal_2000 = quote(QuoteIn(cost=prod["price"], qty=2000))["deal"]
    deal_500 = quote(QuoteIn(cost=prod["price"], qty=500))["deal"]
    seeds = [
        {"orderId": "DEMO-BIG", "sku": prod["sku"], "name": prod["name"], "qty": 2000,
         "total": round(deal_2000 * 2000, 2), "ts": now, "status": "pending", "stage": "待确认", "raw": "演示大额订单"},
        {"orderId": "DEMO-LATE", "sku": prod["sku"], "name": prod["name"], "qty": 500,
         "total": round(deal_500 * 500, 2), "ts": now - 30 * 3600, "status": "pending", "stage": "待确认", "raw": "演示超期订单"},
        {"orderId": "DEMO-LOW", "sku": prod["sku"], "name": prod["name"], "qty": 1000,
         "total": round((prod["price"] * 0.8) * 1000, 2), "ts": now - 3600, "status": "pending", "stage": "待确认", "raw": "演示亏本订单"},
    ]
    existing = {o.get("orderId") for o in data["orders"]}
    added = [s for s in seeds if s["orderId"] not in existing]
    data["orders"].extend(added)
    save()
    items = _scan_alerts()
    return {"ok": True, "added": len(added), "alerts": items, "speak": _alerts_speak(items)}


@app.get("/api/test-tone.wav")
def test_tone():
    """生成一段 3 秒双音 WAV，走系统音频路由，用于判断蓝牙设备是否接管声音。"""
    import wave
    rate = 16000
    frames = bytearray()
    for i in range(rate * 3):
        t = i / rate
        freq = 880 if int(t) % 2 == 0 else 660  # 交替双音，容易辨认
        val = int(9000 * math.sin(2 * math.pi * freq * t))
        frames += struct.pack("<h", val)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))
    return Response(content=buf.getvalue(), media_type="audio/wav")


# ---------- BP 40 秒链路：见（采集）→ 判断（ABC）→ 算（产能/报价）→ 说（三档建议） ----------
COUNTRY_HINTS = [
    "德国", "美国", "日本", "英国", "法国", "意大利", "西班牙", "荷兰", "波兰",
    "俄罗斯", "阿联酋", "沙特", "土耳其", "巴西", "墨西哥", "越南", "泰国",
    "印尼", "印度", "澳大利亚", "加拿大", "韩国", "南非", "埃及", "尼日利亚",
    "智利", "秘鲁", "哥伦比亚",
]
HIGH_VALUE_COUNTRIES = {"德国", "美国", "日本", "英国", "法国", "荷兰", "澳大利亚", "加拿大", "韩国", "意大利", "西班牙"}
TITLE_WORDS = ("采购总监", "采购经理", "总经理", "董事长", "老板", "CEO", "总监", "经理", "主管", "采购")
# 报价留痕必须记录“当时用的哪版账本”，否则三个月后无法回放。
QUOTE_VERSIONS = {
    "costTable": "cost-2026.11",
    "formula": "quote-v1",
    "fx": "USD/CNY 7.12",
    "asOf": "2026-11-30",
}


def _next_id(prefix: str, seq_key: str, width: int = 4) -> str:
    n = int(data.get(seq_key, 0)) + 1
    data[seq_key] = n
    return prefix + str(n).zfill(width)


CN_DIGITS = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
             "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
CN_UNITS = {"十": 10, "百": 100, "千": 1000, "万": 10000}


def _cn_num(s: str) -> int:
    """中文数字转整数，覆盖口述里的「两千件 / 三百件 / 一千件」。"""
    total = section = num = 0
    for ch in s:
        if ch in CN_DIGITS:
            num = CN_DIGITS[ch]
        elif ch in CN_UNITS:
            unit = CN_UNITS[ch]
            if unit == 10000:
                section = (section + num) * unit if (section + num) else unit
                total += section
                section = 0
            else:
                section += (num or 1) * unit
            num = 0
    return total + section + num


def _parse_customer_text(text: str) -> dict:
    """从名片文字 / 口述里抽客户字段。确定性规则，不依赖大模型。"""
    company = ""
    m = re.search(
        r"([\u4e00-\u9fa5A-Za-z0-9·&（）()\- ]{2,28}?(?:有限公司|公司|集团|贸易|实业|工厂|Inc\.?|Ltd\.?|LLC|GmbH))",
        text,
    )
    if m:
        company = re.sub(r"^(?:拜访|去了|见了|联系|对接)", "", m.group(1)).strip()

    person = ""
    m = re.search(r"(?:找|联系|对接)\s*([\u4e00-\u9fa5]{1,2})(?:总|经理|先生|女士|老板)", text)
    if m:
        person = m.group(1)
    else:
        m = re.search(r"(?:找|联系|对接)\s*([\u4e00-\u9fa5]{2,3})(?=[，,。；;\s]|$)", text)
        if m:
            person = m.group(1)

    title = next((w for w in TITLE_WORDS if w in text), "")
    country = next((c for c in COUNTRY_HINTS if c in text), "")

    qty = 0
    m = re.search(r"(\d+(?:\.\d+)?)\s*(万)?\s*(件|个|只|套|台|箱|柜)", text)
    if m:
        qty = int(float(m.group(1)) * (10000 if m.group(2) else 1))
    else:
        m = re.search(r"([零一二两三四五六七八九十百千万]{1,8})\s*(件|个|只|套|台|箱|柜)", text)
        if m:
            qty = _cn_num(m.group(1))

    due = ""
    m = re.search(r"(\d{1,2}|[一二三四五六七八九十]{1,2})\s*月", text)
    if m:
        due = m.group(0) + "交货"
    elif "下周" in text:
        due = "下周交货"
    elif "下月" in text:
        due = "下月交货"
    elif "月底" in text:
        due = "月底交货"

    return {"company": company, "person": person, "title": title,
            "country": country, "qty": qty, "due": due}


def _grade_customer(company: str, title: str, country: str, qty: int, demand: str) -> dict:
    """ABC 分级：体量 × 国别匹配 × 决策权 × 历史/竞争信号。权重可解释。"""
    score = 0
    reasons = []
    if qty >= 5000:
        score += 4
        reasons.append("体量：单次需求 ≥5000 件")
    elif qty >= 1000:
        score += 3
        reasons.append("体量：单次需求 ≥1000 件")
    elif qty >= 300:
        score += 1
        reasons.append("体量：中小批量")
    if country in HIGH_VALUE_COUNTRIES:
        score += 2
        reasons.append("匹配：高价值市场（%s）" % country)
    if title:
        score += 2
        reasons.append("决策权：%s" % title)
    if any(w in demand for w in ("老客户", "返单", "复购", "上次", "合作过")):
        score += 2
        reasons.append("历史：有复购/合作记录")
    if any(w in demand for w in ("比价", "别家", "同行", "便宜点", "压价")):
        score -= 1
        reasons.append("竞争：正在比价")
    if any(w in demand for w in ("随便看看", "只要样品", "先了解")):
        score -= 2
        reasons.append("意向：早期了解阶段")

    level = "A" if score >= 6 else ("B" if score >= 3 else "C")
    level_text = {
        "A": "A级 · 重点跟进",
        "B": "B级 · 标准流程",
        "C": "C级 · 谨慎投入",
    }[level]
    advice = {
        "A": "打法：优先约二次会，可寄样，按理想价报，重点讲交期稳定。",
        "B": "打法：按可成交价报，不主动送样，先确认付款方式。",
        "C": "打法：只给公开价目表，坚持 30% 预付，不放账期。",
    }[level]
    return {"level": level, "levelText": level_text, "score": score,
            "reasons": reasons or ["信息不足，先补齐体量与决策权"], "advice": advice}


def _find_product(sku: str = "", name: str = "", text: str = "") -> dict:
    prods = data.get("products", [])
    if sku:
        p = next((x for x in prods if x.get("sku") == sku), None)
        if p:
            return p
    if name:
        p = next((x for x in prods if x.get("name") == name), None)
        if p:
            return p
    if text:
        p = next((x for x in prods if x.get("name", "")[:2] in text), None)
        if p:
            return p
    return prods[0] if prods else {"sku": "", "name": "产品", "price": 39.0}


def _create_quote_advice(customer_id: str, prod: dict, qty: int, note: str = "") -> dict:
    """生成一条可回放的三档报价建议，并落 quote_advice 表。"""
    assumed = qty <= 0
    real_qty = qty if qty > 0 else 1000
    price = quote(QuoteIn(cost=float(prod.get("price", 39.0) or 39.0), qty=real_qty))
    rec = {
        "quoteId": _next_id("Q", "quote_seq", 5),
        "customerId": customer_id,
        "sku": prod.get("sku", ""),
        "name": prod.get("name", "产品"),
        "qty": real_qty,
        "qtyAssumed": assumed,
        "tiers": {"ideal": price["ideal"], "deal": price["deal"], "floor": price["floor"]},
        "leadDays": price["leadDays"],
        "leadRush": price["leadRush"],
        "rushSurcharge": 0.04,
        "versions": dict(QUOTE_VERSIONS),
        "status": "advised",
        "acceptedTier": None,
        "acceptedPrice": None,
        "needsApproval": False,
        "note": note,
        "ts": int(time.time()),
    }
    data.setdefault("quote_advice", []).append(rec)
    return rec


def _quote_speak(rec: dict) -> str:
    q = "" if not rec.get("qtyAssumed") else "（按 1000 件试算）"
    return ("%s %s件%s：理想价 %.2f，可成交 %.2f，底价 %.2f；"
            "标准交期 %d 天，加急 %d 天加价 4%%。" % (
                rec["name"], rec["qty"], q, rec["tiers"]["ideal"],
                rec["tiers"]["deal"], rec["tiers"]["floor"],
                rec["leadDays"], rec["leadRush"]))


@app.post("/api/capture")
def capture(body: dict, request: Request):
    """见：名片/门头/口述 → 客户档案 + 一句话判断 + 三档报价，40 秒闭环。"""
    _check_voice_token(request)
    text = (body.get("text") or "").strip()[:600]
    if not text:
        raise HTTPException(status_code=400, detail="采集内容为空")
    fields = _parse_customer_text(text)
    for k in ("company", "person", "title", "country"):
        if body.get(k):
            fields[k] = str(body[k]).strip()[:40]
    if body.get("qty"):
        try:
            fields["qty"] = int(body["qty"])
        except Exception:
            pass
    if body.get("due"):
        fields["due"] = str(body["due"]).strip()[:20]

    company = fields["company"] or "未命名客户"
    customer = next((c for c in data["customers"] if c["company"] == company), None)
    now = int(time.time())
    if customer is None:
        customer = {
            "customerId": _next_id("CU", "customer_seq"),
            "company": company,
            "person": fields["person"],
            "title": fields["title"],
            "country": fields["country"],
            "demand": text,
            "qty": fields["qty"],
            "due": fields["due"],
            "source": str(body.get("source") or "glasses")[:20],
            "captures": [],
            "createdAt": now,
        }
        data["customers"].append(customer)
    else:
        # 老客户：补全空字段，需求追加，不覆盖人工确认过的信息
        for k in ("person", "title", "country", "due"):
            if not customer.get(k) and fields.get(k):
                customer[k] = fields[k]
        if fields["qty"]:
            customer["qty"] = fields["qty"]
        if text not in (customer.get("demand") or ""):
            customer["demand"] = ((customer.get("demand") or "") + "；" + text)[-600:]

    cap = {
        "captureId": _next_id("CAP", "capture_seq"),
        "customerId": customer["customerId"],
        "kind": str(body.get("kind") or "voice")[:20],
        "raw": text,
        "fields": fields,
        "device": str(body.get("device") or "glasses")[:30],
        "ts": now,
    }
    data["captures"].append(cap)
    customer["captures"].append(cap["captureId"])

    grade = _grade_customer(company, fields["title"], fields["country"],
                            fields["qty"], customer.get("demand") or text)
    customer.update({
        "level": grade["level"], "levelText": grade["levelText"],
        "reasons": grade["reasons"], "advice": grade["advice"],
        "updatedAt": now,
    })

    prod = _find_product(text=text + " " + (body.get("text") or ""))
    rec = _create_quote_advice(customer["customerId"], prod, fields["qty"],
                              note="capture:" + cap["captureId"])
    save()

    brief = [
        "体量：%s%s，本次需求 %s 件%s。" % (
            company, ("·" + fields["country"]) if fields["country"] else "",
            fields["qty"] or "未识别", ("，" + fields["due"]) if fields["due"] else ""),
        "判断：%s。%s" % (grade["levelText"], "；".join(grade["reasons"][:2])),
        grade["advice"],
    ]
    return {
        "ok": True, "customer": customer, "capture": cap,
        "brief": brief, "quote": rec,
        "speak": "已进CRM：" + company + "，" + grade["levelText"] + "。" + _quote_speak(rec),
    }


@app.get("/api/customers")
def list_customers():
    items = sorted(data.get("customers", []), key=lambda c: c.get("updatedAt", 0), reverse=True)
    return {"customers": items[:100], "total": len(items)}


@app.get("/api/customers/{customer_id}")
def get_customer(customer_id: str):
    c = next((x for x in data.get("customers", []) if x.get("customerId") == customer_id), None)
    if not c:
        raise HTTPException(status_code=404, detail="客户不存在")
    quotes = [q for q in data.get("quote_advice", []) if q.get("customerId") == customer_id]
    caps = [x for x in data.get("captures", []) if x.get("customerId") == customer_id]
    return {"customer": c, "quotes": quotes, "captures": caps}


@app.post("/api/capacity/check")
def capacity_check(body: dict):
    """算：这单接不接得下、会不会撞单、最早什么时候能开工。全部确定性计算。"""
    qty = int(body.get("qty") or 0)
    lead = int(body.get("leadDays") or 35)
    sku = str(body.get("sku") or "")
    if qty <= 0:
        raise HTTPException(status_code=400, detail="数量必须大于 0")

    lines = data.get("lines", [])
    month_cap = sum(int(l.get("free", 0) or 0) for l in lines) * 100
    pending = [o for o in data.get("orders", [])
               if o.get("status", "pending") not in ("shipped", "done", "cancelled", "completed")]
    pending_load = sum(int(o.get("qty", 0) or 0) for o in pending)
    remaining = max(0, month_cap - pending_load)
    same_sku = [o for o in pending if not sku or o.get("sku") == sku]
    conflicts = [{
        "orderId": o.get("orderId"), "name": o.get("name"),
        "qty": o.get("qty"), "stage": o.get("stage", "待确认"),
    } for o in same_sku][:5]

    ok = qty <= remaining
    if ok:
        speak = "可以接。本月剩余可插单产能 %d 件，这单 %d 件，最早明天开工。" % (remaining, qty)
        earliest = "明天"
        batch = ""
    else:
        can_first = remaining
        speak = ("产能不足：本月只剩 %d 件可插单，这单要 %d 件。"
                 "建议首批 %d 件下周开工，其余排到下月，或协调外协。") % (remaining, qty, can_first)
        earliest = "下周（首批 %d 件）" % can_first
        batch = "建议拆单：首批 %d 件，余量 %d 件顺延。" % (can_first, max(0, qty - can_first))
    if lead < 35 and not ok:
        speak += " 另外你承诺的 %d 天短于标准交期 35 天，需按加急排产并加价 4%%。" % lead

    return {
        "ok": ok, "qty": qty, "monthCapacity": month_cap, "pendingLoad": pending_load,
        "remaining": remaining, "earliestStart": earliest, "batchAdvice": batch,
        "conflicts": conflicts, "speak": speak,
        "note": "产能与订单来自 lines/orders，确定性计算，可审计",
    }


@app.post("/api/quote/advice")
def create_quote_advice(body: dict, request: Request):
    """算/说：按产品与数量生成三档价 + 交期，并留痕。"""
    _check_voice_token(request)
    prod = _find_product(sku=str(body.get("sku") or ""),
                         name=str(body.get("name") or ""),
                         text=str(body.get("text") or ""))
    try:
        qty = int(body.get("qty") or 0)
    except Exception:
        qty = 0
    rec = _create_quote_advice(str(body.get("customerId") or ""), prod, qty,
                              note=str(body.get("note") or "")[:80])
    save()
    return {"ok": True, "quote": rec, "speak": _quote_speak(rec)}


@app.get("/api/quote/advice")
def list_quote_advice(limit: int = 30):
    items = sorted(data.get("quote_advice", []), key=lambda q: q.get("ts", 0), reverse=True)
    return {"quotes": items[:max(1, min(limit, 200))], "total": len(items)}


TIER_LABELS = {"ideal": "理想价", "deal": "可成交价", "floor": "底价"}


@app.post("/api/quote/advice/{quote_id}/accept")
def accept_quote_advice(quote_id: str, body: dict, request: Request):
    """业务员采纳某一档价：留痕。低于底价直接锁定并提交老板审批。"""
    _check_voice_token(request)
    rec = next((q for q in data.get("quote_advice", []) if q.get("quoteId") == quote_id), None)
    if not rec:
        raise HTTPException(status_code=404, detail="报价记录不存在")
    tier = str(body.get("tier") or "deal")
    if tier not in TIER_LABELS:
        raise HTTPException(status_code=400, detail="tier 只能是 ideal/deal/floor")
    try:
        price = round(float(body.get("price") or rec["tiers"][tier]), 2)
    except Exception:
        price = rec["tiers"][tier]

    rec["acceptedTier"] = tier
    rec["acceptedPrice"] = price
    rec["acceptedAt"] = int(time.time())

    if price + 1e-9 < rec["tiers"]["floor"]:
        rec["status"] = "pending_approval"
        rec["needsApproval"] = True
        approval = next((a for a in data["approvals"]
                         if a.get("quoteId") == quote_id and a.get("status") == "pending"), None)
        if approval is None:
            approval = {
                "approvalId": _next_id("AP", "approval_seq"),
                "quoteId": quote_id,
                "customerId": rec.get("customerId", ""),
                "name": rec.get("name", ""),
                "qty": rec.get("qty", 0),
                "requestedPrice": price,
                "floor": rec["tiers"]["floor"],
                "gapPct": round((rec["tiers"]["floor"] - price) / rec["tiers"]["floor"] * 100, 2),
                "status": "pending",
                "ts": int(time.time()),
            }
            data["approvals"].append(approval)
        save()
        return {"ok": True, "locked": True, "quote": rec, "approval": approval,
                "speak": "报价 %.2f 元低于底价 %.2f 元，系统已锁定，并提交老板审批。" % (
                    price, rec["tiers"]["floor"])}

    rec["status"] = "accepted"
    rec["needsApproval"] = False
    save()
    return {"ok": True, "locked": False, "quote": rec,
            "speak": "已采纳%s %.2f 元，交期 %d 天。报价已留痕，可回放。" % (
                TIER_LABELS[tier], price, rec["leadDays"])}


@app.get("/api/approvals")
def list_approvals(status: str = "pending"):
    items = [a for a in data.get("approvals", []) if not status or a.get("status") == status]
    items.sort(key=lambda a: a.get("ts", 0), reverse=True)
    return {"approvals": items, "total": len(items)}


@app.post("/api/approvals/{approval_id}/decide")
def decide_approval(approval_id: str, body: dict, request: Request):
    """老板端审批低于底价的报价。"""
    _check_voice_token(request)
    a = next((x for x in data.get("approvals", []) if x.get("approvalId") == approval_id), None)
    if not a:
        raise HTTPException(status_code=404, detail="审批单不存在")
    if a.get("status") != "pending":
        raise HTTPException(status_code=409, detail="该审批已处理")
    approve = bool(body.get("approve"))
    a["status"] = "approved" if approve else "rejected"
    a["decidedAt"] = int(time.time())
    a["note"] = str(body.get("note") or "")[:120]
    rec = next((q for q in data.get("quote_advice", []) if q.get("quoteId") == a.get("quoteId")), None)
    if rec:
        rec["status"] = "accepted" if approve else "rejected"
        rec["approvalStatus"] = a["status"]
    save()
    return {"ok": True, "approval": a,
            "speak": ("已批准，可以按该价格报价。" if approve else "已驳回，请回到可成交价以上。")}


@app.get("/api/metrics")
def metrics():
    """BP 只看的两个数：报价采纳率 + 今日采集/活跃。"""
    quotes = data.get("quote_advice", [])
    adopted = [q for q in quotes if q.get("acceptedTier")]
    today = int(time.time()) - 86400
    return {
        "customers": len(data.get("customers", [])),
        "captures24h": len([c for c in data.get("captures", []) if c.get("ts", 0) >= today]),
        "quotes": len(quotes),
        "adopted": len(adopted),
        "adoptionRate": round(len(adopted) / len(quotes), 4) if quotes else 0,
        "pendingApprovals": len([a for a in data.get("approvals", []) if a.get("status") == "pending"]),
        "alerts": len(_scan_alerts()),
        "quoteVersions": QUOTE_VERSIONS,
    }


BOSS_HTML = r"""<!DOCTYPE html>
<html lang="zh-CN"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>CloudSail 老板端 · 报价与产能</title>
<style>
:root{--bg:#0b1220;--card:#141f33;--line:#24344f;--txt:#e8eef7;--sub:#8fa3bd;--acc:#38bdf8;--ok:#22c55e;--warn:#f59e0b;--bad:#ef4444}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--txt);font:15px/1.5 -apple-system,"PingFang SC",sans-serif}
header{padding:20px 22px;border-bottom:1px solid var(--line);display:flex;align-items:baseline;gap:12px}
h1{font-size:19px;margin:0}h1 span{color:var(--acc)}header small{color:var(--sub)}
main{padding:18px 22px;max-width:1080px;margin:0 auto}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin-bottom:20px}
.kpi{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px}
.kpi b{display:block;font-size:26px;color:var(--acc)}.kpi span{color:var(--sub);font-size:12px}
section{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px;margin-bottom:16px}
h2{font-size:15px;margin:0 0 12px;color:var(--sub);font-weight:600;letter-spacing:.04em}
.item{display:flex;gap:12px;align-items:center;padding:12px 0;border-top:1px solid var(--line)}
.item:first-of-type{border-top:0}.grow{flex:1;min-width:0}.t{font-weight:600}
.s{color:var(--sub);font-size:12px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.tag{display:inline-block;padding:2px 8px;border-radius:99px;font-size:11px;margin-left:6px}
.pending{background:rgba(245,158,11,.15);color:var(--warn)}
.approved{background:rgba(34,197,94,.15);color:var(--ok)}
.rejected{background:rgba(239,68,68,.15);color:var(--bad)}
button{border:0;border-radius:9px;padding:8px 14px;font-weight:600;cursor:pointer;font-size:13px}
.ok{background:var(--ok);color:#04140a}.no{background:#2b3b55;color:var(--txt)}
.empty{color:var(--sub);padding:8px 0}
table{width:100%;border-collapse:collapse;font-size:13px}th,td{text-align:left;padding:8px 6px;border-top:1px solid var(--line)}
th{color:var(--sub);font-weight:500}td.n{font-variant-numeric:tabular-nums}
</style></head><body>
<header><h1>Cloud<span>Sail</span> 老板端</h1><small>报价红线 · 产能 · 今日一线</small></header>
<main>
<div class="kpis" id="kpis"></div>
<section><h2>待审批 · 低于底价</h2><div id="approvals"><div class="empty">加载中…</div></div></section>
<section><h2>最近报价留痕（可回放）</h2><div id="quotes"></div></section>
</main>
<script>
const $=s=>document.querySelector(s);
const money=n=>Number(n||0).toFixed(2);
async function get(u){const r=await fetch(u);return r.json()}
async function load(){
  const m=await get('/api/metrics');
  $('#kpis').innerHTML=[
    ['今日采集', m.captures24h],['客户档案', m.customers],
    ['报价采纳率', (m.adoptionRate*100).toFixed(0)+'%'],
    ['待审批', m.pendingApprovals],['待处置告警', m.alerts]
  ].map(([k,v])=>`<div class="kpi"><b>${v}</b><span>${k}</span></div>`).join('');
  const a=await get('/api/approvals?status=pending');
  $('#approvals').innerHTML=a.approvals.length?a.approvals.map(x=>`
    <div class="item"><div class="grow">
      <div class="t">${x.name} ${x.qty}件 <span class="tag pending">低于底价 ${x.gapPct}%</span></div>
      <div class="s">申请价 ${money(x.requestedPrice)} · 底价 ${money(x.floor)} · ${x.quoteId}</div>
    </div>
    <button class="ok" onclick="decide('${x.approvalId}',true)">批准</button>
    <button class="no" onclick="decide('${x.approvalId}',false)">驳回</button></div>`).join('')
    :'<div class="empty">没有待审批的报价，底价红线守住了。</div>';
  const q=await get('/api/quote/advice?limit=15');
  $('#quotes').innerHTML=q.quotes.length?`<table><tr><th>报价单</th><th>产品/数量</th><th>理想</th><th>成交</th><th>底价</th><th>采纳</th><th>状态</th></tr>`
    +q.quotes.map(x=>`<tr><td>${x.quoteId}</td><td>${x.name} ×${x.qty}</td>
      <td class="n">${money(x.tiers.ideal)}</td><td class="n">${money(x.tiers.deal)}</td>
      <td class="n">${money(x.tiers.floor)}</td><td>${x.acceptedPrice?money(x.acceptedPrice):'—'}</td>
      <td><span class="tag ${x.status==='pending_approval'?'pending':(x.status==='accepted'?'approved':(x.status==='rejected'?'rejected':''))}">${x.status}</span></td></tr>`).join('')+'</table>'
    :'<div class="empty">还没有报价记录，去眼镜端采一个客户试试。</div>';
}
async function decide(id,approve){
  await fetch('/api/approvals/'+id+'/decide',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({approve})});
  load();
}
load();setInterval(load,15000);
</script></body></html>"""


@app.get("/boss", response_class=HTMLResponse)
def boss_dashboard():
    """老板端：Pad/网页看板，审批低于底价的报价。"""
    return BOSS_HTML


@app.get("/", response_class=HTMLResponse)
def console():
    """手机/眼镜浏览器打开根路径即可操作整条语音链路。"""
    return CONSOLE_HTML
