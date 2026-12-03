# AGENT.md — OScope 项目执行说明书

> 初始规划已随基线提交保留。当前操作方法、技术取舍和验收结果以 README 与 `docs/` 为准。公开发布使用项目的真实提交历史。

> 这是一份给 AI 编码代理（以及人类队友）的**唯一事实来源**。开始任何工作前先读完本文。
> 本文没写的东西，先问，不要猜。

---

## 0. 一句话

**OScope：在 openEuler 上观测系统行为，定位异常根因，并给出可验证的证据链。**

它不是监控面板。监控面板给你曲线，OScope 给你**结论 + 证据 + 建议**。

### 背景

- 比赛：2026 全国大学生计算机系统能力大赛 · 操作系统设计赛 · 华东区域赛
- 赛道：**操作系统应用开发**（方向：系统工具 / 系统软件调试工具）
- 队伍：2 人。参赛队员主导架构设计、核心实现、环境验证与答辩；AI 编程工具仅用于局部代码补全、单测补充与文档润色等辅助工作
- **提交截止：2026-12-24 23:59。12-23 必须交出首版。**
- 提交物：GitLab 仓库（代码 + 文档 + 演示视频链接），全程开源

### 为什么这个题能赢

1. openEuler 是赛道点名的开源 OS，契合度满分
2. 系统含量足：`/proc`、cgroup v2、PSI、`schedstat`、fd、进程树，全是可讲的 OS 机制
3. 教学分（10%）是白送的：三个一键故障实验就是现成的教学案例
4. 差异化：别人做"看板"，你做"归因 + 教学实验"

---

## 1. 硬约束（不可违背）

| 约束 | 说明 |
|---|---|
| 运行环境 | **openEuler 24.03 LTS**（cgroup v2 + PSI）。开发可在 Ubuntu 22.04，但最终演示在 openEuler |
| 语言/版本 | Python ≥ 3.10，全项目单一语言，不混 C/Go |
| 依赖白名单 | `psutil` `fastapi` `uvicorn` `pydantic` `numpy` `pytest`；`scikit-learn` 仅允许用于辅助离群检测 |
| 禁止依赖 | Prometheus / InfluxDB / Redis / 消息队列 / Node 构建链 / 任何前端框架 / Docker 编排 |
| 硬件 | 零硬件。不需要单片机、传感器、开发板 |
| 启动方式 | `python -m oscope run` 一条命令起全流程；不要求 systemd（答辩时口头说明"生产会托管"） |
| 权限 | 普通用户必须能跑通核心功能；root 只作为增强（`/proc/PID/io`、部分 cgroup 读数） |
| 证据强制 | **任何根因结论必须带 `evidence` 数组，元素必须是真实读到的路径 + 字段 + 数值 + 时间窗。** 无证据的结论 = bug |
| 可演示 | 每个里程碑结束时必须"能跑、能演"，禁止长期半成品 |
| eBPF | **可选加分项，不在 MVP 路径上。** 12-18 之后有余力再碰 |

### 时间红线

- 今天：2026-12-03
- 12-17：检测 + 根因必须闭环，否则降级
- 12-20：**停止加新功能**，之后只做文档、视频、修 bug
- 12-23：首版提交

---

## 2. 评分对齐（写每个函数前先问：这加的是哪一分）

| 分项 | 权重 | 对应产物 |
|---|---|---|
| 代码 | 30% | 采集/存储/检测/归因/输出 五层解耦，可单测 |
| 文档 | 30% | `docs/design.md` + `docs/test.md`（**含对比分析**）+ `docs/lab.md` |
| 教学价值 | 10% | 三个一键故障实验 + 实验报告模板 |
| 工程规范 | 10% | README / LICENSE / 规范化 commit / `make check` |
| 演示答辩 | 20% | "注入故障 → 30 秒定位根因"的闭环演示 + 3 分钟视频 |

**对比分析必须有这张表**（写进 `docs/test.md`）：

