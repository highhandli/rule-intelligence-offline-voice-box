# 规则运行时设计（Rule Runtime Design）
2026-12-19

> 状态：设计稿，未实施。触发于"天黑关灯"链路的最后一公里讨论。
> Status: design draft, not yet implemented.

## 1. 问题定义

语音链路已经能把"天黑关灯"存成规则 JSON（`/opt/home-rules-saved.json`），但**没有任何东西会让它在天黑时执行**。规则运行时就是这段缺失：

```text
传感器/设备状态变化 → 触发条件评估 → 边沿检测 → 动作执行 → 语音反馈 + 审计
```

## 2. ruleintel 现有资产盘点（调查结论）

已核实板端 `/opt/ruleintel/` 的实际模块，**能复用的**：

| 模块 | 能力 | 运行时中的角色 |
|---|---|---|
| `action.py` | `Condition.check(state)`、`StepRule`(前置/效果/验证)、`Planner`、`Executor`（前置失败/禁忌诚实拒绝） | **核心复用**——触发条件就是 Condition，执行走 Executor，与语音命令同一条诚实执行路径 |
| `scheduler.py` | 协作式吞吐调度：准入/ defer/拒绝全入账，过载不静默丢失 | 执行纪律层——防止多规则同时触发时的隐式丢失 |
| `rule_lifecycle.py` | 规则的信念修正生命周期（candidate→approved→review），孤立噪声不能撤销规则 | 规则版本/失效管理（后期） |
| `evidence_stream.py` | JSONL 分片 + 检查点 + 哈希链 | 触发事件审计日志 |

**明确不存在的**（需要自己写，但都小）：

1. 时间/事件源——没有 cron、没有定时器、没有 sensor 接入
2. 边沿检测——没有"条件从假变真"的穿越检测
3. 触发器类型系统——config 里 `trigger_type: event` 只是声明，没有求值器

结论：**约 60% 可复用**，运行时是"编排层"而非"重写层"。

## 3. 触发器语义设计

### 3.1 「天黑」的真相：光线 vs 时钟（2026-12-19 讨论结论）

天黑的语义本质是**环境光照低于阈值**，不是时钟时刻：

- 季节：夏 19:30 / 冬 17:30 日落，固定时刻系统性错误
- 天气：暴雨午后比晴天傍晚更暗——用户意图是"暗了"
- 中国单一时区：西部北京时间日落误差可达 2 小时

**架构决策**：触发器 `dark` 是抽象概念，绑定到证据源是 commissioning 细节：

```text
优先：光线传感器（ESP32S3 面板加 BH1750/光敏电阻，复用状态回报通道，
     传感器就是设备模型里的新设备类型，lux 是它的状态）
兜底：天文时钟（经纬度+日期算日落，astral 类算法可纯 python 实现，
     无传感器时的近似——承认它是代理变量）
```

**虚拟传感器先行（2026-12-19 用户决策）**：不等硬件接线。在
`mock_esp32_device_server`（ESP32S3 面板模拟器）中新增
`device_type: sensor` 的虚拟光线传感器设备，加一个**滑块**作为人类输入
界面——拖动滑块即改变 lux 状态、经 events 通道上报。整条链路
（滑块→lux状态→规则触发→设备动作→语音播报）在纯软件环境闭环验证。
将来真面板接 BH1750 后 T113 端零改动——它面对的始终是同一个
dop_http_json 接口里的 lux 状态。这不是权宜之计，而是设备模型架构的
本意：传感器是否物理存在，对规则引擎透明。

**设备端交由厂商实施（2026-12-19 项目结构事实）**：真实面板固件/硬件
后续交给厂商做。这使 mock server 的地位从"测试工具"升格为
**厂商接口契约**——厂商实现的就是 mock 当前暴露的 `dop_http_json_v1`
中性接口（mock 文档注释中已声明不复制任何私有 MCU 线协议，此设计
正是为此准备）。推论：接口定义必须精确、文档化、版本化——接口中的
任何含糊都会在厂商联调时放大成集成成本。模拟器上验证过的行为，
就是厂商交付物的验收基准。

**全模拟测试策略（2026-12-19 用户决策，同上讨论延伸）**：不只是传感器——
**传感器和设备全部走模拟器**，以获得确定性测试环境。模拟器独有的
测试能力：故障注入（设备离线/故障码）、传感器噪声、阈值边界值、
完全可重复。诚实的边界：模拟器验证软件逻辑（规则引擎/DOP 适配/
状态机/语音反馈——这些在模拟中等效），但**不验证物理层**（真实面板
GPIO、wifi 稳定性、传感器噪声特性）。因此真面板冒烟路径保留：
逻辑在模拟器跑熟，真硬件做最终抽查，两层互补不互相替代。

