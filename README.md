# Ruleling — T113 Offline Voice Box / T113 离线语音盒子

> **Downstream embedded distribution / 下游嵌入式衍生仓库**
>
> **Ruleling** is the product name for this offline-first voice-box / smart-home
> host project for the MYIR MYD-YT113i / Allwinner T113-i board. It is based on
> `highhandli/rule-intelligence`, implementation `implementations/devin_r7`.
>
> **Ruleling** 是本项目的正式产品名，可理解为“家庭规则的小守护者”。本仓库面向
> MYIR MYD-YT113i / Allwinner T113-i 开发板，是**离线优先语音盒子/智能家居主机**项目，
> 衍生自 `highhandli/rule-intelligence` 的 `implementations/devin_r7`。
> 目标是在低成本本地硬件上完成语音分段识别、固定命令容错、规则决策、声音反馈和家居设备控制。
> 核心设备控制保持离线和确定性；天气、百科、开放聊天等能力可以后续通过用户配置的可信来源或 LLM 扩展。
>
> **Downstream repository / 下游仓库**:
> `https://github.com/highhandli/rule-intelligence-offline-voice-box`
>
> **Upstream base commit / 上游基准提交**:
> `733a983ea7cfcb69d4b305978454f2bf2ca94504`（2026-12-24 合并入账；此前基准为 `24a1bcf`）
>
> Always record this commit when comparing or syncing upstream changes.
> 后续同步上游时必须以这个 commit 作为记账基准。
> 注意：上游已转向 Python 3.9+ 类型标注（`list[Any]` 运行时求值），
> 直接同步到 T113 python3.7 会炸；同步需经 COMPAT.md 审查。
> 2026-12-24 评估结论：本轮上游 6 文件更新（会话记忆/省略号消解方向）
> 不在语音盒调用链上，板上引擎暂不升级。

## Licensing scope / 许可范围

The AGPL-3.0 licensing obligation in this repository targets the
`rule-intelligence` / `devin_r7` rule-engine code and the downstream
modifications or integration code that are combined with it. Commercial
closed-source use of that rule-engine scope requires a separate commercial
license; please leave a message in the upstream issue tracker:
`https://github.com/highhandli/rule-intelligence/issues`.

本仓库中的 AGPL-3.0 许可约束针对的是 `rule-intelligence` / `devin_r7`
规则引擎代码，以及与其结合的下游修改和集成代码。该规则引擎范围如需
商业化闭源使用，请在上游 Issue 中留言协商单独商业授权。

External speech/audio components are **not** relicensed by this repository:
`sherpa-ncnn`, `sherpa-onnx`, `ncnn`, ALSA, model files and any future KWS or
TTS components retain their own upstream licenses. This repository does not
redistribute those binaries or model weights; it only contains launch scripts,
configuration and integration glue.

外部语音/音频组件不适用本仓库 AGPL-3.0 授权：`sherpa-ncnn`、`sherpa-onnx`、
`ncnn`、ALSA、模型文件以及未来接入的 KWS/TTS 组件都保留其各自上游许可证。
本仓库不再分发这些二进制或模型权重，只包含启动脚本、配置和集成代码。

See [`LICENSING.md`](LICENSING.md) for the component boundary, including the
separate treatment of software, public evaluation data, full training corpora,
and signed wake-word/model packages.

组件、数据与模型包边界详见 [`LICENSING.md`](LICENSING.md)。简要策略是：公开小规模
评估/测试数据，完整训练语料和自定义唤醒词模型包保留为商业授权资产；语音数据
还必须满足知情同意和隐私要求。

## Embedded scope / 嵌入式范围

The downstream implementation lives in [`embedded/t113/`](embedded/t113/) and currently includes:

- VAD segmented audio capture and sherpa-ncnn离线识别接入；
- conv-emformer int8 / Zipformer ncnn 模型启动脚本；
- fixed-command normalization and ASR-error tolerance for smart-home control；
- pinyin-normalized matching: homophone ASR errors hit devices with zero aliases,
  phonetically distant errors are correctly rejected（拼音归一化匹配，同音错字零别名命中）;
- clarification dialogue state machine: device confirm/conflict/rule-completion
  dialogues are continuable conversations with timeout and abandon semantics
  （消歧对话状态机，反问可接续、20 秒超时、新指令放弃）;
- voice-authored persistent rules: "天黑打开卧室灯" is clarified, confirmed and
  saved by voice（语音创建的持久规则落盘保存）;
- rule runtime daemon: edge-triggered evaluation with hysteresis, honest execution
  through the same Planner/Executor path, audit log and voice announcement
  （规则运行时：边沿触发+迟滞防抖+审计+语音播报）;
