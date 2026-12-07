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
| 取刻度和失锁证据 | `GET /api/evidence`、`GET /api/gaps` | `run`，证据还需 `at` |
| 导出 | `GET /api/bundle`、`GET /api/report` | `run` |
| 慢调轨迹 | `POST /api/trajectory`、`POST /api/trajectory/verify` | 轨迹请求或 `run` + 接手参数 |
| 复算并导入 | `POST /api/verify` | 复核件对象 |

写入端点使用 `Content-Type: application/json`。每份录制最多 32 个来源和 20,000 条交换。每次回放最多 400 个递增刻度。正负偏移、失败交换与缺测状态的解释见 `PROJECT_SPEC.md`。

## 慢调下游的偏移校正轨迹导出

只允许慢调的下游进程接手回放授时结果时，用 `chronocable.trajectory` 把授时帧翻译成可执行轨迹。所有计算在半微秒整数单位 `x2` 上完成（与回放 `interval_x2` 同单位），导出校正值保留 0.5 μs 精度。

输入三件套：接手刻度 `handover_at`、当时已应用的校正量 `applied_us`（或 `applied_x2`）、每刻最大改变量 `max_step_us`（或 `max_step_x2`，x2 单位按每个整数刻度坐标计；跨稀疏刻度的路段按刻度差累计预算）。约束是从起值连续衔接、每个有生效区间的回放点落在当刻闭区间内、所有整数刻度上的逐步改变不超过速率上限。

两种调用方式：

- 直接给帧（题目三刻度反例见 `examples/trajectory-case.json`）：

```bash
python3 -m chronocable.trajectory --input examples/trajectory-case.json
python3 -m chronocable.trajectory --demo        # 同一反例的内置演示
python3 -m chronocable.trajectory --input examples/trajectory-case.json --csv
python3 -m chronocable.trajectory --check       # 算法契约自检
```

该反例起值 0 μs，后续两帧分别允许 [0,2] 与 [3,4] μs，每刻最多 1 μs：相邻区间逐对可接（2→3 μs 恰用满 1 μs），但从起值出发在刻度 1 最多到 1 μs，刻度 2 即首个无可达校正的刻度。导出区分 `first_unreachable_tick`（断点）、`frames_used`（使用的授时帧及锚点来源）和 `trajectory.points`（断点前可执行轨迹）；`breakpoint.pairwise_adjacent` 同时给出逐对桥接证据。

- 接已保存回放：`POST /api/trajectory` 传 `{"run": "<回放 id>", "handover_at": 13, "applied_us": 0, "max_step_us": 1}`。服务从接手刻起取连续的有区间帧；保持帧（`holding`）只继续约束范围，谱系仍指向原锁定锚点（`anchor_tick` 与 `anchor_sources`）；遇到第一个无区间帧（失步/获取中）本段结束，`segment.terminator` 留证，失步后再次移交必须重新给起值。

有解时导出包含路点、路段 `legs`、归并后的 `segments` 交界与 `balanced_quantized_ramp_v1` 取值规则（相邻路点间把总改变量均衡拆成半微秒整数步，大步在前，每步不超速）。调用方可用 `POST /api/trajectory/verify`（body 为导出的 `plan` 加 `ticks`）或 Python 的 `trajectory.value_at / check_ticks / verify_plan` 复算任一中间刻度的校正与单步最大速率。浏览器工作台的“慢调移交 · 偏移校正轨迹”面板可直接导出当前回放、载入三刻度反例、下载 JSON 并核对任意刻度。

## 构建和验证

```bash
python3 -m compileall -q chronocable tools tests
python3 -m unittest discover -s tests
python3 -m tools.observe replay
python3 -m tools.observe trajectory
python3 -m tools.observe restore
```

`tools.observe` 使用临时数据库和动态分配的本机端口，从 HTTP 入口观察合成录制的生产工作流。可选操作及验证入口在 `.project-runtime.json`。自动化测试套件延后。
