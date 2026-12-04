# 公开测试数据说明

- [`overhead-openeuler-kvm.csv`](overhead-openeuler-kvm.csv)：**openEuler 24.03 LTS**（内核 `6.6.0-28.0.0.34.oe2403.x86_64`，4 vCPU KVM 硬件加速）60.32 秒 1 秒采样独立开销实测（仅测 OScope：平均单核 CPU **1.94%**，峰值 RSS **52.59 MiB**）。
- [`overhead-ubuntu.csv`](overhead-ubuntu.csv)：Ubuntu 22.04、内核 `6.8.0-1073-azure`、4 逻辑核同机 60.39 秒相对开销对比（OScope `1.888%` vs `node_exporter 1.3.1` `4.339%` vs `Netdata 1.33.1` `1.076%`，三者采集范围与运行配置不同）。[原始 Actions 记录](https://github.com/PaiJiang153/oscope/actions/runs/47076580352)
- [`profile-400procs.csv`](profile-400procs.csv)：400 进程（200 用户进程 + 200 内核线程）连续 30 轮的三阶段耗时剖析数据（采集 `21.263 ms` / 91.1%、检测 `0.692 ms` / 3.0%、SQLite WAL `1.378 ms` / 5.9%，总计 **`23.332 ms`**）。
- [`detectors.csv`](detectors.csv)：固定种子（`seed=20261203`，`trials=100`，统一评估起点 `index >= 45`、统一负样本分母 `9,500` / `3,500`）四场景（`step`/`drift`/`spike`/`normal`）× 五检测器（`threshold`/`ewma`/`classic_cusum`/`cusum`/`hybrid`）可逐字段复跑对比数据。
- [`diagnosis-25trials.csv`](diagnosis-25trials.csv)：固定种子（`seed=20261204`）5 类场景 × 5 次 = 25 次正负例引擎诊断评测明细（10 正例 100% 命中，15 负例 0 误报，含正常高计算与正常内存涨后回落负例）。
- [`blind-test-sheet.md`](blind-test-sheet.md)：供团队与课程实验开展 25 次双人对照盲测（OScope vs `top`/`pidstat`+手读 `/proc`）的标准化操作规范与记录表。
- [`demo/`](../../demo/)：经过进程范围筛选的真实内核实录，保留原始采样值与实验观察窗，可直接用 `oscope replay` 复现。
- **openEuler 24.03 LTS（内核 `6.6.0-28.0.0.34.oe2403.x86_64`，KVM）全五项隔离实验原始报告**：
  - [`openeuler-mem_leak.md`](openeuler-mem_leak.md)（25.6s 检出 `memory_leak`，教学 25s 窗）
  - [`openeuler-fork_bomb.md`](openeuler-fork_bomb.md)（0.7s 检出 `pids_limit`）
  - [`openeuler-io_jitter.md`](openeuler-io_jitter.md)（4.6s 检出 `io_wait`，组内 PSI 峰值 71.36%）
  - [`openeuler-fd_leak.md`](openeuler-fd_leak.md)（15.8s 检出 `fd_leak`，`pipe` 占比 96%）
  - [`openeuler-cpu_starvation.md`](openeuler-cpu_starvation.md)（3.7s 检出 `cpu_starvation`，同一 2s 窗等待 82.16% / 在核 10.05%）
- [`overhead-openeuler-1s.csv`](overhead-openeuler-1s.csv) 与 [`overhead-openeuler-6s.csv`](overhead-openeuler-6s.csv)：早期无 KVM 加速 QEMU TCG 软件模拟对照记录。
