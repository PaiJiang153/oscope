# 公开测试数据

- `overhead-ubuntu.csv` 为 Ubuntu 22.04、内核 6.8.0-1073-azure、4 逻辑核同机 60.39 秒测试。Netdata 为 1.33.1-1ubuntu1，node_exporter 为 1.3.1-1ubuntu0.22.04.3，后者约每秒抓取一次。 [原始 Actions 记录](https://github.com/PaiJiang153/oscope/actions/runs/47076580352)
- `detectors.csv` 为固定种子合成序列的对比，包含故障召回、正常样本误报和首检延迟。 [原始 Actions 记录](https://github.com/PaiJiang153/oscope/actions/runs/47075875594)
- [公开实录](../../demo/)经过进程范围筛选，保留真实采样值和实验观察窗。
