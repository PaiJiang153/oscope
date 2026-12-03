# 实验：mem_leak

## 现象

- 状态：finished
- cgroup：/user.slice/user-1000.slice/user@1000.service/app.slice/oscope-lab-46ec813374a9.scope
- 实验进程 PID：1218
- 运行时长：42.7 秒

## 原因与证据

PID 1218(python) 匿名页在 25.0 秒内净增 50.2 MiB（斜率 120.4 MiB/min，非减步占比 100%，教学观察窗），疑似堆增长型内存泄漏。

首次诊断延迟：25.6 秒

| 路径 | 字段 | 数值 | 采样窗（秒） |
| --- | --- | --- | --- |
| `/proc/1218/smaps_rollup` | Anonymous | 64970752 B (62.0 MiB) | 25.0 |
| `/proc/meminfo` | Cached | 264352 KiB (258.2 MiB) | 25.0 |

## 现场内核复核命令

```bash
grep -E '^(Rss|Pss|Anonymous):' /proc/1218/smaps_rollup
```

## 验证与排查建议

- 复读 smaps_rollup 的 Anonymous 字段确认持续上涨。
- 结合进程快照中的 cmdline 检查对象生命周期与分配/释放配对。
