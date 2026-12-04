# OScope 系统架构与核心机制设计

## 1. 问题背景与设计目标

在 Linux 服务器运维与操作系统课程实验中，传统观测工具普遍存在三类结构性断层：

1. **指标与根因脱节**：`top`、`htop`、Prometheus + Grafana 等工具提供丰富的时序曲线，但当系统变慢时，仍需人工逐个排查“是 CPU 算力不足还是被抢占（`run_delay`）”、“是内存真泄漏（`Anonymous`）还是页面缓存正常增长（`Cached`）”、“是进程本身慢还是块设备 I/O 阻塞（`D` 态 + PSI）”。
2. **传统静态阈值告警脆弱**：固定阈值对缓慢增长（如每分钟几 MiB 的内存泄漏）响应极慢，且面对瞬时单点毛刺会产生大量误报，更无法解释异常的内核成因。
3. **重部署、缺教学闭环**：多数可观测栈依赖外部时序库、消息队列或 root 特权代理，难以在普通用户环境零配置运行，也缺乏安全可控的操作系统故障复现实验。

**OScope 的核心目标**：面向 **openEuler 24.03 LTS**（同时兼容 Ubuntu 22.04），以纯 Python、零外部中间件的方式直接解析 Linux 内核稳定文本接口，实现 **“采集 → 双层检测 → 证据链归因 → 现场复核 → 受控教学复现”** 的端到端闭环。

### 核心设计原则

- **证据强制契约（Evidence-First）**：`Alarm.__post_init__` 在数据模型层强校验 `evidence` 非空；每一条证据必须对应真实读取到的内核文件路径、字段名、观测值、单位与采样窗口，禁止无据猜测。
- **零侵入与最小权限**：只读 `/proc` 与 `/sys/fs/cgroup`，普通用户即可运行完整采集与分析；缺失内核特性（如未开启 PSI 或 `CONFIG_SCHEDSTATS`）自动走降级路径并显式标注，不崩溃、不强求提权。
- **可复核与可回放**：实时采集与 JSONL 离线回放复用**同一套** `Engine` 规则与 `Store` 流水线，确保实时分析与离线复盘结果完全一致。

---

## 2. 系统总体架构

```mermaid
flowchart TB
    subgraph Kernel["Linux 内核暴露接口（只读）"]
        K1["/proc/stat, meminfo, loadavg"]
        K2["/proc/pressure/{cpu,memory,io}"]
        K3["/proc/PID/{stat,status,schedstat,smaps_rollup,io,fd,cmdline}"]
        K4["/sys/fs/cgroup (cgroup v2)"]
    end

    subgraph Core["OScope 核心流水线（单进程多线程）"]
        C["collector\nSampler 轮转采集 + 内核线程跳过\nPID+starttime 唯一身份识别"]
        E["detector\n统计层: EWMA+MAD / Winsorized CUSUM\n规则层: 5 条独立纯函数规则"]
        A["attributor\n强制证据链 + 进程快照\n现场复核命令 + Markdown 报告"]
        S["store\nSQLite WAL 长连接 (NORMAL)\n原始样本 / 分钟归档 / 统计信号"]
        R["runtime\n统一实时采集与 JSONL 离线回放"]
    end

    subgraph Edge["交互与教学层"]
        API["FastAPI 本机 HTTP API\nHost/Origin/CSP 安全护栏"]
        WEB["离线 Web 面板\n原生 JS + 本地 ECharts 5.6.0"]
        CLI["CLI: doctor / top / run / lab / replay"]
        LAB["labs: 5 个 systemd scope 隔离实验"]
    end

    K1 & K2 & K3 & K4 --> C
    C --> R
    R --> E --> A
    A --> S
    R --> S
    S --> API --> WEB
    CLI --> R
    CLI --> API
    LAB -. "cgroup v2 隔离负载" .-> Kernel
    LAB <--> R
```

### 模块职责与解耦边界

