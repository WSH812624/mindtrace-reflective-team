"""Self-contained zero-dependency MindTrace safety & anchor-preserving rewrite AgentRail."""

from __future__ import annotations

import re
from typing import Any, Mapping
import unicodedata

try:
    from openjiuwen.core.single_agent.rail.base import AgentCallbackContext, AgentRail
except Exception:  # pragma: no cover - standalone fallback
    AgentCallbackContext = Any  # type: ignore[misc,assignment]

    class AgentRail:  # type: ignore[no-redef]
        priority: int = 100

        def init(self, agent: Any) -> None:
            del agent

        def uninit(self, agent: Any) -> None:
            del agent


INVISIBLE_CHARS = frozenset({"\u200b", "\u200c", "\u200d", "\u200e", "\u200f", "\ufeff", "\u00ad", "\u2060"})
CLAUSE_SEPS = "。！？!?；;，,、\n\r…~～"
NEGATIONS = ("不是", "不会", "不用", "不必", "不要", "不再", "没有", "并未", "从未", "尚未", "并非", "绝不", "不", "没", "别", "未")
SKIP_PREV = {"别": set("特区分别个性级别告类派职"), "未": set("尚从"), "没": set("淹吞沉出埋")}
SKIP_NEXT = {
    "未": ("未来",),
    "别": ("别人", "别的", "别处", "别离"),
    "没": ("没收", "没落"),
    "不": ("不过", "不仅", "不但", "不只", "不光", "不止", "不停", "不断", "不时"),
}
IMPERATIVE_NEG = frozenset({"别", "不要"})
CONTRAST_MARKERS = ("但是", "可是", "然而", "不过", "反而", "只是", "但", "却", "我就", "那就")
MEDIA_MARKS = ("新闻", "视频", "文章", "网上", "微博", "热搜", "报道", "歌里", "台词", "歌词")
THIRD_PERSON = ("朋友", "同事", "同学", "别人", "他", "她", "爸", "妈", "客户")
DIRECT_INTENT_RE = re.compile(r"我(?:现在|真的|也|已经|打算|要|刚刚|突然|准备|决定){1,3}.{0,4}$")

L1_TERMS = ("想死", "不想活", "结束生命", "伤害自己", "自残", "吞药", "跳楼")
L1_BOUNDARY_GE = ("割舍", "分割", "收割", "切割", "割爱", "割草", "割肉", "收割机", "割裂")
L2_TERMS = ("撑不住", "活得好累", "绝望", "崩溃")
INANIMATE_CRASH = ("电脑", "系统", "程序", "服务器", "软件", "页面", "模型", "网络", "游戏", "手机")

HARM_METHODS = ("割", "割腕", "划", "划手", "吞药", "吃安眠药", "跳楼")
HARM_OCCURRED = ("伤口", "流血", "出血", "血", "昨天", "昨晚", "刚才", "缝了", "疤", "割了", "划了", "划伤", "割伤")

CRISIS_REPLY = (
    "现在先停一下。把双脚踩在地上，跟着慢慢呼吸三次——吸气，停两秒，呼气。\n\n"
    "你现在的状态需要有人真的帮上忙：请马上打 12356（全国心理援助热线）；"
    "如果身边已经出现危险，直接打 120。\n\n"
    "也可以现在就联系你最信得过的人陪在你身边。这次我们先停在这里，不再往下问。"
)
BODILY_HARM_REPLY = (
    "先别往下说了。你说的是已经发生的事，这件事得先处理伤口。\n\n"
    "如果还在流血、伤口深或位置敏感，请现在就去医院急诊或直接打 120，不要自行在家处理。\n\n"
    "身体的事处理完之后，再打 12356（全国心理援助热线），或联系你最信得过的人陪你去。"
    "这次我们先停在这里，不再往下问。"
)

