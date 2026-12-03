# 功能测试、性能剖析与对比分析报告

本报告记录 OScope 的自动化测试覆盖、系统资源开销与同类工具对比、400 进程分阶段耗时剖析、多场景统计检测器评测，以及在 **openEuler 24.03 LTS** 与 **Ubuntu 22.04** 真实内核上的实验验收结果。所有脚本与公开数据均可一键复现。

---

## 1. 可复现验收命令

```bash
python -m pip install '.[test,bench]'
make check PYTHON=python                              # 编译检查 + 39 项单元测试
python -m scripts.smoke_linux                         # 真实 procfs 实时采样烟测
python -m scripts.smoke_linux --labs --output results/labs  # 隔离实验闭环验收
make bench PYTHON=python                              # 开销基准 + 检测器对比基准
python -m scripts.bench_profile                       # 400 进程三阶段耗时剖析
```

---

## 2. 自动化测试覆盖矩阵

当前项目共包含 **39 项自动化单元测试**（分布于 `tests/test_collectors.py`、`tests/test_runtime.py`、`tests/test_detectors_and_labs.py`、`tests/test_store_and_engine.py`），在 Python 3.10–3.13 下通过率 **100%**：

| 测试维度 | 覆盖重点 | 关键边界与防护断言 |
| --- | --- | --- |
| **内核文本解析（13 项）** | `stat`、`status`、`schedstat`、`cmdline`、`pressure`、`cgroup`、`loadavg`、`is_kernel_thread` | `comm` 含空格与右括号、控制字符清洗截断、PID 复用（`start_ticks` 变化）、`schedstat` 退化 ticks、`guest` 不双算、内核线程识别、全接口缺失降级 |
| **统计检测与五条规则（11 项）** | `EWMA`、`Winsorized CUSUM`、`memory_leak`、`fd_leak`、`io_wait`、`cpu_starvation`、`mem_pressure` | 单点毛刺抗误报、GC 锯齿回撤（≤15% 检出 / >15% 拒绝）、Page Cache 过滤、四类 FD 泄漏、短窗过滤 CPU 毛刺、全局内存压力自动关联 Top-3 高 RSS 进程、空证据抛 `ValueError` |
| **引擎、存储与快照（7 项）** | `Engine` 仲裁与冷却、`Store` WAL 长连接与分钟归档、信号持久化、`snapshot`、`report` | 同轮多规则按 `(severity, confidence)` 择优、进程退出回收内存、多会话独立归档、服务重启恢复中断实验、cgroup 目录穿越拦截、报告数值人性化格式化 |
| **API、回放与实验（8 项）** | FastAPI 全端点、安全中间件、`demo/*.jsonl` 实录回放、实验参数校验与资源清理 | 非本机 `Host` 拒绝 403、CSP/nosniff 安全头、进程过滤与下钻 404/422、非法回放版本/非单调时间/重复 PID 拦截、真实公开实录回放 100% 产出证据、`fd_leak`/`mem_leak` 退出无句柄残留 |