| 层级 | 模块路径 | 核心职责 |
| --- | --- | --- |
| 采集层 | `oscope/collector/` | 解析 procfs、PSI、cgroup v2；维护 `monotonic` 差分、5 轮 PID 轮转详采、内核线程过滤、启动期能力探测 |
| 存储层 | `oscope/store/` | 维护 SQLite WAL 长连接与线程锁；逐轮批量事务写入系统样本、进程样本、告警与统计信号；后台按完整分钟归档并清理 7 天前历史 |
| 检测层 | `oscope/detector/` | 统计预检（EWMA + MAD、Winsorized CUSUM）与 5 条独立纯函数归因规则；负责冲突仲裁与 60 秒冷却去重 |
| 归因层 | `oscope/attributor/` | 构造不可变 `Evidence`/`Alarm` 契约、生成可执行 `/proc` 复核命令、抓取进程快照（`cmdline`、线程/Swap、祖先链、cgroup 指标）与实验报告 |
| 运行时 | `oscope/runtime.py` | 统一衔接 live 采集线程与 replay 离线回放；提供线程安全的最新进程视图、关键字筛选与单进程下钻快照 |
| 接口与面板 | `oscope/api/`, `web/` | 仅绑定 `127.0.0.1` 的 FastAPI 接口与纯原生 JS + 离线 ECharts 面板，严格防 XSS/CSRF |
| 教学实验 | `oscope/labs/` | 通过 `systemd-run --user --scope` 创建独立 cgroup v2 子组，运行前双层核验上限，硬超时清理并生成报告 |

### 并发与线程安全模型

- **双线程简洁模型**：Uvicorn 主事件循环负责 HTTP 服务与静态面板；独立后台守护线程 `oscope-sampler` 按 `interval` 执行 `observe → sample → ingest → record`。
- **锁边界清晰**：
  - `Runtime.lock`（`threading.Lock`）仅保护内存态最新批次指针（`batch`, `latest_fd`, `latest_details`, `ingest_ms`, `signals`），临界区纯内存拷贝，不持锁做 I/O；
  - `Store._lock`（`threading.RLock`）串行化复用的 SQLite WAL 长连接读写事务，杜绝多线程争用或 `database is locked`；
  - `Labs.lock`（`threading.RLock`）保证同一时刻至多运行一个隔离教学实验，避免多个负载互相干扰观测结论。

---

## 3. Linux 内核采集子系统机理

### 3.1 采集点与指标公式

全部指标定义集中在 `oscope/collector/`，CLI（`top`）、API 与 Web 面板共用同一计算函数，保证口径唯一：

| 内核路径 | 解析字段与计算公式 | 频率 | 缺失/无权限降级策略 |
| --- | --- | --- | --- |
| `/proc/stat` | 首行 `cpu` 前 8 列（`user..softirq`，**刻意排除 `guest`/`guest_nice`**，因内核已将其计入 `user`/`nice`，防止双算）；`cpu_pct = 100 × (Δtotal - Δidle - Δiowait) / Δtotal` | 1s | 首轮或计数回退返回 `None` |
| `/proc/meminfo` | `MemTotal`、`MemAvailable`、`Cached`、`SwapTotal`（KiB） | 1s | 字段缺失保留 `None` |
| `/proc/loadavg` | 1、5、15 分钟平均负载，校验有限非负 | 1s | 解析失败返回 `None` |
| `/proc/pressure/{cpu,memory,io}` | 解析 `some`/`full` 行的 `avg10`、`avg60`、`avg300`、`total`；校验 `[0, 100]` | 1s | 内核未开 `CONFIG_PSI` 时面板标注降级，依赖 PSI 的规则安全跳过 |
| `/proc/PID/stat` | 以**首个 `(` 到最后一个 `)`** 截取 `comm`（免疫进程名含空格、括号、换行）；提取 `state`、`ppid`、`utime+stime`、`starttime` 及**第 24 列 `rss` 页数**直接换算 KiB（免读 `/proc/PID/status`） | 1s | 进程退出（`ENOENT`）静默跳过 |
| `/proc/PID/status` | 仅在按需快照/下钻或精简测试样本回退时解析 `VmRSS`、`Threads`、`VmSwap` | 按需 | 内核线程无 `VmRSS` 返回 `None` |
| `/proc/PID/schedstat` | ① `on_cpu_ns` ② `run_delay_ns` ③ `slices`；`cpu_pct = Δon_cpu_ns / Δwall_ns × 100`，`run_delay_pct = Δrun_delay_ns / Δwall_ns × 100` | 1s | `CONFIG_SCHEDSTATS` 关闭或全零时，CPU 退化为 `Δ(utime+stime)/HZ`，`run_delay` 置空 |
| `/proc/PID/smaps_rollup` | `Anonymous`、`Pss`、`Rss`、`Shared_Clean`（KiB）；衡量进程私有匿名堆内存的核心依据 | 5s 轮转 | 权限不足（`EACCES`）保留 `None` |
| `/proc/PID/io` | `read_bytes`、`write_bytes`（累计字节，规则层按窗口差分） | 5s 轮转 | 受 `ptrace_scope` 限制读取他人进程失败时跳过不报错 |
| `/proc/PID/fd` | 扫描目录项总数并 `readlink`，按 `socket:`、`pipe:`、`anon_inode:`、普通文件 `regular` 分类 | 5s 轮转 | 单个链接失效归入 `unknown`，目录不可读返回 `None` |
| `/proc/PID/cmdline` | 快照/下钻时按 `\x00` 拆分、过滤控制字符并截断至 240 字符 | 按需 | 不可读或内核线程返回 `None` |
| `/sys/fs/cgroup` | 启动读 `cgroup.controllers` 识别 cgroup v2；快照读 `pids.{max,current,events}`、`memory.{current,peak,events}`、`cpu.stat`、`io.stat` | 启动/快照 | cgroup v1 或控制器未委派时 `doctor` 与面板显式提示 |

