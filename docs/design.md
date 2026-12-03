# OScope 系统设计

OScope 服务于 Linux 的系统诊断与操作系统教学。用户从 CPU、可用内存和 PSI 的时间序列进入告警，再通过内核路径和字段核对相关进程、时间窗和观察结果。

## 架构

```mermaid
flowchart LR
    C["procfs / cgroup v2"] --> S["采样与进程差分"]
    S --> D["异常检测与归因"]
    D --> E["证据与进程快照"]
    S --> W["SQLite WAL"]
    E --> W
    W --> A["FastAPI 与离线面板"]
    L["受限教学实验"] --> C
    S --> R["JSONL 录制"]
    R --> D
```

| 组件 | 职责 |
| --- | --- |
| `collector` | 解析内核文本接口，保留缺测，按 PID 和 starttime 识别进程 |
| `store` | 批量事务写入，原始进程样本约 30 分钟后按完整分钟归档，历史保留 7 天 |
| `detector` | EWMA + MAD 与 CUSUM 提示异常，五条规则独立判断原因 |
| `attributor` | 生成带来源、单位、观测值与时间窗的证据，附进程祖先、FD 分类和 cgroup 快照 |
| `api` / `web` | 本机 HTTP、五分钟趋势、进程排行、告警和实验报告 |
| `labs` | systemd 用户 scope 隔离，验证资源上限，运行负载并保存报告 |

## 内核采样

| 来源 | 字段与计算 | 缺测处理 |
| --- | --- | --- |
| `/proc/stat` | 聚合 CPU 各列差分，空闲含 idle 和 iowait，排除已计入 user / nice 的 guest | 等待下一次有效差分 |
| `/proc/meminfo` | MemTotal、MemAvailable、Cached、SwapTotal，KiB | 保留空值 |
| `/proc/loadavg` | 1、5、15 分钟负载 | 保留空值 |
| `/proc/pressure/{cpu,memory,io}` | `some.avg10`，百分比。解析器同时支持 full、avg60、avg300 与 total | 对应诊断依赖的证据不足时跳过 |
| `/proc/PID/stat`、`status` | PID、comm、ppid、state、starttime、utime+stime、VmRSS | 进程消失或权限不足时跳过相关指标 |
| `/proc/PID/schedstat` | `Δon_cpu_ns / Δwall_ns × 100` 与 `Δrun_delay_ns / Δwall_ns × 100`，针对主线程 | CPU 回退为进程 stat ticks，等待比例缺测 |
| `/proc/PID/smaps_rollup` | Anonymous、Pss、Rss、Shared_Clean，KiB | 严格内存规则需要 Anonymous |
| `/proc/PID/io` | read_bytes、write_bytes，B，累计计数 | 保留空值 |
| `/proc/PID/fd` | 目录项数，按 socket、pipe、anon_inode 和文件引用归类 | 表格显示缺测，权限错误保留未知分类 |
| `/sys/fs/cgroup` | controllers、当前 cgroup；诊断快照读取 pids、memory、cpu 与 io 的可用项 | 能力自检说明，普通采样继续运行 |

差分使用 monotonic，wall 仅用于展示与跨会话保留。详采按 PID 轮转，默认每五轮一次。活动实验进程每轮详采。进程数超过 2,000 时采样周期至少 5 秒，单轮采集超过 200 ms 记录日志。可读范围受内核、PID 命名空间与 ptrace 规则影响。进程 CPU 按单逻辑核归一，tick 回退时多线程 CPU 可以超过 100%。

## 异常检测与归因

EWMA 与稳健 MAD 衡量稳态偏离，默认 α=0.3、连续 3 点。双侧 CUSUM 使用初始基线的稳健尺度，k=0.5σ、h=5σ。两类信号在系统趋势中提示进一步观察。证据告警由独立规则生成。

| 规则 | 判据 | 主要证据 |
| --- | --- | --- |
| 匿名页增长 | 常规至少 10 分钟、单调非减、Theil–Sen 斜率 > 1 MiB/min，过滤同期系统缓存大幅增长 | smaps_rollup.Anonymous，Cached 背景值 |
| FD 增长 | 至少 1 分钟，斜率 > 1/min，同类 socket 或 pipe > 70% | fd 目录项数与分类数 |
| I/O 等待 | PSI some.avg10 > 20，并有持续 D 态或低调度等待与较高写入速率 | PSI、状态采样或 write_bytes 差分 |
| CPU 争抢 | 可运行队列等待 > 30%，主线程实际运行 < 50% | schedstat 两列差分 |
| 系统内存压力 | 内存 PSI > 30 且可用内存下降 | memory/some.avg10、MemAvailable |

告警去重键由 PID、starttime 和类型组成，冷却 60 秒。进程同一轮按严重程度及配置的置信分择优展示。置信分用于规则排序。匿名页持续增长提示检查对象生命周期，是否存在泄漏需结合应用复核。限定身份的教学内存实验采用 25 秒窗，告警明确标为教学观察。进程数实验另记录 `pids.events.max` 的实际变化。

## 持久化与接口

服务按采样轮次提交 SQLite WAL 事务。会话 ID 隔离重启后的 monotonic 值。归档保留样本数、CPU 与等待平均值、RSS 与 FD 峰值。运行态内存维护短窗口与详采窗口，用于诊断，不需要每轮扫描 SQLite。

HTTP 绑定 `127.0.0.1`。成功形如 `{"ok": true, "data": ...}`，失败返回错误状态码和 `{"ok": false, "error": ...}`。接口包括 health、overview、processes、alarms 和 labs。面板通过安全的文本节点渲染进程名与证据内容。回放使用独立临时数据库，重新执行同一规则，并标记来源。

## 来源、许可与贡献

- 初始基线为本工作区已有的 M1 项目，包括 procfs 解析、doctor、top 与其原始单测。历史保留该基线和随后各阶段的实质性改动。
- 新增采样轮转、采集存储流水线、诊断规则、受限实验、离线面板、验收脚本及文档由 AI 辅助开发。队员可复核设计、代码和提交历史，并依据赛方要求披露。
- Apache ECharts 5.6.0 源自 npm 发布版，用于离线绘图。分发包包含 ECharts 的 LICENSE 与 NOTICE。FastAPI、Uvicorn 用于本机 API，作为安装依赖获取。 [ECharts 项目](https://github.com/apache/echarts/tree/5.6.0)
- 系统接口依据 Linux 内核手册，实验 scope 依据 systemd 文档。 [procfs](https://docs.kernel.org/filesystems/proc.html) · [schedstat](https://docs.kernel.org/scheduler/sched-stats.html) · [PSI](https://docs.kernel.org/accounting/psi.html) · [cgroup v2](https://docs.kernel.org/admin-guide/cgroup-v2.html) · [systemd.scope](https://www.freedesktop.org/software/systemd/man/latest/systemd.scope.html)
- 项目源代码采用 Apache-2.0，项目文档采用 CC BY-SA 4.0。 [文档许可](https://creativecommons.org/licenses/by-sa/4.0/deed.zh-hans)