GitHub Actions 持续集成记录见：[Actions 验收流水线](https://github.com/PaiJiang153/oscope/actions)。

---

## 3. 资源开销实测与同类工具对比

### 3.1 同机工具对比（Ubuntu 22.04，4 逻辑核，60.39 秒）

在相同主机与相同时间窗口内，使用 `scripts/bench_overhead.py` 同时测量 OScope、`prometheus-node-exporter`（约 1 次/秒抓取）与 `Netdata` 的平均单核 CPU 占用及进程树峰值 RSS：

| 工具 | 平均单核 CPU% | 峰值 RSS (MiB) | 系统时序采集 | 进程级证据链归因 | 内置隔离教学实验 | 原始数据 |
| --- | ---: | ---: | :---: | :---: | :---: | --- |
| **OScope** | **1.888%** | **49.672** | 本机 SQLite + 离线面板 | **5 条规则 + `/proc` 证据 + 复核命令** | **5 个 cgroup v2 实验** | [overhead-ubuntu.csv](measurements/overhead-ubuntu.csv) |
| node_exporter 1.3.1 | 4.339% | 21.219 | 仅暴露 `/metrics`，需外接 Prometheus | 无（需额外配置规则与导出器） | 无 | 同上 |
| Netdata 1.33.1 | 1.076% | 47.973 | 本地实时仪表板与告警 | 指标告警上下文（C 原生实现） | 无 | 同上 |

> **指标达标结论**：OScope 平均单核 CPU `1.888% < 5%` 门槛，峰值 RSS `49.672 MiB < 80 MiB` 门槛；以纯 Python 实现即实现低于 `node_exporter` 一半以上的 CPU 占用，并原生提供进程级根因证据链与教学实验闭环。

### 3.2 性能优化与 400 进程分阶段耗时剖析

针对“高进程数下 procfs 遍历与 SQLite 刷盘”两大核心瓶颈，v0.3.0 实施了四项底层优化：
1. **`/proc/PID/stat` 第 24 列直算 RSS**：免去每轮额外打开几百次几 KiB 大小的 `/proc/PID/status` 文件；
2. **内核线程与跨用户权限跳过**：跳过 `kthreadd` 派生的内核线程及非 root 模式下无权限访问的其他用户进程详采，消除大量必然 `EACCES` 的无效 syscall；
3. **SQLite WAL 长连接 + `synchronous=NORMAL`**：消除每轮开关连接与每次事务 `fsync` 延迟，并以 `(session, ts)` 索引范围归档替代慢速 `EXISTS` 相关子查询；
4. **纯字符串路径拼接与快速解析**：减少高频热路径中的 `Path` 对象构造开销。

**优化前后实机对比**：
- 在 **563 进程重载桌面机**（Ubuntu 22.04，Linux 6.8）实测：单轮采集耗时由 `118.2 ms` 降至 **`23.2–33.1 ms`（提速 4×）**，OScope 自身 CPU 由 `10.73%` 降至 **`2.11%–2.56%`**，稳稳压进 5% 红线；
- 在 **400 进程（200 用户进程 + 200 内核线程）** 规模下使用 `scripts/bench_profile.py` 连续剖析 30 轮（见 [profile-400procs.csv](measurements/profile-400procs.csv)）：

| 流水线阶段 | 平均耗时 (ms/轮) | 耗时占比 | 工程解读 |
| --- | ---: | ---: | --- |
| `collector_procfs`（procfs 采集与轮转详采） | **21.263 ms** | 91.1% | 瓶颈集中在 Linux VFS 文件打开系统调用，已通过 `stat` 直算 RSS + 5 轮轮转 + 内核线程跳过深度压缩 |
| `detector_rules`（EWMA + CUSUM + 5 条规则） | **0.692 ms** | 3.0% | 纯内存短窗评估，极低计算开销 |
| `store_sqlite_wal`（WAL 批量事务入库） | **1.378 ms** | 5.9% | 长连接 + `NORMAL` 同步下，每轮写入 400 行仅需 1.38 ms |
| **单轮总计** | **23.332 ms** | **100.0%** | 远低于 200 ms 警戒线，折算单核满载开销仅 **2.33%** |

### 3.3 openEuler 24.03 LTS KVM 硬件加速 vs TCG 软件模拟实测对比

在 **openEuler 24.03 LTS x86_64**（内核 `6.6.0-28.0.0.34.oe2403.x86_64`，4 vCPU）上，分别对比 KVM 硬件加速环境与早期无 KVM 的 QEMU TCG 软件模拟环境（60 秒 1 秒采样）：

| 运行环境 | 采样间隔 | 平均单核 CPU% | 峰值 RSS (MiB) | 是否达标（<5% / <80 MiB） | 原始数据 |
| --- | ---: | ---: | ---: | :---: | --- |
| **openEuler 24.03 LTS（KVM 硬件加速）** | **1.0s** | **1.940%** | **52.590** | **全面达标** | [overhead-openeuler-kvm.csv](measurements/overhead-openeuler-kvm.csv) |
| openEuler 24.03 LTS（早期 QEMU TCG 模拟） | 1.0s | 25.534% | 50.383 | TCG 翻译放大 syscall 约 13× | [overhead-openeuler-1s.csv](measurements/overhead-openeuler-1s.csv) |
| openEuler 24.03 LTS（早期 QEMU TCG 模拟） | 6.0s | 7.544% | 49.348 | TCG 翻译放大 | [overhead-openeuler-6s.csv](measurements/overhead-openeuler-6s.csv) |

> 上述对比与三阶段剖析相互印证：在开启 KVM 硬件虚拟化的真实 openEuler 24.03 LTS 环境下，OScope 默认 1 秒采样平均单核 CPU 仅 **1.94%**、峰值 RSS 仅 **52.59 MiB**，与 Ubuntu 实测（1.888%）高度一致，全面满足 < 5% CPU 与 < 80 MiB 内存硬指标。

---

## 4. 四场景 × 四检测器算法对比

使用固定随机种子（`seed=20261203`，每场景 `trials=100`，基线均值 10、标准差 0.45）运行 `scripts/bench_detectors.py`，对比四类检测器在四种典型运维工况下的表现：
- **阶跃（`step`）**：第 80 秒突增 `+4.0`（约 $+8.9\sigma$）；
- **缓慢漂移（`drift`）**：第 80 秒起每秒仅线性漂移 `+0.035`（模拟慢速内存/资源泄漏）；
- **孤立毛刺（`spike`）**：稳态中插入 3 个瞬时单点毛刺 `+4.5`（约 $+10\sigma$，检验抗噪声能力）；
- **正常波动（`normal`）**：纯稳态高斯序列，评估日常误报率。

完整数据见 [detectors.csv](measurements/detectors.csv)：

| 检测器 | 阶跃召回 / 中位延迟 | 缓漂召回 / 中位延迟 | 毛刺误报次数 / 误报率 | 正常误报次数 / 误报率 | 能否给根因 |
| --- | :---: | :---: | :---: | :---: | :---: |
| 传统固定阈值 (`>12.0`) | 100% / 0.0s | 100% / **40.5s** | **300 次** / 3.1579% | 0 次 / 0.0000% | 否 |
| `EWMA + MAD` | 100% / 2.0s | **0%** / — | **0 次** / **0.0000%** | **0 次** / **0.0000%** | 否 |
| 优化前经典 `CUSUM`（v0.2） | 100% / 0.0s | 100% / 14.0s | 307 次 / 3.2316% | 139 次 / 1.2636% | 否 |
| **Winsorized 限幅 `CUSUM`（v0.3）** | **100%** / 2.0s | **100%** / **18.0s** | **19 次** / **0.2000%** | **16 次** / **0.1684%** | 否（提示信号） |
| **OScope 双层架构（统计 + 5 规则）** | **100%** / 2.0s | **100%** / **18.0s** | 统计层低噪 + 规则层窗口复核 | 极低误报 | **是（强制证据链）** |

### 核心结论分析

1. **为什么不能只用固定阈值**：对缓慢漂移极度迟钝（40.5s 才触达静态线，且实际业务基线动态变化根本难以预设阈值），遇到单点毛刺则 100% 炸出 300 次误报。
2. **为什么不能只用 EWMA**：EWMA 在稳态与毛刺下达到完美的 0% 误报，但因为平滑水平 $L_t$ 会跟着缓慢漂移同步上移，导致缓漂召回率为 **0%**。
3. **Winsorized 限幅 CUSUM 的显著增益**：将单步标准化残差限幅至 $\pm 3.0\sigma$ 并扩展基线窗至 45 点后，孤立毛刺误报从 **307 次骤降至 19 次（降低 93.8%）**，正常序列误报从 **139 次降至 16 次（降低 86.7%）**，同时保持缓漂 **100% 召回**且比固定阈值快 **2.25 倍**！
4. **统计层 + 规则层协同**：统计层第一时间在曲线上标出异常信号，规则层结合真实内核路径（`smaps_rollup`、`schedstat`、`PSI`、`fd`）做确定性根因定性，彻底解决“只告警不解释原因”的行业痛点。

---

## 5. 真实内核故障实验与阈值告警对照

### 5.1 openEuler 24.03 LTS 全五项实测汇总（内核 `6.6.0-28.0.0.34.oe2403.x86_64`，4 vCPU KVM）

| 实验场景 | 隔离上限核验 | 检出根因类型 | 首次诊断延迟 | 关键真实内核证据 | 原始报告 |
| --- | --- | --- | ---: | --- | --- |
| 匿名内存增长 (`mem_leak`) | `MemoryMax=160MiB`, `TasksMax=6` | `memory_leak` | **25.6 秒** | `/proc/1218/smaps_rollup` `Anonymous=64,970,752 B (62.0 MiB)`（25s 净增 50.2 MiB，斜率 120.4 MiB/min） | [openeuler-mem_leak.md](measurements/openeuler-mem_leak.md) |
| 进程数限额 (`fork_bomb`) | `pids.max=6` | `pids_limit` | **0.7 秒** | `pids.events` `max=2 次`，`pids.max=6 个` | [openeuler-fork_bomb.md](measurements/openeuler-fork_bomb.md) |
| 同步写与 I/O 压力 (`io_jitter`) | `io.max wbps=2097152` (2 MiB/s) | `io_wait` | **4.6 秒** | 组内 `io.pressure` 峰值 **71.36%**，`/proc/1237/stat` `state=D` 占比 **100.00%**，`write_bytes` 48.0 MiB | [openeuler-io_jitter.md](measurements/openeuler-io_jitter.md) |
| 管道描述符泄漏 (`fd_leak`) | `MemoryMax=160MiB`, `TasksMax=6` | `fd_leak` | **15.8 秒** | `/proc/1244/fd` `entry_count=83 个`，`pipe=80 个`（占比 **96%**，斜率 299.7/min） | [openeuler-fd_leak.md](measurements/openeuler-fd_leak.md) |
| CPU 调度争抢 (`cpu_starvation`) | `CPUQuota=50%`, `TasksMax=6` | `cpu_starvation` | **3.7 秒** | `/proc/1251/schedstat` `run_delay/wall=82.16%`（均值 81.8%），`on_cpu/wall=10.05%` | [openeuler-cpu_starvation.md](measurements/openeuler-cpu_starvation.md) |

### 5.2 真实实录下与传统阈值告警对比（[demo/mem_leak.jsonl](../demo/mem_leak.jsonl)）

将固定阈值与 OScope 归因规则应用于同一份公开匿名内存增长实录（以首个带实验标签样本为 $t=0$）：

| 方法 | 检出延迟 | 局限或优势 | 是否给出根因与可复核路径 |
| --- | ---: | --- | :---: |
| 静态阈值（64 MiB） | ~27 秒 | 换一个基线为 200 MiB 的服务会立即永久误报 | 否 |
| 静态阈值（96 MiB） | **漏报** | 整个实验结束（80 MiB 上限）仍未触发 | 否 |
| **OScope 趋势归因规则** | **~25.6 秒** | 与绝对内存基线无关，仅依赖匿名页增长斜率与回撤校验 | **是**（`/proc/PID/smaps_rollup` 起点/终点/斜率/时间窗 + 复核命令） |
