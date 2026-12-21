# DOP 传输绑定规范

> 本文档描述 DOP 设备抽象（见 [dop-specification.md](dop-specification.md)）
> 在具体传输介质上的绑定方式。
>
> 核心原则：**设备抽象是传输无关的**。能力三元组、三层回执、事件流、生命周期
> 在所有绑定中语义一致；传输绑定只负责"怎么把事实运过去"。

---

## 1. 绑定概念

一个 DOP 部署中，同一个网关可以同时使用多种绑定：

```text
主机（T113）
   │  DOP-over-HTTP（已验证）
   ▼
86 面板网关 ─┬─ internal_sim    内部模拟设备（开发/演示）
             ├─ dop_uart        DOP 串口帧 → 廉价 MCU 执行器
             └─ modbus_rtu      Modbus 转换 → RS485 工业设备
```

网关内部维护**绑定表**，把每个设备映射到传输通道：

```json
{
  "bindings": [
    { "device_id": "living_room_light", "transport": "internal_sim" },
    { "device_id": "gh01_fan_01", "transport": "dop_uart", "port": "uart1", "address": "gh01_fan_01" },
    { "device_id": "th_sensor_01", "transport": "modbus_rtu", "bus": "rs485", "slave": 1,
      "registers": { "temperature": { "type": "holding", "addr": 0, "scale": 0.1 } } }
  ]
}
```

绑定表是**网关的内部实现细节**，不属于上游可见契约。上游只通过统一接口看到设备；
设备描述符可携带只读的 `transport` 诊断字段，但控制路径不得依赖它。

---

## 2. DOP-over-HTTP 绑定 `[已验证]`

参考实现中唯一已完整验证的绑定。适用于有 IP 能力的设备与网关。

### 2.1 端点

控制器暴露以下端点（`{base}` 为控制器根地址，如 `http://192.168.0.20`）：

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `{base}/dop/v1/controller` | 控制器信息 + 设备列表 |
| GET | `{base}/dop/v1/devices/{id}/descriptor` | 设备静态描述（能力三元组） |
| GET | `{base}/dop/v1/devices/{id}/state` | 设备当前状态 |
| POST | `{base}/dop/v1/command` | 下发命令，返回三层回执 |
| GET | `{base}/dop/v1/events?since_seq=N` | 拉取 seq 大于 N 的事件 |

### 2.2 控制器信息

```json
{
  "controller_id": "esp32s3_panel_01",
  "controller_type": "esp32s3_panel",
  "protocol": "dop",
  "protocol_version": "1.0",
  "fw_version": "0.1.0",
  "devices": [
    { "device_id": "living_room_light", "device_type": "light", "online": true }
  ]
}
```

### 2.3 设备状态

```json
{
  "device_id": "living_room_fan",
  "status": "online",
  "properties": { "state": "on", "speed": 2, "fault": 0 },
  "updated_at": 1700000000
}
```

### 2.4 命令

请求：

```json
{
  "device_id": "living_room_fan",
  "action": "set_speed",
  "value": 2,
  "trace_id": "cmd_host_0001"
}
```

响应：三层回执（完整字段见核心规范第 6 节）。HTTP 状态码表达传输语义
（200/404/422/400），业务结果永远在响应体中。

### 2.5 事件拉取

```json
{
  "events": [
    { "seq": 7, "ts": 1700000000, "device_id": "living_room_fan",
      "event": "state_changed", "data": { "state": "on" }, "source": "remote_command" }
  ],
  "latest_seq": 7
}
```

### 2.6 实现注意事项

- 嵌入式 HTTP 服务器的通配符路由能力有限（ESP-IDF `httpd` 仅支持末尾 `*`），
  设备路径建议整体通配后在内部分发；
- JSON 序列化注意重复键问题（cJSON `AddItem` 不会去重，回执组装应用 replace-or-add）；
- 事件缓冲容量有限（参考实现为环形缓冲），主机应高频消费或以 seq 对账容忍空洞。

---

## 3. DOP-over-UART 帧绑定 `[原型]`

适用于无网络能力的廉价 MCU 下游设备（RS485/点对点串口）。
**状态：控制器侧原型存在，尚未与真实下游固件完成联调。厂商实现前请与项目方对齐。**

### 3.1 帧格式

```text
┌──────┬──────┬─────┬──────┬────────┬─────────────────┬──────┬─────┐
│ SOF0 │ SOF1 │ VER │ TYPE │ BODYLEN│ BODY            │ CKSUM│ EOF │
│ 0xAA │ 0x55 │ 1B  │ 1B   │ 2B LE  │ 变长            │ 2B   │ 1B  │
└──────┴──────┴─────┴──────┴────────┴─────────────────┴──────┴─────┘
```

BODY 固定前缀：

```text
trace_id     16B ASCII 定长   请求/响应关联（串口无连接，必须显式关联）
device_id    24B ASCII 定长
device_type   8B ASCII 定长
timestamp     4B LE 秒级时间戳
payload      剩余字节，按 msg_type 解释
```

### 3.2 消息类型