| 对比对象 | 指标 |
|---|---|
| netdata / node_exporter | 自身 CPU%、RSS、功能覆盖矩阵 |
| 传统阈值告警 | 同一故障场景下：检出时间、误报次数、是否给出根因 |
| 三种检测器（阈值 / EWMA / CUSUM） | 注入故障的召回率、误报率 |

**自身开销是硬指标**：OScope 自己 CPU 占用必须 < 5%，RSS < 80MB。监控工具自己吃 20% CPU 是致命的。

---

## 3. 架构

```
┌─────────────┐   ┌──────────┐   ┌──────────┐   ┌────────────┐
│  collector  │──▶│  store   │──▶│ detector │──▶│ attributor │
│ /proc /sys  │   │  SQLite  │   │ EWMA     │   │ 证据链 +   │
│ /cgroup     │   │  环形缓冲 │   │ CUSUM    │   │ 根因 + 建议│
└─────────────┘   └──────────┘   └──────────┘   └─────┬──────┘
        │                                               │
        │              ┌──────────────┐                 │
        └─────────────▶│  snapshot    │◀────────────────┘
                       │ 进程树/fd/cg │
                       └──────────────┘
                               │
                    ┌──────────┴──────────┐
                    ▼                     ▼
              ┌──────────┐          ┌──────────┐
              │   api    │          │   web    │
              │ FastAPI  │─────────▶│ ECharts  │
              └──────────┘          └──────────┘
```

### 目录结构（严格按此，不要自创）

```
oscope/
├── AGENT.md
├── README.md
├── LICENSE
├── Makefile
├── pyproject.toml
├── oscope/
│   ├── __init__.py
│   ├── __main__.py          # CLI 入口：doctor / top / run / lab / replay
│   ├── config.py            # 采样间隔、阈值、路径常量
│   ├── collector/
│   │   ├── procfs.py        # /proc 解析
│   │   ├── cgroup.py        # cgroup v2 读取
│   │   ├── psi.py           # /proc/pressure
│   │   └── model.py         # dataclass：Sample / ProcSample / FdStat
│   ├── store/
│   │   ├── db.py            # SQLite WAL、建表、写入、查询
│   │   └── schema.sql
│   ├── detector/
│   │   ├── ewma.py          # EWMA + MAD 稳健 z-score
│   │   ├── cusum.py         # 漂移检测
│   │   └── rules.py         # 根因规则（见第 5 节）
│   ├── attributor/
│   │   ├── evidence.py      # 证据收集与序列化
│   │   └── report.py        # 结论/建议生成
│   ├── api/
│   │   ├── app.py
│   │   └── routes.py
│   └── labs/
│       ├── runner.py        # cgroup 隔离 + 超时清理
│       ├── mem_leak.py
│       ├── fork_bomb.py
│       └── io_jitter.py
├── web/
│   ├── index.html
│   └── echarts.min.js       # 必须本地化，禁止 CDN
├── scripts/
│   ├── bench_overhead.py    # 自身开销对比
│   └── bench_detectors.py   # 三种检测器对比
├── tests/
└── docs/
    ├── design.md
    ├── test.md
    └── lab.md
```

---

## 4. 领域知识（照抄，不要自己编字段名）

### 4.1 采集点清单

