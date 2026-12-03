# 实验：cpu_starvation

## 现象

- 状态：finished
- cgroup：/user.slice/user-1000.slice/user@1000.service/app.slice/oscope-lab-638649e405aa.scope
- 实验进程 PID：1251
- 运行时长：21.0 秒

## 原因与证据

PID 1251(python) 存在 CPU 调度争抢：run_delay 占 wall 81.8%（最新 82.2%），实际 on-CPU 仅 12.9%，非单核计算瓶颈。

首次诊断延迟：3.7 秒

| 路径 | 字段 | 数值 | 采样窗（秒） |
| --- | --- | --- | --- |
| `/proc/1251/schedstat` | Δrun_delay_ns / Δwall_ns | 82.16 % | 2.0 |
| `/proc/1251/schedstat` | Δon_cpu_ns / Δwall_ns | 10.05 % | 2.0 |

## 现场内核复核命令

```bash
cat /proc/1251/schedstat
```

## 验证与排查建议

- 比较同一时间窗内高 CPU 进程及 cgroup cpu.stat 中的 nr_throttled 计数。
- 考虑调整进程 nice 值、cgroup CPUQuota 或绑核隔离关键任务。
