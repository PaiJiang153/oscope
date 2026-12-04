# 功能测试、性能剖析与对比分析报告

本报告记录 OScope 的自动化测试覆盖、系统资源开销与同类工具对比、400 进程分阶段耗时剖析、同分母多场景统计检测器评测、25 次正负例诊断评测，以及 **openEuler 24.03 LTS** 与 **Ubuntu 22.04** 真实内核验收结果。所有数字均可追溯到对应脚本、环境口径、分母与原始 CSV 归档。

---

## 1. 可复现验收命令

```bash
python -m pip install '.[test,bench]'
make check PYTHON=python                                   # 编译检查 + 40 项单元测试
python -m scripts.smoke_linux                              # 真实 procfs 实时采样烟测
python -m scripts.smoke_linux --labs --output results/labs # 隔离实验闭环验收
make bench PYTHON=python                                   # 开销基准 + 同分母检测器对比
python -m scripts.bench_profile                            # 400 进程三阶段耗时剖析
python -m scripts.bench_diagnosis                          # 25 次正负例诊断评测
```

---

## 2. 自动化测试覆盖矩阵

当前项目共包含 **40 项自动化单元测试**（分布于 `tests/test_collectors.py`、`tests/test_runtime.py`、`tests/test_detectors_and_labs.py`、`tests/test_store_and_engine.py`），在 Python 3.10–3.13 下通过率 **100%**：

| 测试维度 | 覆盖重点 | 关键边界与防护断言 |
| --- | --- | --- |
| **内核文本解析（13 项）** | `stat`、`status`、`schedstat`、`cmdline`、`pressure`、`cgroup`、`loadavg`、`is_kernel_thread` | `comm` 含空格与右括号、`stat` 第 24 列 RSS、控制字符清洗截断、PID 复用、`schedstat` 退化 ticks、`guest` 不双算、内核线程识别、全接口缺失降级 |
| **统计检测与五条规则（11 项）** | `EWMA`、`Winsorized CUSUM`、`memory_leak`、`fd_leak`、`io_wait`、`cpu_starvation`、`mem_pressure` | 单点毛刺抗误报、GC 锯齿回撤（≤15% 检出 / >15% 拒绝）、Page Cache 过滤、四类 FD 泄漏、短窗过滤 CPU 毛刺、全局内存压力自动关联 Top-3 高 RSS 进程、空证据抛 `ValueError` |
| **引擎、存储与快照（7 项）** | `Engine` 仲裁与冷却、`Store` WAL 长连接与分钟归档、信号持久化、`snapshot`、`report` | 同轮多规则按 `(severity, confidence)` 择优、进程退出回收内存、多会话独立归档、服务重启恢复中断实验、cgroup 目录穿越拦截、报告数值人性化格式化 |
| **API、回放、实验与基准（9 项）** | FastAPI 全端点、安全头、`/api/export`、`demo/*.jsonl` 回放、实验校验、同分母基准一致性 | 非本机 `Host` 拒绝 403、CSP/nosniff 安全头、进程过滤与下钻、非法回放拦截、真实实录回放 100% 产出证据、`bench_detectors` 同分母与 `bench_diagnosis` 25 次 0 误报断言 |