### 3.2 关键内核工程细节

1. **PID 复用防护（Identity = `(pid, start_ticks)`）**：Linux PID 在高并发短命进程场景下可能快速回绕复用。OScope 所有差分计算、历史窗口缓存、详采读取校验（`read_details` 复读 `stat` 核对 `start_ticks`）与告警去重键均绑定 `(pid, start_ticks)` 二元组，彻底杜绝将旧进程数据错算到新进程身上。
2. **CFS 调度等待（`run_delay`）区分“算力瓶颈”与“CPU 争抢”**：传统 `cpu_pct` 只能看出进程用了多少 CPU，却无法解释“为什么 CPU 只有 20% 但接口很慢”。Linux CFS 调度器在 `/proc/PID/schedstat` 第 2 列记录了任务处于 `TASK_RUNNING` 就绪队列等待分配 CPU 的累计纳秒数 `run_delay`。当 `run_delay / wall > 30%` 而 `on_cpu / wall < 50%` 时，可确定任务并非算力打满，而是在就绪队列中被同机高优任务或 cgroup CPUQuota 严重抢占。
3. **采集开销控制策略**：
   - **PID 模 5 轮转详采**：每轮仅对 `pid % 5 == round % 5` 的进程读昂贵的 `smaps_rollup`/`io`/`fd`，活动实验目标进程则进入 `priority` 集合每轮详采；
   - **内核线程过滤**：`is_kernel_thread` 识别 `rss_kib is None and (pid == 2 or ppid == 2)`（`kthreadd` 及其派生内核线程，通常占系统进程总数 40%~60%），直接跳过无意义的用户态 `smaps_rollup`/`io`/`fd` 系统调用；
   - **大进程数自适应降频**：进程数超过 2,000 时自动将采样周期拉长至 5 秒，单轮超过 200 ms 记录告警日志。

---

## 4. 双层异常检测与证据归因模型

OScope 未采用孤立森林等黑盒模型直接输出根因结论，而是采用 **“统计异常预检（灵敏提示） + 确定性证据规则（精准归因）”** 的双层解耦架构。

### 4.1 统计预检层：EWMA + MAD 与 Winsorized CUSUM

对系统级核心指标（`cpu_pct`、`psi_cpu10`、`psi_mem10`、`psi_io10`）并行运行两种互补的在线统计算法，并将触发信号持久化至 SQLite `signal` 表，在前端趋势图中以 `markPoint` 实时标出：

