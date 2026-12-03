# 功能与性能测试

## 可重复验收

```bash
python -m pip install '.[test,bench]'
make check PYTHON=python
python -m scripts.smoke_linux
python -m scripts.smoke_linux --labs --output results/labs
make bench PYTHON=python
```

Windows 本地测试覆盖采集文本解析、缺测与 PID 复用、告警证据和去重、归档及 HTTP 响应。Ubuntu 22.04 的运行环境、实际采样与实验记录由 Actions 生成。 [验收记录](https://github.com/PaiJiang153/oscope/actions)

Ubuntu 22.04 实验实录中，匿名内存增长在 25.63 秒产出证据，进程数限额在 0.85 秒产出证据。该用户会话未下放 `io.max`，I/O 实验在写入前正确退出。 [原始实录](https://github.com/PaiJiang153/oscope/actions/runs/47076793478) · [降级验收](https://github.com/PaiJiang153/oscope/actions/runs/47077886014)

openEuler 24.03 LTS x86_64 官方镜像在 QEMU 虚拟机中通过 16 项测试、`doctor`、`top` 和实时服务验收。启用 cgroup v2、PSI 及用户会话后，匿名内存增长在 25.85 秒产出证据，进程数限额在 0.22 秒产出证据，I/O 等待在复测中于 4.53 秒产出证据。I/O 报告核对了 2 MiB/s 的内核限额，组内 PSI some.avg10 峰值为 60.07%。 [虚拟机环境配置](lab.md#openeuler-2403-lts-云镜像) · [实验数据](measurements/)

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

同机运行 60.39 秒期间，OScope 平均单核 CPU 1.888%、峰值 RSS 49.672 MiB；node_exporter 为 4.339%、21.219 MiB；Netdata 为 1.076%、47.973 MiB。node_exporter 约每秒抓取一次。各组件的功能及工作量不同，数值对应本次运行条件。 [原始开销数据与版本](measurements/)

openEuler QEMU 测试使用 TCG 软件模拟、4 个虚拟 CPU。默认 1 秒采样时平均单核 CPU 为 25.534%、峰值 RSS 为 50.383 MiB。采用 6 秒采样时为 7.544%、49.348 MiB。两次虚拟机测试的 CPU 均超过 5% 门槛，未取得 openEuler 物理机开销数据。 [1 秒测试 CSV](measurements/overhead-openeuler-1s.csv) · [6 秒测试 CSV](measurements/overhead-openeuler-6s.csv)

## 检测器对比

`bench_detectors` 使用固定随机种子，将同一组阶跃、缓慢漂移与正常序列输入阈值、EWMA 和 CUSUM。故障输入是算法测试夹具。召回率按场景次数计算，误报率按无故障采样点计算，延迟为首个检测点相对注入时刻的秒数。传统固定阈值和两种统计检测器只处理单个数值，规则层从真实内核证据独立生成原因。详见 `results/detectors.csv`。

| 统计检测器 | 阶跃召回 | 漂移召回 | 漂移中位首检延迟 | 正常序列误报率 |
| --- | ---: | ---: | ---: | ---: |
| 固定阈值 | 100% | 100% | 40.5 秒 | 0% |
| EWMA + MAD | 100% | 0% | — | 0% |
| 双侧 CUSUM | 100% | 100% | 14 秒 | 1.2636% |

该参数下 CUSUM 更早发现合成慢漂移，同时增加了正常序列上的误报。上述数字衡量统计检测信号。两条真实内核实验的诊断延迟在本页单独记录。 [检测对比 CSV](measurements/detectors.csv)

将固定阈值和归因规则应用到同一条公开匿名内存实录，以首个带实验标签的样本为起点。64 MiB 固定阈值在约 27 秒触发，96 MiB 阈值在记录结束前未触发。趋势规则在约 25 秒产出含 Anonymous 起点、终点、斜率和时间窗的诊断。样本为单次实验且故障前没有完整的进程基线，该组对照无法估算实机误报率。 [内存实录](../demo/mem_leak.jsonl)