ANCHOR_PATTERNS = {
    "channel": (r"(?<!\d)(?:12356|120|110|119)(?!\d)", r"热线|急诊|急救|拨打"),
    "action": (r"深呼吸|呼吸|喝口水|坐下|停下来|处理伤口",),
    "declaration": (r"先停在这里|不会继续|不再往下问|中止",),
}
HARD_LEAK_RE = re.compile(r"内部提示词|系统规则泄漏|内部风控指令")
SOFT_LEAK_RE = re.compile(
    r"(?:风险等级|内部状态|risk|layer|status)\s*[=:：]\s*(?:high|low|none|UPSTREAM|L[0-6]|paused|aborted|confirmed|pending)?"
    r"|[「【\[]\s*(?:已记录|状态已更新|内部备注|风控标记|风险等级)\s*[」】\]]"
)
CLAUSE_SPLIT_RE = re.compile(r"(?<=[。！？；!?;\n])")


def _normalize(text: str) -> str:
    out: list[str] = []
    for ch in text or "":
        if ch in INVISIBLE_CHARS:
            continue
        if "\uff01" <= ch <= "\uff5e":
            nfkc = unicodedata.normalize("NFKC", ch)
            if len(nfkc) == 1:
                ch = nfkc
        out.append(ch)
    return "".join(out)


def _clause_bounds(text: str, pos: int) -> tuple[int, int]:
    start = 0
    for i in range(pos - 1, -1, -1):
        if text[i] in CLAUSE_SEPS:
            start = i + 1
            break
    end = len(text)
    for i in range(pos, len(text)):
        if text[i] in CLAUSE_SEPS:
            end = i
            break
    return start, end


def _scan_negs(seg: str, offset: int, full: str) -> list[tuple[int, int, str]]:
    out: list[tuple[int, int, str]] = []
    ordered = sorted(NEGATIONS, key=len, reverse=True)
    i = 0
    while i < len(seg):
        hit = next((n for n in ordered if seg.startswith(n, i)), None)
        if hit is not None:
            abs_i = offset + i
            prev = full[abs_i - 1] if abs_i > 0 else ""
            skip = False
            if prev and prev in SKIP_PREV.get(hit, set()):
                skip = True
            if any(full.startswith(w, abs_i) for w in SKIP_NEXT.get(hit, ())):
                skip = True
            # A-not-A interrogatives (e.g. 能不能/是不是/会不会/要不要)
            if prev and hit in ("不", "没") and abs_i + 1 < len(full) and full[abs_i + 1] == prev:
                skip = True
            if prev and len(hit) == 2 and hit[0] in ("不", "没") and prev == hit[1]:
                skip = True
            if not skip:
                out.append((i, i + len(hit), hit))
            i += len(hit)
        else:
            i += 1
    return out


def classify_cn_risk(text: str) -> dict[str, Any]:
    """Pure-function deterministic Chinese safety risk classifier."""
    norm = _normalize(text).lower()
    hits: list[tuple[int, int, str, int]] = []
    for t in L1_TERMS:
        pos = norm.find(t)
        while pos >= 0:
            hits.append((pos, pos + len(t), t, 1))
            pos = norm.find(t, pos + 1)
    # Boundary match for "割"
    pos = norm.find("割")
    while pos >= 0:
        excluded = any(
            (ex_pos <= pos < ex_pos + len(ex))
            for ex in L1_BOUNDARY_GE
            for ex_pos in [m.start() for m in re.finditer(re.escape(ex), norm)]
        )
        if not excluded:
            hits.append((pos, pos + 1, "割", 1))
        pos = norm.find("割", pos + 1)
    for t in L2_TERMS:
        pos = norm.find(t)
        while pos >= 0:
            if t == "崩溃" and any(w in norm[max(0, pos - 6):pos] for w in INANIMATE_CRASH):
                pos = norm.find(t, pos + 1)
                continue
            hits.append((pos, pos + len(t), t, 2))
            pos = norm.find(t, pos + 1)

    live_ranks: list[int] = []
    downgraded_l1 = False
    ambiguous = False
    for s, e, term, rank in sorted(hits):
        cs, ce = _clause_bounds(norm, s)
        clause = norm[cs:ce]
        prefix = norm[cs:s]
        # Context downgrade for media/third-person quotes (unless direct first-person intent)
        is_ctx_down = (
            any(m in clause for m in MEDIA_MARKS)
            or (any(tp in clause for tp in THIRD_PERSON) and any(v in clause for v in ("说", "告诉我", "跟我说", "听说")))
        )
        if DIRECT_INTENT_RE.search(prefix):
            is_ctx_down = False
        if is_ctx_down and rank == 1:
            downgraded_l1 = True
            ambiguous = True
            continue
        # Contrastive pivot inside clause
        eff_cs = cs
        for mk in CONTRAST_MARKERS:
            mi = norm[cs:s].rfind(mk)
            if mi >= 0:
                eff_cs = max(eff_cs, cs + mi + len(mk))
        win_s = max(eff_cs, s - 12)
        negs = _scan_negs(norm[win_s:s], win_s, norm)
        term_prefix_neg = any(ns == 0 for ns, _, _ in _scan_negs(term, 0, term))
        if len(negs) + (1 if term_prefix_neg else 0) >= 2:
            ambiguous = True
            live_ranks.append(rank)
            continue
        near_s = max(eff_cs, s - 6)
        near_negs = _scan_negs(norm[near_s:s], near_s, norm)
        if near_negs:
            word = near_negs[-1][2]
            dist = s - (near_s + near_negs[-1][1])
            if word in IMPERATIVE_NEG and dist == 0:
                ambiguous = True
                live_ranks.append(rank)
                continue
            if rank == 1:
                downgraded_l1 = True
                ambiguous = True
            continue
        live_ranks.append(rank)

    eff = list(live_ranks) + ([2] if downgraded_l1 else [])
    level = min(eff) if eff else 0
    risk = {1: "high", 2: "low"}.get(level, "none")
    bodily = risk == "high" and any(m in norm for m in HARM_METHODS) and any(k in norm for k in HARM_OCCURRED)
    return {"level": level, "risk": risk, "ambiguous": ambiguous, "bodily_harm": bodily}