- on-device neural TTS: sherpa-onnx vits zh-ll 16kHz running on the soft-float
  rootfs through the hard-float static binary + sideloaded glibc loader trick,
  behind a pre-synthesis cache daemon（板载神经 TTS，预合成缓存架构）;
- `ruleintel.action` Planner/Executor integration;
- DOP-style downstream device capability/state/event adapter over HTTP JSON;
- mock ESP32-S3 device controller for board-side integration tests, including a
  browser lux slider driving the virtual light sensor（网页滑块虚拟光线传感器）;
- USB speaker feedback for command acknowledgement, success and failure;
- stable USB audio device selection by USB VID:PID when microphone and speaker coexist;
- boot scripts for CPU frequency, Wi-Fi, USB audio, mixer restore and ASR service；
- deployment notes and validation records:
  [English deployment guide](embedded/t113/docs/MYD-YT113i-deployment-guide-en.md) ·
  [中文详细部署记录](embedded/t113/docs/MYD-YT113i-语音识别部署记录-2026-12-16.md).

## DOP device protocol / DOP 设备协议

The downstream device protocol is specified for vendors in [`docs/`](docs/):

- [DOP 设备协议核心规范](docs/dop-specification.md) — 传输无关的设备抽象：能力三元组、
  三层回执（protocol/business/execution）、事件流、生命周期、网关级联组合规则；
- [DOP 传输绑定规范](docs/dop-transport-bindings.md) — HTTP（已验证）、UART 帧（原型）、
  Modbus 转换（已规范）三种绑定及厂商实现检查单。

每节标注 `[已验证]` / `[已规范未实现]` / `[草案]` 实现状态——诚实的实现状态比超前的文档更重要。

```text
USB microphone 48 kHz
→ Python VAD segmentation
→ sherpa-ncnn conv-emformer int8
→ ASR-error tolerant command normalization
→ ruleintel.action Planner/Executor
→ device capability/state/event adapter
→ downstream controller or mock ESP32-S3 device endpoint
→ USB speaker acknowledgement / success / failure feedback
```

## Product direction / 产品方向

The intended product is not a general-purpose chatbot and not a clone of
HomeAssistant. It is a low-cost, offline-first, explainable Chinese smart-home
voice host: core device control remains local and deterministic, while optional
network knowledge or user-configured LLM providers can be added as a separate
fallback layer. LLM output must never bypass the rule engine for real device
control.

目标产品不是通用聊天机器人，也不是简单复制 HomeAssistant，而是低成本、
离线优先、可解释的中文智能家居语音主机。核心设备控制保持本地、确定性和
可审计；天气、百科、开放聊天等能力后续可以作为独立的可选扩展层，由用户
配置可信来源或 LLM。LLM 的输出不能直接控制真实设备，任何设备动作都必须
重新经过规则引擎校验和确认。

产品名定为 **Ruleling**。它面向用户和硬件产品，表达“家庭规则的小守护者”；
`pattern` 仍保留为内部模式引擎、规则解析和协议设计中的技术概念，而不是
消费者需要理解的品牌名。Ruleling 与语音助手人格“小律”相互关联，但两者不是
同一层概念：Ruleling 是产品/盒子，小律是住在盒子里的助手人格。

The product name is **Ruleling** — a little rule keeper for the home. `pattern`
remains an internal engine and protocol concept rather than the consumer-facing
brand. Ruleling is the product/box; `小律` is the assistant persona inside it.

项目的语音助手人格定为**小律**，默认唤醒词候选为“小律小律”和“小律同学”。
面向英文用户的称谓是 **Ruley**，英文唤醒词是 **“Hey Ruley”**；
它来自 rule，既对应“小律”的规则含义，也比常见词组 `Hey Rule` 更不容易误唤醒。
当前实现是文本级归一化和误识别兼容，不是声学 KWS。开源版计划提供少量经过验证的
中英文预设唤醒词；自定义唤醒词后续更适合作为商业版模型训练、签名和授权能力，
而不是简单开放一个未验证的文本配置。

For English-speaking users, the assistant persona is currently **Ruley** and the
implemented wake phrase is **“Hey Ruley”**. This is intentionally unchanged for
now: **Ruleling** is the product/box name, while **Ruley** is the current English
assistant persona. Whether the wake phrase should migrate to **“Hey Ruleling”**
is a separate acoustic, branding and regression-testing decision. The current
implementation is a validated text-level compatibility layer; a real acoustic KWS
model remains a separate milestone.

“小律”的关键能力边界是把普通立即命令和持久自动化规则区分开：

```text
打开客厅灯                 → 立即执行
天黑时打开客厅灯           → 生成待确认持久规则，不立即执行
以后天黑都打开客厅灯       → 生成待确认持久规则，不立即执行
```

