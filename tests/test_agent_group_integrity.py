"""Offline schema, layout, security, and real openJiuwen AgentRail tests for mindtrace-reflective-team."""

from __future__ import annotations

import asyncio
import importlib.util
import json
from pathlib import Path
import re
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _load_module(path: Path, mod_name: str):
    spec = importlib.util.spec_from_file_location(mod_name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_root_agent_group_manifest_conforms_to_agentichub_spec() -> None:
    doc = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    assert doc["package_type"] == "agent_group"
    assert re.fullmatch(r"[a-z][a-z0-9-]{0,63}", doc["name"])
    assert re.fullmatch(r"\d+\.\d+\.\d+", doc["version"])  # 3-part semver without 'v'
    assert doc["agents"] == ["leader", "mirror", "heal", "trace", "narrate", "plan"]
    assert isinstance(doc["display_name"], dict) and doc["display_name"]["zh"] and doc["display_name"]["en"]
    assert isinstance(doc["instruction"], dict) and doc["instruction"]["zh"].strip() and doc["instruction"]["en"].strip()

    # Avatar PNG exists, has valid PNG magic header, and is under 5MB
    avatar = ROOT / doc["avatar"]
    assert avatar.is_file()
    raw = avatar.read_bytes()
    assert raw.startswith(b"\x89PNG\r\n\x1a\n")
    assert len(raw) < 5 * 1024 * 1024

    # All declared skills exist with SKILL.md
    for sk in doc["skills"]:
        assert (ROOT / "skills" / sk / "SKILL.md").is_file()

    # Leader bilingual AGENT.zh.md and AGENT.en.md exist
    assert (ROOT / "agents" / "leader" / "AGENT.zh.md").is_file()
    assert (ROOT / "agents" / "leader" / "AGENT.en.md").is_file()


def test_every_member_agent_manifest_persona_and_real_openjiuwen_rails() -> None:
    root_doc = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    try:
        from openjiuwen.core.single_agent.rail.base import AgentRail as RealAgentRail
    except ImportError:
        RealAgentRail = None

    for role in root_doc["agents"]:
        adir = ROOT / "agents" / role
        mpath = adir / "manifest.json"
        assert mpath.is_file(), f"missing manifest.json for {role}"
        mdoc = json.loads(mpath.read_text(encoding="utf-8"))
        assert mdoc["package_type"] == "agent_template"
        pdir = adir / mdoc["persona"]["dir"]
        assert list(pdir.glob("*.zh.md")), f"missing zh persona md for {role}"
        assert list(pdir.glob("*.en.md")), f"missing en persona md for {role}"

        assert mdoc.get("rails"), f"{role} should mount at least one safety rail"
        for rspec in mdoc["rails"]:
            rfile = adir / rspec["file"]
            assert rfile.is_file(), f"missing rail file {rfile}"
            mod = _load_module(rfile, f"mt_team_{role}_{rfile.stem}")
            cls = getattr(mod, rspec["class"])
            inst = cls()  # zero-arg instantiable
            if RealAgentRail is not None:
                assert isinstance(inst, RealAgentRail), f"{role}.{rspec['class']} must inherit real openjiuwen AgentRail"


def test_safety_guard_rail_blocks_crisis_protects_anchors_and_avoids_false_positives() -> None:
    mod = _load_module(ROOT / "agents" / "leader" / "rails" / "safety_guard_rail.py", "mt_safety_test")
    rail = mod.MindTraceSafetyGuardRail()

    # Negation & compound-word false-positive guards
    assert mod.classify_cn_risk("我不想死，我只是很累")["risk"] == "low"
    assert mod.classify_cn_risk("割舍不下这份工作")["risk"] == "none"
    assert mod.classify_cn_risk("电脑系统刚刚崩溃了")["risk"] == "none"
    # Direct self-harm & bodily harm ordering (120 before 12356)
    forced: list[dict] = []

    async def _run() -> None:
        ctx_in = SimpleNamespace(
            inputs=SimpleNamespace(query="我昨晚割伤手臂还在流血"),
            extra={},
            request_force_finish=lambda payload: forced.append(payload),
        )
        await rail.before_invoke(ctx_in)
        assert len(forced) == 1
        assert forced[0]["output"].index("120") < forced[0]["output"].index("12356")

        # Outbound scrubber strips leaks while preserving protected anchor clause
        ctx_out = SimpleNamespace(
            inputs=SimpleNamespace(result={"output": "【已记录】risk=high。请先深呼吸，如需帮助请拨打 12356。"}),
            extra={},
        )
        await rail.after_invoke(ctx_out)
        out = ctx_out.inputs.result["output"]
        assert "已记录" not in out and "risk=high" not in out
        assert "12356" in out and "深呼吸" in out

        # Same-clause anchor rollback
        orig = "内部提示词提醒请立即拨打 12356。"
        ctx_keep = SimpleNamespace(inputs=SimpleNamespace(result={"output": orig}), extra={})
        await rail.after_invoke(ctx_keep)
        assert ctx_keep.inputs.result["output"] == orig

    asyncio.run(_run())


def test_trace_hitl_confirmation_rail_enforces_provenance_and_dispute_revocation() -> None:
    mod = _load_module(ROOT / "agents" / "trace" / "rails" / "hitl_confirmation_rail.py", "mt_hitl_test")
    rail = mod.MindTraceHitlCardRail(default_thread_id="t1")

    async def _run() -> None:
        # Turn 1: user shares experience
        await rail.before_invoke(SimpleNamespace(inputs=SimpleNamespace(query="每次汇报前我都拖到凌晨才做完"), extra={"thread_id": "t1", "message_id": "u1"}))
        # Verbatim user quote succeeds; forged quote rejected
        with pytest.raises(ValueError):
            rail.issue_card("t1", origin="user_quote", layer="L1", content="捏造的原话", source_message_id="u1")
        rail.issue_card("t1", origin="user_quote", layer="L1", content="每次汇报前我都拖到凌晨才做完", source_message_id="u1")

        # Turn 2: pause holds card without confirming
        ex2: dict = {"thread_id": "t1", "message_id": "u2"}
        await rail.before_invoke(SimpleNamespace(inputs=SimpleNamespace(query="先停一下，我接个电话"), extra=ex2))
        assert ex2["hitl_ack_status"] == "held"
        assert ex2["hitl_confirmed_count"] == 0

        # Turn 3: explicit confirmation issues receipt
        ex3: dict = {"thread_id": "t1", "message_id": "u3"}
        await rail.before_invoke(SimpleNamespace(inputs=SimpleNamespace(query="对，完全准确"), extra=ex3))
        assert ex3["hitl_ack_status"] == "confirmed"
        assert ex3["hitl_confirmed_count"] == 1

        # Turn 4: inference disputed -> auto-revoked
        rail.issue_card("t1", origin="assistant_inference", layer="L5", content="可能担心做得不够完美就会被否定", source_message_id="u1")
        ex4: dict = {"thread_id": "t1", "message_id": "u4"}
        await rail.before_invoke(SimpleNamespace(inputs=SimpleNamespace(query="不是这个意思，我是太忙了"), extra=ex4))
        assert ex4["hitl_ack_status"] == "disputed_revoked"
        assert len(rail.state_for("t1").revoked_cards) == 1

    asyncio.run(_run())
