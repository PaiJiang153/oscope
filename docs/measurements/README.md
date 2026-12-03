# 公开测试数据说明

- [`overhead-ubuntu.csv`](overhead-ubuntu.csv)：Ubuntu 22.04、内核 `6.8.0-1073-azure`、4 逻辑核同机 60.39 秒开销对比（OScope vs `node_exporter 1.3.1` vs `Netdata 1.33.1`，`node_exporter` 约每秒抓取一次）。[原始 Actions 记录](https://github.com/PaiJiang153/oscope/actions/runs/47076580352)
- [`profile-400procs.csv`](profile-400procs.csv)：400 进程（200 用户进程 + 200 内核线程）连续 30 轮的三阶段耗时剖析数据（采集 25.97 ms / 检测 0.48 ms / SQLite WAL 1.37 ms）。
- [`detectors.csv`](detectors.csv)：固定种子（`seed=20261203`，`trials=100`）四场景（`step` / `drift` / `spike` / `normal`）× 四检测器（`threshold` / `ewma` / `cusum` / `hybrid`）对比数据。
- [`demo/`](../../demo/)：经过进程范围筛选的真实 Ubuntu 内核实录，保留原始采样值与实验观察窗，可直接用 `python -m oscope replay` 复现。
- openEuler 24.03 LTS（内核 `6.6.0-28.0.0.34.oe2403`）原始实验报告：[`openeuler-mem_leak.md`](openeuler-mem_leak.md)、[`openeuler-fork_bomb.md`](openeuler-fork_bomb.md)、[`openeuler-io_jitter.md`](openeuler-io_jitter.md)。
- [`overhead-openeuler-1s.csv`](overhead-openeuler-1s.csv) 与 [`overhead-openeuler-6s.csv`](overhead-openeuler-6s.csv)：同一 openEuler 24.03 LTS QEMU TCG 虚拟机下的 1 秒与 6 秒采样开销记录。