1. **EWMA + 稳健 MAD z-score（专抓突跳/阶跃）**：
   - 维护长度 $W=45$ 的稳态基线滑动窗，用中位数 $m = \text{median}(x)$ 与一致性修正中位绝对偏差：
     $$\hat{\sigma}_{\text{MAD}} = \max\!\big(\sigma_{\min},\ 1.4826 \cdot \text{median}(|x_i - m|)\big)$$
   - 相比标准差，MAD 的崩溃点高达 50%，不受历史野点污染。
   - 计算相对 EWMA 水平 $L_t = \alpha x_t + (1-\alpha)L_{t-1}$（$\alpha=0.3$）的稳健偏离 $z_t = (x_t - L_{t-1}) / \hat{\sigma}_{\text{MAD}}$；仅当 $|z_t| > 4$ 且**同方向连续 3 个点**时触发，天然免疫孤立单点毛刺（误报率实测为 0%）。

2. **Winsorized 限幅双侧 CUSUM（专抓缓慢漂移，兼顾抗毛刺）**：
   - 经典 CUSUM 对慢漂灵敏，但存在著名缺陷：单个极大野点（如 $10\sigma$ 毛刺）可直接令 $z_t - k > h$ 单次击穿累加器，导致毛刺场景误报飙升。
   - 依据 Hawkins 稳健控制图理论，OScope 引入**单步残差限幅（Winsorizing）**：
     $$\tilde{z}_t = \text{clip}\!\left(\frac{x_t - m_0}{\hat{\sigma}_0},\ -c,\ +c\right), \quad c = 3.0$$
     $$S_t^+ = \max(0,\ S_{t-1}^+ + \tilde{z}_t - k), \quad S_t^- = \max(0,\ S_{t-1}^- - \tilde{z}_t - k)$$
   - 默认参数 $W=45,\ k=0.75,\ h=6.0,\ c=3.0$：
     - 单个毛刺至多贡献 $3.0 - 0.75 = 2.25 < 6.0$，绝不会单点误报并在 2~3 秒内衰减归零；
     - 持续慢漂每步残差均在 $[0.5\sigma, 3\sigma]$ 内，累加灵敏度完全不受损，在同分母（`9,500` 负样本点）实测中较经典无界 CUSUM 将毛刺误报率降低 **95.4%**（`413 → 19`）、正常序列误报率降低 **87.6%**（`129 → 16`）。

### 4.2 证据归因层：五条独立纯函数规则

每条规则均实现为无副作用纯函数 `check(samples, ctx) -> Alarm | None`，全部阈值集中在 `oscope/config.py`，规则间互不调用：

| 规则类型 | 严重度 / 置信度 | 形式化判据 | 核心内核证据 | 现场复核命令 |
| --- | --- | --- | --- | --- |
| `memory_leak` | `warning` / 0.85 | 窗口 ≥ 10 min（教学隔离窗 25s）；Theil-Sen 非参数斜率 > 1 MiB/min；净增斜率 > 1 MiB/min；**稳健抗 GC 锯齿**：最大回撤 ≤ 净增 15% 且非减步占比 ≥ 60%；生产窗排除同期系统 `Cached` 大幅上涨（$> 0.5\times$ 净增） | `/proc/PID/smaps_rollup` (`Anonymous` 起点/终点/斜率) + `/proc/meminfo` (`Cached`) | `grep -E '^(Rss\|Pss\|Anonymous):' /proc/PID/smaps_rollup` |
| `fd_leak` | `warning` / 0.82 | 窗口 ≥ 60s（教学窗 15s）；FD 总数 Theil-Sen 斜率 > 1/min；主导类型（`socket`/`pipe`/`regular`/`anon_inode` 四选一）占比 > 70% | `/proc/PID/fd` (`entry_count` + 主导类型计数与斜率) | `ls -l /proc/PID/fd \| head -n 30` |
| `io_wait` | `warning` / 0.78 | 系统或组内 `io.pressure` `some.avg10 > 20%`，且满足其一：① 短窗（15s）内 `state=D` 占比 > 50%（至少 3 次采样）；② `run_delay < 10%` 且 `write_bytes` 速率 ≥ 4 MiB/s | `io.pressure` (`some.avg10`) + `stat` (`state=D` 占比) 或 `io` (`write_bytes`) + `schedstat` | `cat /proc/pressure/io /proc/PID/io` |
| `cpu_starvation` | `warning` / 0.85 | CPU 来源为 `schedstat`；短窗至少 3 个有效点；最新点及短窗内 ≥ 60% 采样点同时满足 `run_delay_pct > 30%` 且 `cpu_pct < 50%`（过滤单秒毛刺） | `/proc/PID/schedstat` (`Δrun_delay_ns/Δwall_ns` 与 `Δon_cpu_ns/Δwall_ns`) | `cat /proc/PID/schedstat` |
| `mem_pressure` | `critical` / 0.90 | 全局 `memory` PSI `some.avg10 > 30%` 且 15s 内 `MemAvailable` 下降 ≥ 1 MiB；**自动关联当前 Top 3 高 RSS 进程** | `/proc/pressure/memory` + `/proc/meminfo` (`MemAvailable`) + Top 3 `/proc/PID/status` (`VmRSS`) | `cat /proc/pressure/memory && grep -E 'MemAvailable\|Cached\|SwapFree' /proc/meminfo` |

