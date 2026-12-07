# 时缆 Chronocable

时缆是用于复核网络授时的 HTML + Python 工作台。以 NTP 四时间戳录制为输入，复算候选偏移区间、独立上游票数和实际锁定轨迹。可以对照两套策略，并把完整复核件交给另一实例独立重放。

## 启动

需要 Python 3.10 或更新版本，使用随 Python 提供的 SQLite 和 HTTP 服务。浏览器端为原生 HTML、CSS、JavaScript 模块。

```bash
python3 -m chronocable --port 8784 --db state/chronocable.sqlite3
```

打开 `http://127.0.0.1:8784`，点击 **载入示例**。示例会直接计算回放。点击刻度 **13** 看旧锁定锚点如何维持误差界，在来源表点击任一交换查看四时间戳。将对照策略的保持上限改为 **3** 并计算对照，可以看到刻度 13 的候选保持一致，实际状态由保持变成失步。默认对照策略另外提高了独立域门槛，若只比较保持上限请把两边门槛均设为 **2**。

**导入录制** 接收 `examples/cutover.json` 所示格式。`at` 是观测刻度，t1–t4 以微秒记录，时间戳绝对值上限为 `10¹⁵`。所有 `x2` 数值除以二即为微秒。SQLite 文件将归一化录制和回放保存在本机。从 **复核交接** 下载 JSON 复核件和 CSV 刻度明细。可用另一个端口和新数据库打开第二实例并导入复核件。

## HTTP 接口

| 操作 | 入口 | 参数 |
|---|---|---|
| 浏览已导入录制或录制详情 | `GET /api/captures`、`GET /api/capture` | 详情传 `id` |
| 导入录制 | `POST /api/captures` | 录制对象 |
| 读单次交换 | `GET /api/exchange` | `capture`、`exchange` |
| 读来源窗口 | `GET /api/source` | `capture`、`peer`、`at`、可选 `policy` JSON |
| 读共识候选 | `GET /api/decision` | `capture`、`at`、可选 `policy` JSON |
| 获取默认策略 | `GET /api/defaults` | |
| 创建及取回放 | `POST /api/replay`、`GET /api/run` | 创建传 `capture`、`ticks`、`policy`；取回传 `id` |
| 对照 | `POST /api/compare` | `capture`、`ticks`、`left`、`right` |
| 维护中断演练及取回 | `POST /api/drills`、`GET /api/drill` | 创建传 `capture`、`ticks`、`policy`、`plan`；取回传 `id` |
| 取刻度和失锁证据 | `GET /api/evidence`、`GET /api/gaps` | `run`，证据还需 `at` |
| 导出 | `GET /api/bundle`、`GET /api/report` | `run` |
| 复算并导入 | `POST /api/verify` | 复核件对象 |

写入端点使用 `Content-Type: application/json`。每份录制最多 32 个来源和 20,000 条交换。每次回放最多 400 个递增刻度。正负偏移、失败交换与缺测状态的解释见 `PROJECT_SPEC.md`。

## 构建和验证

```bash
python3 -m compileall -q chronocable tools
python3 -m tools.observe replay
python3 -m tools.observe restore
python3 -m tools.drillcheck
```

`tools.observe` 使用临时数据库和动态分配的本机端口，从 HTTP 入口观察合成录制的生产工作流。可选操作及验证入口在 `.project-runtime.json`。自动化测试套件延后。

## 维护中断演练

值班员可在维护窗口审批前，对一份已有录制提交若干段按链路（`kind: "link"`）或上游相关域（`kind: "upstream"`）标记的计划中断。每段为左闭右开整数区间 `[begin, end)`：收集刻度满足 `begin <= at < end` 且来源持有对应链路或上游标签的交换，演练时视为当时完全没有被采集。重叠中断可命中同一交换，但样本只消失一次；命中台账列出全部命中原因。

`POST /api/drills` 与一次普通回放共用同一组刻度和策略，返回原回放与演练回放的逐刻度并排结果、两侧首次失锁/重新锁定刻度（或右删失未恢复原因）、被隐藏交换台账，以及演练录制摘要。窗口、代表样本、共识票数和获取/锁定/保持/失步状态全部由剩余记录重新计算：隐藏原第一名代表时窗口内旧样本会接替；中断结束后仍需连续积满 `acquire` 次共识才能重新锁定。演练录制、两侧回放和演练结论按内容地址原子保存，可通过 `GET /api/drill`、`GET /api/run`、`GET /api/evidence` 回查触发变化的交换与中断区间。`python3 -m tools.drillcheck` 覆盖东向断链、左闭右开边界、重叠命中、代表接替、重新获取门槛和未恢复原因。
