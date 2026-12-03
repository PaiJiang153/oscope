# 功能与性能测试

## 可重复验收

```bash
python -m pip install '.[test,bench]'
make check PYTHON=python
python -m scripts.smoke_linux
python -m scripts.smoke_linux --labs --output results/labs
make bench PYTHON=python
```

Windows 本地测试覆盖采集文本解析、缺测与 PID 复用、告警证据和去重、归档及 HTTP 响应。Ubuntu 22.04 的运行环境、实际采样与实验记录由 Actions 生成。openEuler 运行结果需独立核对。 [验收记录](https://github.com/PaiJiang153/oscope/actions)

## 开销与工具对比

`bench_overhead` 默认采样 30 秒，按单逻辑核计算 CPU 平均占用，RSS 指被测进程及子进程的可见峰值。运行进程选择不同时，应同时记录采样、抓取或请求频率。相同机器、同一时间窗下，可通过 PID 加入两个现有工具。

```bash
python -m scripts.bench_overhead --seconds 60 --node-exporter-pid 123 --netdata-pid 456
```

| 工具 | 系统资源时间序列 | 进程级诊断证据 | 隔离教学实验 | CPU% / RSS 来源 |
| --- | --- | --- | --- | --- |
| OScope | 本机 SQLite / 面板 | procfs、PSI 和 cgroup 的规则证据 | 三个实验 | `results/overhead.csv` |
| node_exporter | /metrics，由 Prometheus 等客户端抓取 | 平台需要另配规则或其他采集器 | 项目本身未提供 | 传入运行 PID 后测量 |
| Netdata | 本地采集、仪表板与告警 | 提供指标、告警上下文及相关图表 | 项目本身未提供 OScope 的实验 | 传入运行 PID 后测量 |

资源要求为平均 CPU < 5%、峰值 RSS < 80 MiB。代码导出的原始指标用于核算门槛。未启动对照进程时状态列显示 `not_run`。来源请参阅官方项目。 [node_exporter](https://github.com/prometheus/node_exporter) · [Netdata](https://github.com/netdata/netdata)

## 检测器对比

`bench_detectors` 使用固定随机种子，将同一组阶跃、缓慢漂移与正常序列输入阈值、EWMA 和 CUSUM。故障输入是算法测试夹具。召回率按场景次数计算，误报率按无故障采样点计算，延迟为首个检测点相对注入时刻的秒数。传统固定阈值和两种统计检测器只处理单个数值，规则层从真实内核证据独立生成原因。详见 `results/detectors.csv`。