GitHub Actions 持续集成记录见：[Actions 验收流水线](https://github.com/PaiJiang153/oscope/actions)。

---

## 3. 资源开销实测与分阶段剖析

> **口径说明**：本节明确区分三组独立实验环境，避免跨环境混谈：① Ubuntu 22.04 同机三工具相对开销；② 400 进程合成剖析与 563 进程重载桌面机优化前后对比；③ openEuler 24.03 LTS KVM 独立 60 秒开销（仅测 OScope 自身）。

### 3.1 Ubuntu 22.04 同机相对开销对比（4 逻辑核，60.39 秒）

在同一主机、同一时间窗内使用 `scripts/bench_overhead.py` 同时测量 OScope、`prometheus-node-exporter`（约 1 次/秒 HTTP 抓取）与 `Netdata` 的平均单核 CPU 占用与进程树峰值 RSS（三者采集范围与功能边界不同，数据反映该运行条件下的相对开销）：

| 工具 | 平均单核 CPU% | 峰值 RSS (MiB) | 系统时序采集 | 进程级证据链归因 | 内置隔离教学实验 | 原始数据 |
| --- | ---: | ---: | :---: | :---: | :---: | --- |
| **OScope** | **1.888%** | **49.672** | 本机 SQLite + 离线面板 | **5 条规则 + `/proc` 证据 + 复核命令** | **5 个 cgroup v2 实验** | [overhead-ubuntu.csv](measurements/overhead-ubuntu.csv) |
| node_exporter 1.3.1 | 4.339% | 21.219 | 仅暴露 `/metrics`，需外接 Prometheus | 无 | 无 | 同上 |
| Netdata 1.33.1 | 1.076% | 47.973 | 本地仪表板与告警（C 原生实现） | 指标告警上下文 | 无 | 同上 |

### 3.2 性能优化与 400 进程分阶段耗时剖析

v0.3.0 实施了四项底层优化：① `/proc/PID/stat` 第 24 列直算 RSS（免读几百次 `status`）；② 跳过 `kthreadd` 内核线程及非 root 跨用户进程无效 `EACCES` 详采；③ SQLite WAL 长连接 + `synchronous=NORMAL` + `(session, ts)` 索引范围归档；④ 纯字符串路径拼接热路径。

- **563 进程重载桌面机实测**（Ubuntu 22.04，Linux 6.8）：单轮采集由 `118.2 ms` 降至 **`23.2–33.1 ms`（提速 4×）**，OScope 自身 CPU 由 `10.73%` 降至 **`2.11%–2.56%`**。
- **400 进程（200 用户进程 + 200 内核线程）连续 30 轮三阶段剖析**（见 [profile-400procs.csv](measurements/profile-400procs.csv)）：

| 流水线阶段 | 平均耗时 (ms/轮) | 耗时占比 | 工程解读 |
| --- | ---: | ---: | --- |
| `collector_procfs`（procfs 采集与轮转详采） | **21.263 ms** | 91.1% | 瓶颈集中在 VFS 文件打开 syscall，已通过 `stat` 直算 RSS + 5 轮轮转 + 内核线程跳过深度压缩 |
| `detector_rules`（EWMA + CUSUM + 5 条规则） | **0.692 ms** | 3.0% | 纯内存短窗评估，极低计算开销 |
| `store_sqlite_wal`（WAL 批量事务入库） | **1.378 ms** | 5.9% | 长连接 + `NORMAL` 同步下，每轮写入 400 行仅需 1.38 ms |
| **单轮总计** | **23.332 ms** | **100.0%** | 远低于 200 ms 警戒线，折算单核满载开销仅 **2.33%** |

### 3.3 openEuler 24.03 LTS KVM 独立开销与早期 TCG 对照

在 **openEuler 24.03 LTS x86_64**（内核 `6.6.0-28.0.0.34.oe2403.x86_64`，4 vCPU）上单独测量 OScope 自身开销（60.32 秒，1 秒采样），并保留早期无 KVM 的 QEMU TCG 模拟记录作对照：

| 运行环境（仅测 OScope） | 采样间隔 | 时长 | 平均单核 CPU% | 峰值 RSS (MiB) | 达标（<5% / <80 MiB） | 原始数据 |
| --- | ---: | ---: | ---: | ---: | :---: | --- |
| **openEuler 24.03 LTS（KVM 硬件加速）** | **1.0s** | **60.32s** | **1.940%** | **52.590** | **全面达标** | [overhead-openeuler-kvm.csv](measurements/overhead-openeuler-kvm.csv) |
| openEuler 24.03 LTS（早期 QEMU TCG） | 1.0s | 30.0s | 25.534% | 50.383 | TCG 翻译放大 syscall | [overhead-openeuler-1s.csv](measurements/overhead-openeuler-1s.csv) |
| openEuler 24.03 LTS（早期 QEMU TCG） | 6.0s | 30.0s | 7.544% | 49.348 | TCG 翻译放大 | [overhead-openeuler-6s.csv](measurements/overhead-openeuler-6s.csv) |

---

## 4. 同分母四场景 × 五检测器算法对比

使用固定随机种子（`seed=20261203`，每场景 `trials=100`，基线均值 10、标准差 0.45，**全部检测器在同一序列与同一评估起点 `index >= 45` 下计分，分母严格一致**）运行 `python -m scripts.bench_detectors --output docs/measurements/detectors.csv`。

完整 20 行可逐字段复跑原始数据见 [detectors.csv](measurements/detectors.csv)：

| 统计检测器 | 阶跃召回 / 延迟 (`n=100`) | 缓漂召回 / 中位延迟 (`n=100`) | 毛刺误报 / 分母 (`9,500` 点) | 正常误报 / 分母 (`9,500` 点) | 能否直接给根因 |
| --- | :---: | :---: | :---: | :---: | :---: |
| 固定阈值 (`>12.0`) | 100% / 0.0s | 100% / **40.5s** | `300 / 9,500` (3.1579%) | `0 / 9,500` (0.0000%) | 否 |
| `EWMA + MAD` | 100% / 2.0s | **0%** / — | **`0 / 9,500`** (**0.0000%**) | **`0 / 9,500`** (**0.0000%**) | 否 |
| 经典无界 `CUSUM` (`W=30,k=0.5,h=5,clip=∞`) | 100% / 0.0s | 100% / 14.0s | `413 / 9,500` (4.3474%) | `129 / 9,500` (1.3579%) | 否 |
| **Winsorized 限幅 `CUSUM` (`W=45,k=0.75,h=6,clip=3`)** | **100%** / 2.0s | **100%** / **18.0s** | **`19 / 9,500`** (**0.2000%**) | **`16 / 9,500`** (**0.1684%**) | 否（趋势预警） |
| `hybrid` (`EWMA + 限幅 CUSUM`) | **100%** / 2.0s | **100%** / **18.0s** | **`19 / 9,500`** (**0.2000%**) | **`16 / 9,500`** (**0.1684%**) | 否（联动规则层） |

### 关键对比结论（全部数字可由 `detectors.csv` 直接复算）

1. **抗单点毛刺**：在完全相同的 `9,500` 个评估点上，Winsorized 限幅 CUSUM 将孤立毛刺误报从经典无界 CUSUM 的 `413` 次压降至 **`19` 次（降低 95.4%）**，较固定阈值（`300` 次）降低 **93.7%**；
2. **抑制稳态误报**：在 `9,500` 个正常采样点上，限幅 CUSUM 将误报从经典 CUSUM 的 `129` 次压降至 **`16` 次（降低 87.6%）**；
3. **慢漂早检**：缓漂中位首检延迟 **`18.0s`**，比固定阈值（`40.5s`）快 **2.25 倍**，且弥补了 `EWMA + MAD` 缓漂 `0%` 召回的固有局限；
4. **统计层与归因层职责分离**：统计层负责发现时序偏离并在图表上打标预警，进程级根因由五条独立确定性规则依据真实 `/proc` 字段给出，避免把合成序列指标混同为现场诊断正确率。

---

## 5. openEuler 24.03 LTS 真实内核全五项受控实验

测试环境：openEuler 24.03 LTS x86_64（内核 `6.6.0-28.0.0.34.oe2403.x86_64`，4 vCPU KVM），启用 `systemd.unified_cgroup_hierarchy=1 psi=1` 与用户会话 `cpu/io/memory/pids` 委派：

| 实验场景 | 隔离上限核验 | 检出根因 | 窗口口径 | 首次诊断延迟 | 关键真实内核证据 | 原始报告 |
| --- | --- | --- | --- | ---: | --- | --- |
| 匿名内存增长 (`mem_leak`) | `MemoryMax=160MiB`, `TasksMax=6` | `memory_leak` | 教学 25s 窗 | **25.6 秒** | `/proc/1218/smaps_rollup` `Anonymous=62.0 MiB`（25s 净增 50.2 MiB，斜率 120.4 MiB/min） | [openeuler-mem_leak.md](measurements/openeuler-mem_leak.md) |
| 进程数限额 (`fork_bomb`) | `pids.max=6` | `pids_limit` | 实验窗 | **0.7 秒** | `pids.events` `max=2 次`，`pids.max=6 个` | [openeuler-fork_bomb.md](measurements/openeuler-fork_bomb.md) |
| 同步写与 I/O 压力 (`io_jitter`) | `io.max wbps=2MiB/s` | `io_wait` | 10s PSI / 4s D态 | **4.6 秒** | 组内 `io.pressure` 峰值 **71.36%**，`state=D` 占比 **100.00%**，`write_bytes` 48.0 MiB | [openeuler-io_jitter.md](measurements/openeuler-io_jitter.md) |
| 管道描述符泄漏 (`fd_leak`) | `MemoryMax=160MiB`, `TasksMax=6` | `fd_leak` | 教学 15s 窗 | **15.8 秒** | `/proc/1244/fd` `entry_count=83 个`，`pipe=80 个`（占比 **96%**，斜率 299.7/min） | [openeuler-fd_leak.md](measurements/openeuler-fd_leak.md) |
| CPU 调度争抢 (`cpu_starvation`) | `CPUQuota=50%`, `TasksMax=6` | `cpu_starvation` | 2s 短窗 | **3.7 秒** | `/proc/1251/schedstat` 同窗 `run_delay/wall=82.16%`、`on_cpu/wall=10.05%` | [openeuler-cpu_starvation.md](measurements/openeuler-cpu_starvation.md) |

---

## 6. 25 次正负例受控诊断评测与双人盲测方案

单次正例实验无法检验系统在“正常高负载”下是否误报。为此我们构建了包含 **3 类负例（15 次）+ 2 类正例（10 次）** 的 25 次可复跑引擎诊断评测（`python -m scripts.bench_diagnosis --output docs/measurements/diagnosis-25trials.csv`，固定种子 `20261204`），并与双人盲测记录表严格区分口径：

| 场景类别 | 样本性质 | 窗口口径 | 重复次数 | 预期结论 | 实际命中 / 误报 | 首检延迟中位数（范围） |
| --- | --- | --- | ---: | --- | :---: | :---: |
| `idle`（空闲稳态） | 负例 | default | 5 | `none` | **5/5 TN（0 误报）** | — |
| `normal_compute`（正常高计算：`on-CPU` 82–96%，`run_delay` <4%） | 负例 | default | 5 | `none` | **5/5 TN（0 误报）** | — |
| `normal_mem_burst`（正常内存先涨 30 MiB 后释放回落） | 负例 | default | 5 | `none` | **5/5 TN（0 误报）** | — |
| `cpu_starvation`（受控 CPU 争抢：`run_delay` 52–84%，`on-CPU` 9–22%） | 正例 | default | 5 | `cpu_starvation` | **5/5 TP（100%）** | **7.0s**（7.0–7.0s） |
| `memory_leak_lab`（匿名页持续增长含 ≤6% GC 回撤） | 正例 | `lab_25s` | 5 | `memory_leak` | **5/5 TP（100%）** | **20.0s**（20.0–20.0s） |
| **合计（25 次）** | **10 正 / 15 负** | — | **25** | — | **正例 10/10 · 负例 0/15 误报** | — |

- 逐次记录明细（含场景编号、PID、触发时刻、判定与复核命令）见 [diagnosis-25trials.csv](measurements/diagnosis-25trials.csv)；
- 面向现场“陌生案例排查效率（OScope vs `top`/`pidstat`+手读 `/proc`）”的 **双人盲测操作规范与记录表** 见 [blind-test-sheet.md](measurements/blind-test-sheet.md)，供团队和课程实验进一步记录人类排查用时与失败样本。
