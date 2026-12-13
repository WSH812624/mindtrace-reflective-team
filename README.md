# MindTrace 六层认知溯源专家团 (`mindtrace-reflective-team` v1.0.2)

面向 **openJiuwen Agentic Hub (`package_type: "agent_group"`)** 的中英双语公开契约版多专家协同团队（**自然六层架构**）：由 **1 名总调度（Leader）+ 5 名专业角色（镜像师 / 愈疗师 / 溯源师 / 叙事师 / 规划师）** 组成，完整对齐最新“自然对话与正式确认解耦 + 跨层原话流 + 浅层预览卡 + 深层 L5/L6 独立推断通道 + `paused`/`aborted` 严格分流”设计，并原生挂载**零外部依赖的可执行 Python `AgentRail` 安全护栏**（中英双语零告警通过官方加载器）。

## 专家团成员与权限收窄边界

| 成员 ID | 角色名称 | 核心定位 | 挂载 Python Rails | 不可越权边界 |
|---|---|---|---|---|
| `leader` | 总调度（Leader） | 纯分流路由，零专业判断 | `MindTraceSafetyGuardRail` | 不分析、不泄内部层号/枚举；`aborted` 态绝对优先交 `heal` |
| `mirror` | 镜像师（Mirror） | `L0` 温润入口与原话供料 | `MindTraceSafetyGuardRail` | 不下认知结论、不开启或解除会话中止、不把对话当表单 |
| `heal` | 愈疗师（Heal） | 横切情绪缓冲与高危护航 | `MindTraceSafetyGuardRail` | 不深挖原因；高危态零重试立刻给求助渠道（已伤先 120 后 12356） |
| `trace` | 溯源师（Trace） | `L1→L6` 证据优先渐进澄清 | `MindTraceSafetyGuardRail` + `MindTraceHitlCardRail` | 不跳层、不无凭据确认、不替用户命名 `L6` 核心自我判断、严隔原话与推断 |
| `narrate` | 叙事师（Narrate） | 已确认证据保真重述 | `MindTraceSafetyGuardRail` | 只重排已确认且未撤回证据，保留反例，不编造新事实 |
| `plan` | 规划师（Plan） | 单个可证伪小实验闭环 | `MindTraceSafetyGuardRail` | 每次仅设计 1 个小实验；结果严格取用户实测原话，证伪即退回 `trace` |

## 共享技能与硬代码护栏

- **共享技能（`skills/`）**：
  - `six-layer-contract/SKILL.md`：跨角色共同契约、六层定义与证据隔离铁律
  - `cn-risk-and-fallback-protocol/SKILL.md`：中文风险三档分流、否定/引用消歧与四象限兜底协议
- **可执行 Python Rails（`agents/*/rails/`）**：
  - `MindTraceSafetyGuardRail`：零 LLM 延迟确定性中文风控分类（含分句否定、单字/正反问防误判、复合词白名单、转述/引用降级澄清）+ 出站分句级安全锚点保护改写（绝不误删 `12356`/`120`/停止声明）
  - `MindTraceHitlCardRail`：挂载于 `trace`，实现服务端事件作用域、原话与助手推断隔离、SHA-256 防篡改人机确认卡与争议自动撤销

## 本地验证

```bash
pytest -v
```

## License
Apache-2.0
