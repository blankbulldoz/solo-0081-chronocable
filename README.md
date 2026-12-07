# 时缆 Chronocable

时缆是用于复核网络授时的 HTML + Python 工作台。以 NTP 四时间戳录制为输入，复算候选偏移区间、独立上游票数和实际锁定轨迹。可以对照两套策略，并把完整复核件交给另一实例独立重放。

## 启动

需要 Python 3.10 或更新版本，使用随 Python 提供的 SQLite 和 HTTP 服务。浏览器端为原生 HTML、CSS、JavaScript 模块。

```bash
python3 -m chronocable --port 8784 --db state/chronocable.sqlite3
```

打开 `http://127.0.0.1:8784`，点击 **载入示例**。示例会直接计算回放。点击刻度 **13** 看旧锁定锚点如何维持误差界，在来源表点击任一交换查看四时间戳。将对照策略的保持上限改为 **3** 并计算对照，可以看到刻度 13 的候选保持一致，实际状态由保持变成失步。默认对照策略另外提高了独立域门槛，若只比较保持上限请把两边门槛均设为 **2**。

**导入录制** 接收 `examples/cutover.json` 所示格式。`at` 是观测刻度，t1–t4 以微秒记录，时间戳绝对值上限为 `10¹⁵`。所有 `x2` 数值除以二即为微秒。SQLite 文件将归一化录制和回放保存在本机。从 **复核交接** 下载 JSON 复核件和 CSV 刻度明细。可用另一个端口和新数据库打开第二实例并导入复核件。

**两侧录制对照** 机房两边各有一份切换录制时，使用主界面下方的 **两侧录制对照 · 跨机房切换** 面板：为甲、乙两侧分别选择已导入录制、原生回放刻度、策略、到公共时间轴的整数平移量（公共刻度 = 原生刻度 + 平移）和已知采集缺口（原生闭区间，如 `26-34`，多个用逗号分隔），再填写公共检查刻度与最大引用年龄。两侧仍只在各自原生刻度上推进授时状态，公共检查刻度仅作对齐展示；补充检查刻度不会改变任何一侧随后是锁定还是仍在获取（对照响应中的两侧回放指纹与独立 `/api/replay` 一致）。每个公共检查点按 `c - shift` 映射回该侧原生刻度，只在同一采集段内借用此前最近一个已发生的原生帧，并给出引用原生刻度、映射公共位置与年龄；引用年龄超过 `max_age`、映射点落入缺口或最近帧在缺口另一侧（借帧跨过缺口）时该侧记为不可比，整行不可比。结果把可比时的两侧状态、生效区间及差值与引用信息并列，标出首个实际看到分歧的公共检查位置（附两侧引用帧，避免把迟到观测当成更早的状态转变）以及连续不可比区间；点击“原生帧”可把该侧回放载入上方轨迹与证据页。点 **载入两侧示例** 可一键导入 `examples/side-west.json`（采样间距 4 的密采样）与 `examples/side-east.json`（间距 10，锁定附近第 30 槽位漏采，缺口 `26-34`、平移 +6、获取门槛 3）并自动对照。原来的同录制双策略对照（“对照另一套策略”）与 `POST /api/compare` 保持不变。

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
| 对照 | `POST /api/compare` | `capture`、`ticks`、`left`、`right`（同一录制、同一组刻度） |
| 两侧录制对照 | `POST /api/compare-sides` | `checks`、`max_age`、`sides.left/right`；每侧含 `capture`、`ticks`、`policy`、`shift`、`gaps` |
| 两侧示例场景 | `GET /api/two-side-example` | 返回场景参数与 `side-west`、`side-east` 两份录制 |
| 取刻度和失锁证据 | `GET /api/evidence`、`GET /api/gaps` | `run`，证据还需 `at` |
| 导出 | `GET /api/bundle`、`GET /api/report` | `run` |
| 复算并导入 | `POST /api/verify` | 复核件对象 |

写入端点使用 `Content-Type: application/json`。每份录制最多 32 个来源和 20,000 条交换。每次回放最多 400 个递增刻度。正负偏移、失败交换与缺测状态的解释见 `PROJECT_SPEC.md`。

## 构建和验证

```bash
python3 -m compileall -q chronocable tools
python3 -m tools.observe replay
python3 -m tools.observe restore
python3 -m tools.observe twoside
```

`tools.observe` 使用临时数据库和动态分配的本机端口，从 HTTP 入口观察合成录制的生产工作流。`twoside` 工作流用 `examples/side-west.json` 与 `examples/side-east.json` 核对跨录制对齐：首歧公共刻度 6、缺口不可比区间 `[32,44]`、各类不可比原因，以及加密补充公共检查刻度前后两侧回放指纹与锁定轨迹不变。两侧示例数据可由 `python3 tools/make_two_side_example.py` 重新生成。可选操作及验证入口在 `.project-runtime.json`。自动化测试套件延后。