| 用途 | 路径 | 关键字段 | 频率 | 备注 |
|---|---|---|---|---|
| 系统 CPU | `/proc/stat` | `cpu` 行各列（jiffies） | 1s | 除以 `USER_HZ`（通常 100） |
| 内存 | `/proc/meminfo` | `MemTotal/MemAvailable/Cached/SwapTotal` | 1s | 单位 kB |
| 内存压力 | `/proc/pressure/memory` | `some`/`full` 的 `avg10 avg60 avg300 total` | 1s | 需 `CONFIG_PSI` |
| CPU 压力 | `/proc/pressure/cpu` | 同上 | 1s | |
| IO 压力 | `/proc/pressure/io` | 同上 | 1s | |
| 负载 | `/proc/loadavg` | 1/5/15 分钟 | 1s | |
| 进程列表 | `/proc/[pid]/stat` | 第 1 列 `comm`、第 14 `utime`、15 `stime`、第 3 `state` | 1s | **comm 可能含空格，用括号截取** |
| 进程状态 | `/proc/[pid]/status` | `VmRSS` `VmSize` `Threads` `Name` | 1s | |
| 内存细分 | `/proc/[pid]/smaps_rollup` | `Rss` `Pss` `Anonymous` `Shared_Clean` | 5s | 泄漏判据的核心字段 |
| 进程 IO | `/proc/[pid]/io` | `read_bytes` `write_bytes` `rchar` `wchar` | 5s | 非 root 读自己进程；他人进程可能 EACCES |
| 调度统计 | `/proc/[pid]/schedstat` | ①on-CPU ns ②run_delay ns ③运行次数 | 1s | **判 "CPU 被抢占" 的唯一可靠依据** |
| fd 明细 | `/proc/[pid]/fd/` | 目录项数 + `readlink` 目标前缀 | 5s | 分类：`socket:` `pipe:` `anon_inode:` `REG/` |
| cgroup | `/sys/fs/cgroup/<path>/` | `pids.max` `pids.current` `memory.current` `memory.peak` `cpu.stat` `io.stat` | 1s | cgroup **v2** 统一层级 |
| 内核信息 | `/proc/version`、`/sys/fs/cgroup/cgroup.controllers` | — | 启动一次 | 用于 `doctor` 能力自检 |

### 4.2 指标定义（全项目统一，文档里也这么写）

```python
# 采样窗口 Δt（秒），两次采样间的增量
cpu_pct        = Δon_cpu_ns  / Δwall_ns * 100      # 来自 schedstat 字段①；缺失时退化为 Δ(utime+stime)/HZ
run_delay_pct  = Δrun_delay_ns / Δwall_ns * 100    # schedstat 字段②，>30% 说明在等 CPU
rss_anon       = smaps_rollup.Anonymous            # 字节
fd_count       = len(/proc/pid/fd)                 # 个
io_read_bytes  = /proc/pid/io.read_bytes           # 累计字节，需差分
psi_mem_some10 = pressure/memory 的 some.avg10     # 百分比
```

**时间基准**：进程指标一律用 `time.monotonic()` 计算 Δt；入库时同时存 `monotonic` 与 `wall`，避免系统改时间导致曲线跳变。

### 4.3 采集开销控制

- 主循环 1s 一轮，**只读 stat/status**；smaps_rollup、fd 目录、io 用 5s 轮转（每轮只扫 1/5 进程）
- 进程数 > 2000 时自动降到 5s 一轮，并打印降级日志
- 单轮采集耗时必须记录，超过 200ms 打 warning

---

## 5. 检测与归因规格

### 5.1 算法分层（不要用孤立森林当主检测器）

| 场景 | 算法 | 默认参数 |
|---|---|---|
| 单指标稳态偏离 | EWMA（α=0.3）+ 稳健 z-score（用 **MAD**，不用标准差） | 触发：\|z\| > 4，且连续 3 个点 |
| 缓慢漂移 / 泄漏 | CUSUM（k=0.5σ, h=5σ）或 Theil-Sen 斜率 | 触发：斜率显著 ≠ 0 且持续 > 10 分钟 |
| 多维组合离群 | iForest（辅助，只标"可疑"，**不下根因结论**） | contamination=0.01 |
| 冷却与去重 | 同 (pid, type) 60 秒内只报一次 | — |

### 5.2 根因规则（五条，全部要带证据）

