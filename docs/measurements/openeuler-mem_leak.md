# 实验：mem_leak

## 现象

- 状态：finished
- cgroup：/user.slice/user-1000.slice/user@1000.service/app.slice/oscope-lab-bd1c89257bec.scope
- 运行时长：44.5 秒

## 原因与证据

PID 2399 匿名页在 25.0 秒内增加 49.2 MiB（教学观察窗），疑似持续保留内存。

首次诊断延迟：25.8 秒

| 路径 | 字段 | 数值 | 采样窗（秒） |
| --- | --- | --- | --- |
| /proc/2399/smaps_rollup | Anonymous | 64806912 B | 25.0 |
| /proc/meminfo | Cached | 220200 KiB | 25.0 |

## 验证方式

- 复读 smaps_rollup 的 Anonymous 字段。
- 检查堆对象是否持续存活。