此外，教学实验 `fork_bomb` 在隔离 cgroup 内直接监测 `pids.events` 的 `max` 触发增量，产出 `pids_limit`（置信度 0.99）诊断。

### 4.3 冲突仲裁、去重与内存回收

- **同轮仲裁**：同一进程在同一采样周期若触发多条规则，按 `(severity_weight, confidence)` 排序仅上报最高优先级根因（`critical > warning`）。
- **冷却去重**：以 `((pid, start_ticks), alarm_type)` 为键执行 60 秒冷却，防止刷屏；同时在 `Engine` 退出清理阶段及时回收已退出进程的 `history` 与 `details` 队列，保证长期运行内存稳定。

---

## 5. SQLite WAL 持久化与双时钟设计

### 5.1 双时钟防跳变机制

NTP 校时或手动修改系统时间会导致 `time.time()` 跳变甚至倒流。OScope 严格区分两种时钟：
- **单调时钟 `ts = time.monotonic()`**：用于所有增量差分（CPU%、写入速率、斜率）、时间窗截取与本会话样本排序，并配合 `session = uuid4().hex` 隔离进程重启后的单调起点；
- **墙钟 `wall = time.time()`**：仅用于界面时间显示、跨会话数据留存判断与 7 天历史清理。

### 5.2 高性能长连接 WAL 与分钟级降采样

- **长连接复用 + WAL 参数调优**：`Store` 持有一个经 `RLock` 保护的 SQLite 长连接，启用 `PRAGMA journal_mode=WAL`、`PRAGMA synchronous=NORMAL`、`PRAGMA temp_store=MEMORY`、`PRAGMA cache_size=-4000`。在 400 进程规模下，单轮批量事务写入（`sample` + 400 行 `proc_sample` + `alarm` + `signal`）平均耗时仅 **1.37 ms**。
- **范围索引归档**：每 60 秒触发一次维护，按 `(session, ts)` 索引直接将超过 30 分钟的完整分钟原始 `proc_sample` 聚合并写入 `proc_minute`（保留观测数、平均 CPU/等待、峰值 RSS/Anonymous/FD），随即按范围删除明细行，避免全表相关子查询卡顿；所有表自动滚动清理 7 天前历史。
- **存储空间估算**：以 200 进程 × 1s 采样估算，热明细（30 分钟 ≈ 36 万行）约占 35~45 MiB；7 天分钟归档（约 200 万行）约占 150~200 MiB，单机磁盘占用完全可控。

---

## 6. 安全边界与最小权限降级

### 6.1 降级能力矩阵

| 环境差异 / 缺失条件 | OScope 行为 |
| --- | --- |
| 普通非 root 用户 | 完整运行系统采样、自身进程全部字段与多数公开 procfs；不可读他人 `/proc/PID/io` 或 `fd` 时返回 `None`，不报错 |
| 内核未开启 `CONFIG_PSI` | `doctor` 与面板顶部徽章标注「PSI 不可用」；趋势图其余曲线照常绘制，依赖 PSI 的规则安全跳过 |
| 内核关闭 `CONFIG_SCHEDSTATS` | 进程 CPU 自动回退至 `/proc/PID/stat` 的 `utime+stime` ticks；`run_delay` 标 `—`，禁用 `cpu_starvation` 防止误判 |
| cgroup v1 或缺少用户会话委派 | 实时监测完全正常；实验启动前由 `worker()` 核验并安全拒绝（返回明确缺失控制器说明），绝不在无限制下运行负载 |

### 6.2 本地 Web 与隔离实验安全护栏

