# 公开测试数据说明

- [`overhead-openeuler-kvm.csv`](overhead-openeuler-kvm.csv)：**openEuler 24.03 LTS**（内核 `6.6.0-28.0.0.34.oe2403.x86_64`，4 vCPU KVM 硬件加速）60.32 秒 1 秒采样开销实测（平均单核 CPU **1.94%**，峰值 RSS **52.59 MiB**）。
- [`overhead-ubuntu.csv`](overhead-ubuntu.csv)：Ubuntu 22.04、内核 `6.8.0-1073-azure`、4 逻辑核同机 60.39 秒开销对比（OScope vs `node_exporter 1.3.1` vs `Netdata 1.33.1`，`node_exporter` 约每秒抓取一次）。[原始 Actions 记录](https://github.com/PaiJiang153/oscope/actions/runs/47076580352)
- [`profile-400procs.csv`](profile-400procs.csv)：400 进程（200 用户进程 + 200 内核线程）连续 30 轮的三阶段耗时剖析数据（采集 21.26 ms / 检测 0.69 ms / SQLite WAL 1.38 ms，总计 **23.33 ms**）。
- [`detectors.csv`](detectors.csv)：固定种子（`seed=20261203`，`trials=100`）四场景（`step` / `drift` / `spike` / `normal`）× 四检测器（`threshold` / `ewma` / `cusum` / `hybrid`）对比数据。
- [`demo/`](../../demo/)：经过进程范围筛选的真实内核实录，保留原始采样值与实验观察窗，可直接用 `python -m oscope replay` 复现。
- **openEuler 24.03 LTS（内核 `6.6.0-28.0.0.34.oe2403.x86_64`，KVM）全五项隔离实验原始报告**：
  - [`openeuler-mem_leak.md`](openeuler-mem_leak.md)（25.6s 检出 `memory_leak`）
  - [`openeuler-fork_bomb.md`](openeuler-fork_bomb.md)（0.7s 检出 `pids_limit`）
  - [`openeuler-io_jitter.md`](openeuler-io_jitter.md)（4.6s 检出 `io_wait`，组内 PSI 峰值 71.36%）
  - [`openeuler-fd_leak.md`](openeuler-fd_leak.md)（15.8s 检出 `fd_leak`，`pipe` 占比 96%）
  - [`openeuler-cpu_starvation.md`](openeuler-cpu_starvation.md)（3.7s 检出 `cpu_starvation`，`run_delay` 82.16% vs `on-CPU` 10.05%）
- [`overhead-openeuler-1s.csv`](overhead-openeuler-1s.csv) 与 [`overhead-openeuler-6s.csv`](overhead-openeuler-6s.csv)：早期无 KVM 加速 QEMU TCG 软件模拟对照记录。