### 3.2 触发器类型

| 类型 | 例子 | 求值方式 |
|---|---|---|
| event-edge | 天黑、天亮 | 状态穿越：lux 从上穿下阈值（带迟滞防抖） |
| state-condition | 温度过高、门未关 | 水平条件持续为真（带重复抑制） |
| time | 晚上十一点 | 时钟穿越（分钟粒度） |

### 3.3 触发纪律（关键设计点）

1. **边沿触发而非水平触发**：`lux < 阈值` 变真的那一刻执行一次；保持黑暗**不重复执行**——否则每小时关一次灯会疯
2. **迟滞**：暗阈值 50lux、亮阈值 80lux 分离，防止黄昏临界抖动反复触发
3. **重启安全**：触发历史落盘（`/tmp/rule-fires.jsonl` + evidence_stream 审计），重启后不重复补触发，也不丢状态
4. **手动覆盖尊重**：规则把灯关了，用户又手动打开——规则**不应**立刻再关（边沿已消费，自然满足；若改水平触发则需 inhibit 窗口）
5. **诚实执行**：动作走 `Executor` 同一前置检查——设备不可达则记 `execution_failed`，不假装成功

## 4. 运行时架构

```text
rule-runtime.py（新守护进程，S50ruleruntime 启动项）
  ├─ 状态源
  │   ├─ /tmp/home-device-state.json（现有，设备状态）
  │   ├─ 面板状态上报通道（传感器 lux，待硬件）
  │   └─ 时钟（time.time，分钟粒度）
  ├─ 评估循环（10-30s 周期，T113 算力零压力）
  │   ├─ 加载 /opt/home-rules-saved.json
  │   ├─ 每条规则：构造 Condition → check(state)
  │   ├─ 边沿检测：与上一周期求值结果对比
  │   └─ 触发 → 提交 scheduler（准入可见）
  ├─ 执行
  │   └─ Planner/Executor（与语音命令同路径，含 device-action hook）
  ├─ 反馈
  │   ├─ 语音播报（复用 voicefb：X已打开/已关闭）
  │   └─ /tmp/rule-fires.jsonl 审计
  └─ 测试通道
      └─ 状态注入接口（无传感器时验证全链路）
```

### 关键交互：与语音链路的麦克风互斥

自动触发时的语音播报同样走 `mark_playback_muted`——**但必须评估**：播报是主动行为，用户在看电视时盒子突然说话，麦克风若因此错过用户指令是可接受代价（播放 mute 机制已存在，直接复用）。

## 5. 验证计划（无传感器先行）

1. 注入伪 lux 状态 → 观察穿越阈值时规则触发
2. 时钟触发器：创建"1 分钟后"规则验证时间链路
3. 迟滞验证：lux 在阈值附近抖动不重复触发
4. 重启验证：触发历史不丢失不重复
5. 手动覆盖：规则关 → 语音开 → 规则不立即反击

## 6. 工作量估计与分期

```text
第一期（核心，~200 行 python）：评估循环 + 边沿检测 + Executor 复用
  + 状态注入测试通道 + 审计日志
第二期：scheduler 接入（多规则并发纪律）+ 语音反馈
第三期：传感器接入（依赖面板硬件）+ 天文时钟兜底
第四期：rule_lifecycle 接入（规则版本/撤销/审查——知识系统级能力）
```

## 7. English summary

The voice pipeline can now persist rules (`when dark → turn off light`) as JSON,
but nothing executes them. The runtime is an orchestration layer, not a rewrite:
ruleintel's `action.py` already provides `Condition`/`Planner`/`Executor` (the
honest execution path shared with voice commands), `scheduler.py` provides
admission-visible execution discipline, and `evidence_stream.py` provides audit
infrastructure. What must be built: trigger evaluators (event-edge with
hysteresis, state-condition, time), edge detection, restart-safe fire history,
and a small daemon evaluating rules every 10-30s. Semantics decision: "dark"
means ambient light below threshold — a light sensor on the ESP32S3 panel is
the truthful source (reporting lux as device state through the existing channel);
solar-clock calculation is an acknowledged proxy fallback. Manual overrides are
respected naturally by edge-triggering: a consumed edge never re-fires while
the condition merely holds.
