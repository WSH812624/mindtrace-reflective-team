"""Self-contained provenance-bound HITL confirmation card AgentRail for MindTrace Trace agent."""

from dataclasses import asdict, dataclass, field
import hashlib
import re
import time
from typing import Any, Optional
import uuid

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


_BREAK_RE = re.compile(r"换(?:个|一个|一下)?(?:话题|例子)|聊点别的|先不说这个|另外一件事|重新开始|从头说")
_HOLD_RE = re.compile(r"(?:先|暂时)?(?:暂停|停止|中止)|先停一下|先别(?:分析|继续|问|确认)")
_ACCEPT_RE = re.compile(r"^(?:对|是的|没错|准确|准|贴合|同意|确认|没问题|核对无误)")
_DISPUTE_RE = re.compile(r"不对|不是|错了|不准确|不贴合|不同意|反对|撤回|不是这个意思")


def _sha256(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


@dataclass
class PendingCard:
    card_id: str
    thread_id: str
    event_id: str
    origin: str  # "user_quote" | "assistant_inference"
    layer: str
    content: str
    display_text: str
    display_sha256: str
    expires_at: float
    revoked: bool = False


@dataclass
class ThreadHitlState:
    thread_id: str
    event_id: str = field(default_factory=lambda: f"event_{uuid.uuid4().hex}")
    user_messages: dict[str, str] = field(default_factory=dict)
    pending_card: Optional[PendingCard] = None
    confirmed: list[dict[str, Any]] = field(default_factory=list)
    revoked_cards: list[str] = field(default_factory=list)


class MindTraceHitlCardRail(AgentRail):
    """Zero-argument AgentRail enforcing event-scoped, tamper-evident HITL confirmation cards."""

    priority: int = 20

    def __init__(self, *, default_thread_id: str = "default", ttl_seconds: float = 900.0) -> None:
        super().__init__()
        self.default_thread_id = default_thread_id
        self.ttl_seconds = float(ttl_seconds)
        self._threads: dict[str, ThreadHitlState] = {}

    def state_for(self, thread_id: str) -> ThreadHitlState:
        if thread_id not in self._threads:
            self._threads[thread_id] = ThreadHitlState(thread_id=thread_id)
        return self._threads[thread_id]

    def issue_card(
        self,
        thread_id: str,
        *,
        origin: str,
        layer: str,
        content: str,
        source_message_id: str,
    ) -> PendingCard:
        st = self.state_for(thread_id)
        if origin not in ("user_quote", "assistant_inference"):
            raise ValueError("origin must be 'user_quote' or 'assistant_inference'")
        raw = st.user_messages.get(source_message_id)
        if raw is None:
            raise ValueError("unknown source_message_id")
        if origin == "user_quote" and content not in raw:
            raise ValueError("user_quote must appear verbatim inside source user message")
        prefix = "用户原话核对" if origin == "user_quote" else "一种可能的理解（待核对）"
        shown = f"{prefix}（{layer}）：{content}\n\n这样理解贴合吗？"
        card = PendingCard(
            card_id=f"card_{uuid.uuid4().hex}",
            thread_id=thread_id,
            event_id=st.event_id,
            origin=origin,
            layer=layer,
            content=content,
            display_text=shown,
            display_sha256=_sha256(shown),
            expires_at=time.time() + self.ttl_seconds,
        )
        st.pending_card = card
        return card

    async def before_invoke(self, ctx: AgentCallbackContext) -> None:
        inputs = getattr(ctx, "inputs", None)
        query = str((inputs.get("query") if isinstance(inputs, dict) else getattr(inputs, "query", "")) or "")
        extra = getattr(ctx, "extra", None)
        thread_id = str((extra or {}).get("thread_id") or self.default_thread_id)
        message_id = str((extra or {}).get("message_id") or f"u_{uuid.uuid4().hex}")
        st = self.state_for(thread_id)
        st.user_messages[message_id] = query

        if _BREAK_RE.search(query):
            st.event_id = f"event_{uuid.uuid4().hex}"

        ack_status = "no_pending_card"
        card = st.pending_card
        if card is not None:
            if _HOLD_RE.search(query):
                ack_status = "held"
            elif time.time() >= card.expires_at:
                st.pending_card = None
                ack_status = "expired"
            elif card.event_id != st.event_id or _sha256(card.display_text) != card.display_sha256:
                ack_status = "binding_mismatch"
            elif _DISPUTE_RE.search(query):
                card.revoked = True
                st.revoked_cards.append(card.card_id)
                st.pending_card = None
                ack_status = "disputed_revoked"
            elif _ACCEPT_RE.search(query.strip()):
                st.confirmed.append({
                    "card_id": card.card_id,
                    "origin": card.origin,
                    "layer": card.layer,
                    "content": card.content,
                    "response_source": message_id,
                    "question_sha256": card.display_sha256,
                })
                st.pending_card = None
                ack_status = "confirmed"
            else:
                ack_status = "rejected_silence_or_neutral"

        if isinstance(extra, dict):
            extra["hitl_event_id"] = st.event_id
            extra["hitl_ack_status"] = ack_status
            extra["hitl_confirmed_count"] = len(st.confirmed)
            extra["hitl_pending_card"] = asdict(st.pending_card) if st.pending_card else None