| type | 方向 | 用途 |
|---|---|---|
| `0x01` CMD_WRITE | 主→从 | 写控制 |
| `0x02` READ | 主→从 | 读单设备状态 |
| `0x03` BATCH_READ | 主→从 | 批量读 |
| `0x05` DISCOVER_REQ | 主→从 | 发现探测 |
| `0x06` DESCRIPTOR_REQ | 主→从 | 请求能力描述 |
| `0x11` ACK | 从→主 | 写回执 |
| `0x12` READ_RESULT | 从→主 | 读结果 |
| `0x13` BATCH_READ_RESULT | 从→主 | 批量读结果 |
| `0x15` DISCOVER_ACK | 从→主 | 发现应答 |
| `0x16` DESCRIPTOR_ACK | 从→主 | 能力描述应答（functions/properties/events） |
| `0x21` REPORT | 从→主 | 设备主动上报（异步，无请求） |

### 3.3 与传输无关语义的映射

- `trace_id` 关联命令与回执，等价于 HTTP 的请求/响应天然配对；
- REPORT 帧即事件流的串口形态，网关收到后转换为 DOP 事件（分配上游 seq）；
- 写回执 ACK 必须携带分层状态（协议/业务/执行），字段编码方式待定稿；
- 命令状态机：网关侧按 `idle → pending → success/timeout/retrying/failed` 跟踪，
  超时与重试参数可配置（参考：命令超时 1~3s，重试上限 2 次）。

### 3.4 总线特性注意事项

- 半双工总线（RS485）上，发送命令前需清空接收队列中的异步 REPORT，
  否则会与回执混淆；REPORT 应由独立接收任务归口处理；
- 多从机场景需要寻址方案（当前帧格式用 `device_id` 字符串寻址，
  总线仲裁与冲突避让待规范细化）。

---

## 4. Modbus 转换绑定 `[已规范未实现]`

适用于既有工业设备（继电器模块、Modbus 温湿度传感器、变频器）。
网关做 DOP ↔ Modbus RTU 协议转换。

### 4.1 网关职责

1. **轮询维护状态**：Modbus 是主从协议，从机不会主动上报。网关按周期读寄存器，
   在内存中维护设备状态镜像；
2. **事件生成**：检测到镜像变化时生成 DOP 事件（`source` 标记为轮询发现）。
   变化检测应有死区/节流，数值型传感器尤其重要；
3. **离线判定**：连续 N 次 CRC 错误/超时（建议 N=3）→ 设备 `OFFLINE` 并产生事件；
   恢复后回到 `ONLINE` 并产生恢复事件；
4. **写验证**：写线圈/寄存器后应回读比对，回读不一致时 execution_status 不得报 done。

### 4.2 三层回执在 Modbus 下的具体含义

| 层 | Modbus 具体语义 |
|---|---|
| protocol | RTU 帧事务本身：CRC 校验、从机应答、异常码、总线电气状态 |
| business | 寄存器映射存在、数值在设备声明的 legal_range 内、设备不在保护/互锁状态 |
| execution | 写入后回读一致；对慢速执行器为 executing + 后续事件确认 |

**Modbus 事务成功只是 protocol 层成功。** 从机正确应答了写入，不代表参数落到了
合法范围，更不代表执行机构动作了——网关必须按层分别判定，不得简化。

### 4.3 寄存器映射配置

每个 Modbus 设备的绑定表条目应包含：

```json
{
  "device_id": "th_sensor_01",
  "transport": "modbus_rtu",
  "bus": "rs485",
  "slave": 1,
  "poll_interval_ms": 2000,
  "registers": {
    "temperature": { "type": "input", "addr": 0, "scale": 0.1, "unit": "celsius" },
    "humidity":    { "type": "input", "addr": 1, "scale": 0.1, "unit": "percent" }
  },
  "coils": {
    "state": { "addr": 0, "write_verify": true }
  }
}
```

映射表是产品集成数据，厂商应按具体设备型号维护——这正是"厂商实现"的主要工作量所在。

### 4.4 半双工与扫描周期

- RS485 半双工：同一总线上的读写事务必须串行化（网关内部锁）；
- 多从机轮询周期按从机数量预算：例如 8 个从机、每个事务 50ms，
  全量一轮 400ms——传感器 2s 周期可达，开关量需要更短或分组优先级；
- 写命令应抢占轮询间隙优先下发，避免控制延迟被轮询周期放大。

---

## 5. 绑定实现检查单

厂商实现新绑定时，对照以下清单自验：

```text
□ 能力三元组在该绑定下完整可达（descriptor 或等价握手）
□ 三层回执逐层可区分（不允许合并为单一 success）
□ 越界/不支持/设备不存在三类错误可区分并附诊断字段
□ 事件流有单调 seq（或网关可重建单调序）
□ 本地物理操作与远程命令可区分（source 标记）
□ 离线判定与恢复事件
□ 慢速执行器 executing 语义
□ 级联时失败透传不被吞掉
```

---

## 6. 各绑定状态一览

| 绑定 | 状态 | 说明 |
|---|---|---|
| DOP-over-HTTP | 已验证 | T113 ↔ ESP32-S3 面板端到端语音控制通过 |
| DOP-over-UART | 原型 | 控制器侧帧协议原型存在，下游固件联调未完成 |
| Modbus RTU 转换 | 已规范未实现 | 语义已定，面板固件尚未实现转换层 |
| DOP-over-TCP（长连接推送） | 草案 | 为推送+心跳模型预留，见核心规范第 10 节 |