1. **防 DNS Rebinding / CSRF / XSS**：HTTP 服务仅监听 `127.0.0.1`；中间件强制校验 `Host ∈ {127.0.0.1, localhost, ::1}`；`POST /api/labs/*/start` 校验浏览器 `Origin` 必须同源；全响应附加严格 `Content-Security-Policy`（禁止内联脚本与外域加载）与 `X-Content-Type-Options: nosniff`；前端 100% 使用 `document.createElement` + `textContent` 渲染，零 `innerHTML`。
2. **目录穿越防护**：`snapshot.py` 拼接 cgroup 路径后使用 `Path.resolve().is_relative_to(cgroup.resolve())` 强制防逃逸。
3. **实验双层核验与硬清理**：每个教学实验由 `systemd-run --user --scope` 启动并设置 `MemoryMax=160M`、`TasksMax=6`、`CPUQuota=50%`、`RuntimeMaxSec`（`io_jitter` 另加 `IOWriteBandwidthMax=2 MiB/s`）；子进程入口 `worker()` **在分配任何内存、进程或写入磁盘前**，主动回读自身 `/proc/self/cgroup` 对应目录下的 `pids.max`/`memory.max`/`cpu.max`/`io.max` 逐项验证，任一未生效立即退出；宿主机服务侧另有硬超时与 `systemctl --user stop` + `SIGKILL` 进程组兜底清理。

---

## 7. 关键技术决策与权衡（ADR）

| 决策点 | 选定方案 | 放弃方案及原因 |
| --- | --- | --- |
| 采集方式 | 直接解析 `/proc` + `cgroup v2` 文本 | eBPF 需 root/`CAP_BPF` 且强绑定内核 BTF/头文件，不利于非特权教学机开箱即用 |
| 存储引擎 | 嵌入式 SQLite WAL 长连接 | InfluxDB / Prometheus 违反零运维中间件约束，增加部署与内存开销 |
| 泄漏斜率算法 | Theil-Sen 中位数斜率 + 回撤容忍 | 最小二乘（OLS）对单个离群值过于敏感；孤立森林不擅长单调趋势且缺乏可解释性 |
| 慢漂检测 | Winsorized 限幅 CUSUM | 经典无界 CUSUM 易被孤立单点毛刺直接击穿累加器，导致较高误报率 |
| 前端方案 | 原生 ES6 + 离线 ECharts 5.6.0 | React/Vue 需 Node 构建链，现场无网易出依赖故障；离线静态文件打包即走 |

### 7.1 同赛道技术路线定位与适用边界

相比基于 eBPF 的高特权观测/调优工具（如面向安全事件时间线的 **Aegis**、面向内核观测与 A-Tune 调优的 **DeepLens**），OScope 明确聚焦于**非特权性能归因、原始数值可手算复核与操作系统课程教学**：

| 对比维度 | eBPF 路线（Aegis / DeepLens 类） | OScope（procfs / PSI / cgroup v2 轮询归因） |
| --- | --- | --- |
| 权限与部署 | 通常需要 `root` / `sudo` 与内核 BTF / systemd 守护进程 | 普通非 root 用户即可运行核心观测与排障；隔离实验仅依赖用户级 systemd 委派 |
| 擅长场景 | 捕捉微秒级瞬态系统调用、安全事件与细粒度内核事件流 | 定位**持续性资源瓶颈**（CPU 争抢、内存/FD 缓漂泄漏、I/O 队列阻塞），并区分“真高计算”与“等 CPU” |
| 结论透明度 | 偏重事件时间线、大模型生成或自动调优策略 | **固定内核字段 + 同一采样窗原始读数 + 现场 `/proc` 复核命令**，任何人都可用计算器手工复算 |
| 明确边界 | 依赖内核版本与特权配置 | **轮询存在盲区**：短于采样周期（默认 1s）的瞬态抖动可能从两次采样之间溜掉；**证据或内核接口不足时明确降级并跳过归因，绝不输出无据猜测** |

---

## 8. API 契约总览