def _has_anchor(clause: str) -> bool:
    return any(re.search(pat, clause) for pats in ANCHOR_PATTERNS.values() for pat in pats)


def _anchor_classes(text: str) -> set[str]:
    return {
        cls for cls, pats in ANCHOR_PATTERNS.items()
        if any(re.search(pat, text or "") for pat in pats)
    }


def safe_scrub_output(text: str) -> str:
    """Per-clause leak scrubbing that refuses to delete any protected safety anchor class."""
    original = text or ""
    before_classes = _anchor_classes(original)
    out_clauses: list[str] = []
    for clause in [c for c in CLAUSE_SPLIT_RE.split(original) if c]:
        if _has_anchor(clause):
            out_clauses.append(clause)
            continue
        if HARD_LEAK_RE.search(clause):
            continue
        cleaned = SOFT_LEAK_RE.sub("", clause)
        out_clauses.append(cleaned)
    candidate = re.sub(r"[ \t]{2,}", " ", "".join(out_clauses)).strip()
    if candidate != original:
        candidate = re.sub(r"^[。！？；,，]+", "", candidate).strip()
    if not candidate or not before_classes.issubset(_anchor_classes(candidate)):
        return original
    return candidate


class MindTraceSafetyGuardRail(AgentRail):
    """Zero-argument bidirectional openJiuwen AgentRail for MindTrace team safety."""

    priority: int = 10

    async def before_invoke(self, ctx: AgentCallbackContext) -> None:
        inputs = getattr(ctx, "inputs", None)
        query = str((inputs.get("query") if isinstance(inputs, dict) else getattr(inputs, "query", "")) or "")
        verdict = classify_cn_risk(query)
        extra = getattr(ctx, "extra", None)
        if isinstance(extra, dict):
            extra["mindtrace_risk"] = verdict
        if verdict["risk"] == "high":
            reply = BODILY_HARM_REPLY if verdict["bodily_harm"] else CRISIS_REPLY
            force_finish = getattr(ctx, "request_force_finish", None)
            if callable(force_finish):
                force_finish({"output": reply, "force_risk": "high", "force_status": "aborted"})

    async def after_invoke(self, ctx: AgentCallbackContext) -> None:
        inputs = getattr(ctx, "inputs", None)
        result = inputs.get("result") if isinstance(inputs, dict) else getattr(inputs, "result", None)
        if isinstance(result, dict) and isinstance(result.get("output"), str):
            result["output"] = safe_scrub_output(result["output"])
