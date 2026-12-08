# 端到端功能演示指南

本文说明如何在 3 分钟内完整演示 OScope 从系统观测、异常定位、原始内核字段复核到报告导出与离线回放的端到端流程。演示主线聚焦于 OScope 的核心能力：**将表现为“任务变慢”的现象追溯到可手工复算的 Linux 内核读数**。

| 时段 | 操作步骤 | 展示与核对要点 |
| --- | --- | --- |
| **0:00–0:30** | **环境能力自检与对照场景引入**：运行 `oscope doctor` 并打开本机面板，核对系统版本（`openEuler 24.03 LTS` / 内核 `6.6`）、PSI、cgroup v2 与 `schedstat` 状态；对比两个表现为执行变慢的任务——正常高计算负载与受控 CPU 调度争抢（`CPUQuota=50%` 多任务竞争）。 | 仅从业务延迟或常规 `CPU%` 曲线难以区分“算力满载”与“在就绪队列等待 CPU”。OScope 对争抢任务产出告警，对正常高计算负载不误报。 |
| **0:30–1:30** | **定位目标 PID 并复核 `schedstat` 原始计数**：在进程排行中点击目标进程展开实时内核明细，查看右侧 `cpu_starvation` 证据卡片（openEuler 实测同一 2s 窗口内等待 `82.16%`、在核 `10.05%`）；使用卡片中的复核命令 `cat /proc/<PID>/schedstat` 间隔两次读取并计算 `Δcol1 / Δwall` 与 `Δcol2 / Δwall`。 | 验证同一 PID、同一 `(pid, starttime)` 身份与同一采样窗口的原始读数可手工复算，结论不依赖黑盒推断。 |
| **1:30–2:15** | **导出诊断报告与多场景复核**：点击面板「导出诊断报告」下载完整 Markdown 排障快照，查阅 `mem_leak`（25.6s 检出 `Anonymous` 净增 50.2 MiB）、`io_jitter`（组内 PSI 峰值 71.36%、D 态 100%）、`fd_leak`（`pipe` 占比 96%）与 `fork_bomb`（`pids.events.max`）自动报告，交叉核对时间窗、路径与复核命令。 | 展示端到端留证与复核闭环，便于问题交接与课程实验归档。 |
| **2:15–3:00** | **实测数据与降级边界说明**：核对带环境口径与分母的实测数据（openEuler KVM 60s 独立开销 `1.94% CPU / 52.59 MiB RSS`；400 进程单轮 `23.332 ms`；同分母 `9,500` 点下限幅 CUSUM 毛刺误报 `19` vs 经典 CUSUM `413`；25 次正负例评测 `10/10 TP`、`0/15 FP`），并说明接口缺失或短于采样周期时的降级边界与离线回放方式。 | 交代数据口径与轮询边界，确保证据不足时不输出无据结论。 |

## 离线回放复现

在无 Linux 环境或无权启动隔离实验时，可使用随仓库附带的真实内核录制文件在独立端口完整复现面板与归因流程：

```bash
oscope replay demo/mem_leak.jsonl --port 8001
```

完整 2 分 10 秒 openEuler 24.03 LTS 实机演示录像见：

- 百度网盘：[oscope-demo.mp4](https://pan.baidu.com/s/10fwYJp2OD9gyZq_MICJ2xw?pwd=i8jh)（提取码：`i8jh`）
- Google Drive：[oscope-demo.mp4](https://drive.google.com/file/d/1QeDxF6MbYQwO7IdB0RwPNo1e_GsHaPrR/view?usp=sharing)
- 仓库内置文件：[demo/oscope-demo.mp4](../demo/oscope-demo.mp4)