统一响应：`{"ok": true, "data": ...}`，错误：`{"ok": false, "error": "..."}`（配标准 HTTP 状态码）。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/` | 离线单页监控与诊断面板 |
| `GET` | `/api/health` | 运行模式、采样状态、单轮采集/检入耗时、自身 CPU/RSS、内核能力矩阵与近期统计信号 |
| `GET` | `/api/overview` | 近 5 分钟系统级时间序列（CPU、可用内存、缓存、负载、三类 PSI） |
| `GET` | `/api/signals` | 近 5 分钟持久化 EWMA/CUSUM 统计异常信号序列（供图表标点联动） |
| `GET` | `/api/processes?sort=cpu&limit=20&q=` | 进程排行榜（支持 `cpu`/`rss`/`delay`/`fd` 排序及 PID/名称搜索过滤） |
| `GET` | `/api/processes/{pid}` | 单进程实时内核下钻剖析（命令行、smaps_rollup、IO、FD 分类、祖先链、cgroup） |
| `GET` | `/api/alarms?limit=50` | 根因诊断告警列表（含证据链、复核命令与进程快照） |
| `GET` | `/api/alarms/{id}` | 单条告警详情 |
| `GET` | `/api/labs?limit=10` | 近期教学实验运行历史列表 |
| `POST` | `/api/labs/{name}/start` | 启动隔离教学实验（`mem_leak` / `fork_bomb` / `io_jitter` / `fd_leak` / `cpu_starvation`） |
| `GET` | `/api/labs/{id}` | 查询指定实验状态与自动生成的 Markdown 报告 |
| `GET` | `/api/export` | 一键打包导出完整 Markdown 诊断快照（环境能力、5 分钟摘要、全部证据链、统计信号与 Top 进程） |

---

## 9. AI 辅助工具使用说明

依据《2026 全国大学生计算机系统能力大赛操作系统设计赛华东区域赛章程》第八条，本队就开发过程中 AI 辅助工具的使用情况作如下透明声明：

- **使用工具与模型**：开发过程中辅以本地终端 AI 编码代理（Antigravity CLI）及 Gemini 系列大语言模型作为效率辅助工具。
- **团队主导与 AI 辅助边界**：
  - **参赛队员主导**：项目选题立项、核心架构与技术约束制定、Linux 内核指标（procfs/PSI/schedstat/cgroup v2）口径与安全红线确认、openEuler 24.03 LTS KVM 实机环境搭建与控制器委派、五项教学实验实测与故障排障、全量代码审查与最终定稿均由参赛队员主导完成；
  - **AI 辅助成果**：仅在局部样板代码补全、重构优化建议（如 `stat` 第 24 列直算 RSS、Winsorized 限幅 CUSUM、SQLite WAL 长连接）、单元测试用例扩充、前端交互细节完善与文档润色方面提供辅助，所有产出均经队员实机复核与 40 项自动化测试验证。
- **交互与开发记录**：完整阶段交互摘要与人工纠偏记录见 [AI 辅助使用声明与交互记录](ai-usage.md)，完整演进过程留存于仓库 git commit 历史。

## 10. 第三方组件来源与开源许可

- **初始基线与演进历史**：仓库完整保留自 M1 初始采集器（`procfs` 解析、`doctor`、`top` 及基础单测）以来的全部真实 commit 演进记录。
- **第三方开源组件与授权**：
  - Apache ECharts 5.6.0（离线前端绘图，Apache-2.0 协议，随分发包附完整 [ECHARTS-LICENSE.txt](../web/ECHARTS-LICENSE.txt) 与 [ECHARTS-NOTICE.txt](../web/ECHARTS-NOTICE.txt)，来源：[apache/echarts@5.6.0](https://github.com/apache/echarts/tree/5.6.0)）；
  - FastAPI（MIT）、Uvicorn（BSD-3-Clause）作为运行期安装依赖获取，未将上游源码复制进本仓库。
- **参考内核文档**：[procfs](https://docs.kernel.org/filesystems/proc.html) · [schedstat](https://docs.kernel.org/scheduler/sched-stats.html) · [PSI](https://docs.kernel.org/accounting/psi.html) · [cgroup v2](https://docs.kernel.org/admin-guide/cgroup-v2.html) · [systemd.scope](https://www.freedesktop.org/software/systemd/man/latest/systemd.scope.html)。
- **本项目开源协议**：源代码采用 **Apache-2.0** 协议（见 [LICENSE](../LICENSE)），项目文档采用 **[CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/deed.zh-hans)** 协议。