| type | 判据 | 结论模板 |
|---|---|---|
| `memory_leak` | `smaps_rollup.Anonymous` 单调上升，Theil-Sen 斜率 > 1MB/min，持续 ≥ 10min；排除 page cache 主导 | "PID {pid}({comm}) 匿名页 {window} 分钟增长 {delta}，斜率 {slope}/min，堆增长型" |
| `fd_leak` | `fd_count` 斜率 > 1/min 且同一类型（socket/pipe）占比 > 70% | "PID {pid} 的 {kind} fd 从 {a} 增至 {b}，疑似未 close" |
| `io_wait` | `state=D` 采样占比 > 50% 或 `run_delay_pct` 低但 `write_bytes` 速率高，配合 PSI io.avg10 > 20 | "IO 等待为主：D 态 {pct}%，吞吐 {mbps}MB/s，PSI io avg10={psi}" |
| `cpu_starvation` | `run_delay_pct` > 30% 且 `cpu_pct` < 50% | "CPU 争抢：run_delay 占 wall {pct}%，on-CPU 仅 {cpu}%，非计算瓶颈" |
| `mem_pressure` | PSI memory `some.avg10` > 30 且 `MemAvailable` 下降 | "全局内存压力高（PSI some avg10={x}），先看回收与 swap 再用进程级结论" |

**规则实现纪律**：
- 每条规则一个纯函数 `def check(samples, ctx) -> Alarm | None`，输入是时间窗内的样本，输出是结构化 Alarm
- 阈值全部放 `config.py`，不许硬编码在函数里
- 规则之间不允许互相调用；冲突时按 severity 排序，只报最高

### 5.3 Alarm 数据契约

```json
{
  "id": "a-20261203-0001",
  "ts": 1764763200.0,
  "pid": 1234,
  "comm": "memleak_demo",
  "type": "memory_leak",
  "severity": "warning",
  "confidence": 0.82,
  "conclusion": "PID 1234(memleak_demo) 匿名页 30 分钟增长 480MB，斜率 16MB/min，堆增长型",
  "evidence": [
    {
      "path": "/proc/1234/smaps_rollup",
      "field": "Anonymous",
      "value": 512000000,
      "unit": "B",
      "window_s": 1800,
      "slope_per_min": 16777216
    }
  ],
  "suggest": ["排查 malloc/free 配对", "用 valgrind --leak-check 对同一进程复核"]
}
```

**`evidence` 是评分点，不是装饰。** 每一条都必须是代码里真实读到的，禁止拼字符串编造数值。

---

## 6. 数据模型（SQLite，WAL 模式）

```sql
CREATE TABLE sample (            -- 系统级，1s 一条
  ts REAL PRIMARY KEY, wall REAL,
  cpu_pct REAL, mem_avail_kb INTEGER, load1 REAL,
  psi_cpu10 REAL, psi_mem10 REAL, psi_io10 REAL
);

CREATE TABLE proc_sample (       -- 进程级，按 pid 保留最近 N 分钟
  ts REAL, pid INTEGER, comm TEXT,
  cpu_pct REAL, rss_kb INTEGER, rss_anon_kb INTEGER,
  fd_count INTEGER, run_delay_pct REAL, state TEXT,
  PRIMARY KEY (ts, pid)
);

CREATE TABLE alarm (
  id TEXT PRIMARY KEY, ts REAL, pid INTEGER, comm TEXT,
  type TEXT, severity TEXT, confidence REAL,
  conclusion TEXT, evidence_json TEXT, suggest_json TEXT
);

CREATE TABLE lab_run (
  id TEXT PRIMARY KEY, name TEXT, started REAL, ended REAL,
  cgroup TEXT, exit_code INTEGER, note TEXT
);
```

- 保留策略：`proc_sample` 只留最近 30 分钟（超过就按 1 分钟聚合降采样），防止库无限增长
- 写库用批量事务，每 10 条或每 1 秒提交一次

---