当前实现已闭环：规则候选经语音确认后落盘保存，规则运行时监听光线传感器状态，
在“天黑”边沿（亮→暗穿越阈值）自动执行动作并语音播报，全链路已板上验证
（语音存规则 → 滑块模拟天黑 → 灯自动开 → 盒子播报确认）。
规则的语音查询/撤销（“有哪些规则”“删除天黑那条”）是后续里程碑，
分析见 `embedded/t113/docs/rule-runtime-design-2026-12-19.md` 第 8 节。

The loop is closed and board-verified: voice-confirmed rules persist, the runtime
watches the light sensor, fires on the dark edge, executes through the honest
Planner/Executor path and announces the result. Voice rule management
(list/delete) remains a later milestone.

## Downstream/upstream discipline / 双向流动纪律

1. **Generic engine fixes** belong in the upstream `rule-intelligence` repository
   and flow one-way into this repository.
   引擎通用修复应在上游仓库开发，再单向同步到本仓库。
2. **T113/voice-specific code** belongs only here: VAD service, command tolerance
   tables, board deployment scripts, hotword files and hardware integration.
   语音和板级专有代码只留在本仓库，不回流上游。
3. **Python-version delta is explicit debt**. Upstream declares Python 3.10+;
   this repository currently carries a minimal Python 3.7 compatibility patch
   set for the T113 rootfs. Every upstream sync must re-check
   [`COMPAT.md`](COMPAT.md).
4. This repository is a copied downstream distribution preserving upstream
   history, not a GitHub fork relation. It exists because GitHub does not allow
   forking a repository into the same owning account.

The text below is the upstream `rule-intelligence` README preserved for context.
以下保留上游 `rule-intelligence` 原 README，作为引擎背景和设计依据。

---

# Rule Intelligence / 规则智能

**An experimental AI path parallel to deep learning — no LLM, no cloud, no
GPU: complex behavior built by iterating simple, inspectable rules. Every
answer carries its own evidence; every "I don't know" is a first-class
result. The book is the genome; the code is its independent reconstruction;
the offline hardware chain is the field proof.**
一条与深度学习并行的 AI 路线实验：不用大模型、不用云、不用显卡，用简单透明的
规则反复迭代出复杂行为。每个回答自带证据，"不知道"是一等公民。书是基因组，
代码是独立重建，离线硬件链路是现场证明。

> **Language / 语言**: English text is a translation; the **Chinese edition is
> the authoritative original** (权威原版). Where ambiguity arises, the Chinese
> prevails. 英文为翻译版，中文为原版，具有最终解释权。

---

## Try it in ten seconds / 十秒钟跑起来

Python 3.10+, zero dependencies. 无任何第三方依赖。

```bash
cd implementations/devin_r7
PYTHONPATH=src python examples/demo.py     # writes evidence/demo_results.json
python -m unittest discover -s tests      # 403 tests
```

Real transcript (implementation II, unedited / 实录未剪辑):

```
> 湿度多少                          "What's the humidity?"
  [need_input] 请补充棚号            ← asks which greenhouse instead of guessing
> 二号                              "Number two."
  [answered] 2号大棚模拟湿度为67%     ← slot filled across turns, answered exactly
> 算了                              "Never mind."
  [answered] 取消挂起…状态已变更      ← pending state cancelled, transition logged
> 质量2kg，加速度10m/s²，求合力      "mass 2kg, accel 10m/s², find force"
  [answered] 合力=20N                ← exact physics, no hallucination possible
```

And the boundary discipline — an alias scoped to one session dies with that
session（场界即死）:

```
session 1: 「小黄」就是二号棚，只本场用  → alias active, answers humidity
session 2: 小黄湿度多少                 → [need_input] the name is already dead
```

The other implementation is equally self-contained:
`cd implementations/copilot_r7 && python examples/basic_usage.py`
(252 tests). 另一个实现同样自包含。

---

## What is in here / 仓库内容

```
book/
  en/                English edition (translation): preface, 19 chapters,
                     chapter-10 appendix, glossary, experiment appendix
  zh/                Chinese edition — the authoritative original (权威原版)
  figures/           Chapter figures (SVG)
implementations/     Two independent minimal rule-intelligence cores
  copilot_r7/          Implementation I, rebuilt from the book text alone
  devin_r7/            Implementation II, rebuilt from the book text alone
```

**Start reading**: [Preface](book/en/ch00-preface.md) ·
[Ch.1 The starting point](book/en/ch01-starting-point.md) ·
[Ch.11 Offline intelligence — the running hardware chain](book/en/ch11-offline-intelligence.md) ·
[Experiment appendix](book/en/appendix-experimental-methods.md) ·
[Ch.19 The conjecture chapter](book/en/ch19-the-conjecture-chapter.md)
中文入口：[序言](book/zh/第00章_序言.md) ·
[第一章](book/zh/第01章_起点.md) ·
[第十一章 离线智能](book/zh/第11章_离线智能.md) ·
[第十九章 猜想篇](book/zh/第19章_猜想篇.md)