## 7. API 契约

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` | 采集是否在跑、采样间隔、进程数、自身开销 |
| GET | `/api/overview` | 最近 5 分钟系统指标序列 |
| GET | `/api/processes?sort=cpu&limit=20` | 进程排行榜 |
| GET | `/api/alarms?limit=50` | 告警列表 |
| GET | `/api/alarms/{id}` | 单条告警 + 证据详情 |
| POST | `/api/labs/{name}/start` | 启动教学实验（`mem_leak` / `fork_bomb` / `io_jitter`） |
| GET | `/api/labs/{id}` | 实验状态 + 生成的报告 |
| GET | `/` | 静态面板（`web/index.html`） |

响应统一 `{"ok": true, "data": ...}`；错误 `{"ok": false, "error": "..."}`。
**不要做认证、不要做多租户、不要做分页组件**，本地工具不需要。

---

## 8. 教学实验规格（10 分来源）

每个实验必须：**在独立 cgroup 子组里跑 + 硬超时 + 自动清理 + 生成"现象—原因—验证"报告**。

| 实验 | 做法 | 安全约束 |
|---|---|---|
| `mem_leak` | 子进程每 100ms `malloc(1MB)` 不 `free`，上限 800MB | `memory.max=1G`，超时 120s |
| `fork_bomb` | 递归 fork（**禁止管道版真炸弹**） | `pids.max=64`，超时 20s，结束后 `pkill -P` |
| `io_jitter` | `dd` 写 2GB + `ionice -c3` 制造队列抖动 | 写 `/tmp`，`io.max` 限速，结束后删文件 |

**报告模板**（自动生成 Markdown）：

```markdown
## 实验：{name}  时间：{ts}
### 现象
面板在 {t}s 内报出 {type}，CPU {x}%，内存 {y}MB
### 原因（OScope 结论）
{conclusion}
### 证据
{evidence 表格}
### 验证方式
手动执行：{command}
预期看到：{expected}
```

**安全红线**：fork 炸弹绝不允许在无 `pids.max` 限制的环境运行；实验进程必须在独立 cgroup 且带 `MemoryMax`/`TasksMax`。

---

## 9. 里程碑与验收（每条都能用命令验证）

### M1 · 12/03–12/07 采集器
```bash
python -m oscope doctor     # 打印能力矩阵：哪些字段可用、缺什么、降级策略
python -m oscope top        # 终端表格：PID COMM CPU% RSS FD RUN_DELAY%
```
验收：`doctor` 在 openEuler 与 Ubuntu 上都能跑，缺失字段不崩、给出降级说明。
**先写 `doctor`，这是防"猜字段"的第一道闸。**

### M2 · 12/08–12/12 存储 + 面板
```bash
python -m oscope run --interval 1 &
curl -s localhost:8000/api/overview | head
```
验收：浏览器 3 秒刷新出 CPU/内存/PSI 曲线，数据来自真实 `/proc`。

### M3 · 12/13–12/17 检测 + 根因
```bash
python -m oscope lab mem_leak
# 期望 60 秒内 /api/alarms 出现 memory_leak，且 evidence 字段可点开
python -m oscope replay demo/mem_leak.jsonl   # 答辩防翻车
```
验收：**注入故障 → 出根因卡片**，端到端 < 90 秒。

### M4 · 12/18–12/21 对比实验
```bash
make bench      # 生成 results/overhead.csv 与 results/detectors.csv
```
验收：自身 CPU < 5%、RSS < 80MB；三种检测器召回率/误报率表格齐备。

### M5 · 12/22–12/23 交付
`docs/design.md` `docs/test.md` `docs/lab.md` + 3 分钟视频 + 12/23 首版提交。

---

## 10. 编码规范

- 全量类型标注；数据结构用 `@dataclass(frozen=True)`；配置集中在 `config.py`
- 禁止模块级可变全局状态；依赖通过参数注入，便于单测
- 日志统一 `logging`，格式 `%(asctime)s %(levelname)s %(name)s %(message)s`，禁止裸 `print`（CLI 输出层除外）
- 所有异常：采集失败必须降级并记录，**不允许因为一个进程读不到就整体崩溃**
- 单测覆盖 `collector/procfs.py` 的解析函数（构造假 `/proc` 文本，不要真读系统）
- commit 格式：`feat(collector): 增加 schedstat 解析` / `fix(detector): CUSUM 冷启动误报`
- 每个里程碑至少 20 次 commit，**开发过程是评分项**

### Makefile 必须有

```make
run:      python -m oscope run
top:      python -m oscope top
doctor:   python -m oscope doctor
test:     pytest -q
lint:     python -m compileall -q oscope
bench:    python scripts/bench_overhead.py && python scripts/bench_detectors.py
check:    lint test
```

---

## 11. 给 AI 代理的工作方式

1. **一次只做一个里程碑。** 回复开头声明"本轮做 M1 的 collector/procfs.py"，不要顺手重构别处
2. **先接口后实现。** 写函数前先写出签名、docstring、单测用例，再填实现
3. **不确定的内核字段先探测再写。** 写 3 行脚本读一次真实 `/proc`，把输出贴进注释，不要凭记忆写字段名
4. **每轮结束给可执行验证命令**，让人类一条命令就能确认这轮做了什么
5. **遇到环境差异（内核版本 / 权限 / cgroup v1）→ 走降级路径，不要阻塞，不要要求提权**
6. **文档与代码同步更新**：改了采集字段就同步 `docs/design.md` 的表格
7. **不要主动 git push**，人类提交；但每轮结束提醒"该 commit 了"
8. **回答用中文**，代码注释与文档也用中文（比赛材料是中文）

---

## 12. 已知坑（踩之前先看）

| 坑 | 对策 |
|---|---|
| cgroup v1/v2 路径不同 | 启动时检测 `/sys/fs/cgroup/cgroup.controllers` 存在即 v2，只支持 v2 并明确告知 |
| `schedstat` 不存在 | `CONFIG_SCHEDSTATS` 可能关；`doctor` 里检出，降级到 utime/stime + `state` 判断 |
| `/proc/PID/io` 读不到 | 他人进程需 ptrace 权限；EACCES 时跳过该进程并计数，不报错 |
| `comm` 含空格或括号 | 用第一个 `(` 到最后一个 `)` 截取，别用 `split()` |
| fork 炸弹打爆机器 | 必须 `pids.max`，且用可控递归 fork，禁止 `:(){ :\|:& };:` |
| PSI 缺失 | 5.10 以下内核可能没有；缺失时只用 `MemAvailable` 趋势，并在面板标注"PSI 不可用" |
| ECharts 现场无网 | 必须 `web/echarts.min.js` 本地文件，禁用 CDN |
| 采样本身太重 | 500 进程 × 1s 全字段扫描会吃掉 10% CPU，必须轮转采集 |
| 时间跳变 | 用 `monotonic` 算差分，`wall` 只用于展示 |
| 面板数字与 CLI 不一致 | 指标定义只有第 4.2 节一处，任何地方都调同一个函数 |

---

## 13. 禁止清单

- ❌ 不做 CRUD、不做登录鉴权、不做多租户、不做权限系统
- ❌ 不引入消息队列、容器编排、微服务拆分
- ❌ 不追求"支持所有发行版"，只保证 openEuler 24.03 + Ubuntu 22.04
- ❌ 不用孤立森林下根因结论（只做"可疑"辅助）
- ❌ 不在 12/20 之后加任何新功能
- ❌ 不写没有 evidence 的告警
- ❌ 不把"跑得起来"当交付标准，必须"演得出来"

---

## 14. 答辩四句话（写代码时心里有这四句）

1. **为什么读 `/proc` 而不是装 agent**：零侵入、零依赖，所有数据来自内核暴露的稳定接口
2. **为什么用 `run_delay` 判 CPU 争抢**：`run_delay / wall` 把"程序慢"和"CPU 被抢"分开，这是阈值告警做不到的
3. **为什么用 CUSUM 而不是孤立森林**：内存泄漏是趋势问题，不是点异常；CUSUM 对单调漂移敏感，iForest 反而不擅长
4. **为什么每条结论都带证据**：可复核的结论才是工程结论，否则只是猜测

---

*本文由人类与 AI 共同维护。修改本文需在 commit message 里说明原因。*