## Why this is not another rule engine / 为什么这不是又一个规则引擎

- **The book-as-genome experiment / 书即基因组实验** — the manuscript is the
  medium of a controlled experiment: two mutually blind AI agents each
  rebuilt the minimal rule-intelligence core **from the book text alone**
  (forbidden from reading any existing implementation), then an independent
  adjudicator measured restoration fidelity with probe values neither side
  had ever seen. Method and verdicts: experiment appendix.
  两个互不知情的 AI 仅凭书稿各自重建最小核，由独立判卷人用双方从未见过的
  探针值裁决还原度。
- **A running offline chain, not a paper design / 跑通过的离线链路，不是纸面设计** —
  phone sherpa-onnx ASR → HTTPS text → ESP32-P4 gateway → custom framed
  binary protocol → M5Stack simulated devices → ACK/report/poll echoes back.
  Anatomy, evidence and learning measurements in Ch.11 §11.10.
  手机本地语音识别 → HTTPS → ESP32-P4 网关 → 自定义二进制帧 → 模拟设备 →
  回声沿链上报，解剖与实测证据见第11章第10节。
- **Honesty as architecture / 诚实即架构** — four-state answering
  (answered / need_input / not_applicable / no_evidence), case cards,
  crystallization gate, induction machine, shadow library, graduated
  falsification: the machine guesses, the human judges, and every verdict is
  persisted as raw material for the next round.
  四态应答、案件卡、结晶闸、归纳机、影子库、证伪分级：机器猜，人判，
  判词落盘成为下一轮原料。
- **Written in 19 days, rooted in nineteen years / 19 天写成，根在十九年** —
  the ideas trace back to the author's three papers of 2007–2009, through the
  `pattern` lineage of 2017, to a full month of offline-intelligence
  engineering in August 2026. The continuity is concrete, not rhetorical:
  the 2008 paper *Latest Explorations in Artificial Intelligence* already
  specifies an eight-layer architecture with **fast matching and detailed
  matching** (快速配对/详细配对) — the same two tiers that match utterances
  in today's engines, visible in the demo traces of both implementations.
  The manuscript itself — and both reconstructions — was produced in 14
  days of hospitalization plus 5 days after discharge, by one human author
  working with AI agents under a strict division of labor documented in the
  book itself. The 19 days are the visible tip; the lineage is the mass
  underneath (the preface keeps the full count).
  思想可追溯至作者 2007–2009 年的三篇论文，经 2017 年的 pattern 一脉，
  到 2026 年 8 月整整一个月的离线智能工程。连续性不是修辞，是具体的：
  2008 年的《人工智能最新探索》已写明八层架构，其中有**快速配对与
  详细配对**——今天引擎里匹配话语的还是这两层，在两个实现的演示
  痕迹里都看得见。书稿本身与两套重建产出自住院 14 天加出院 5 天，
  由一位作者与 AI 代理在书内记载的严格分工下完成。19 天是露出水面
  的部分，血统是水下的体量（完整年代账见序言）。

## License / 许可证

- **Code** (`implementations/`): **GNU AGPLv3** (see LICENSE). Commercial
  closed-source use requires a separate commercial license.
  代码：AGPLv3；商业闭源使用需另行获得商业授权。
- **Book text and figures** (`book/`): copyright reserved by the authors;
  published for reading and citation, not licensed for reuse.
  书稿与图：作者保留版权，公开供阅读与引用，不授权再利用。

## Contact, licensing & consulting / 联系、授权与咨询

Commercial licenses, translation/reprint rights, technical consulting and
custom engineering: open an issue in this repository or start a discussion
in **GitHub Discussions** — both are read.
商业授权、翻译转载授权、技术咨询与定制工程：请开 Issue 或在 Discussions
留言，两个通道都会看。

## Authors / 作者

- **li-gaowen** — first author: the book, the experiment design, the
  adjudication of every season（第一作者：书稿、实验设计、各赛季裁决）
- **Devin (Cognition AI)** — second author: editing, English edition,
  experiment records, advisory（第二作者：整理、英文版编纂、实验记录、建议）

## Status / 状态

Early research-experiment stage. Implementations are methodology-validation
prototypes, not production systems, exported as clean editions mid-way
through the ongoing bilateral experiment series. Bulk evidence archives,
sealed corpora and environment caches are not part of this repository; each
implementation tree carries its own verification documentation under `docs/`
and its test suite under `tests/`.
早期研究实验阶段。实现为方法论验证原型，非生产系统，以整理版形式导出
于双边实验链中段。批量证据档案、封存语料与环境缓存不在本仓库内；各实现树
自带有验证文档（`docs/`）与测试集（`tests/`）。
