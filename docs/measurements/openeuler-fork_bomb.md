# 实验：fork_bomb

## 现象

- 状态：finished
- cgroup：/user.slice/user-1000.slice/user@1000.service/app.slice/oscope-lab-b0b07c26b412.scope
- 实验进程 PID：1224
- 运行时长：10.9 秒

## 原因与证据

cgroup 的 pids.events.max 计数增加，任务创建触及本组上限。

首次诊断延迟：0.7 秒

| 路径 | 字段 | 数值 | 采样窗（秒） |
| --- | --- | --- | --- |
| `/sys/fs/cgroup/user.slice/user-1000.slice/user@1000.service/app.slice/oscope-lab-b0b07c26b412.scope/pids.events` | max | 2 次 | 0.9 |
| `/sys/fs/cgroup/user.slice/user-1000.slice/user@1000.service/app.slice/oscope-lab-b0b07c26b412.scope/pids.max` | limit | 6 个 | 0.9 |

## 现场内核复核命令

```bash
cat /sys/fs/cgroup/user.slice/user-1000.slice/user@1000.service/app.slice/oscope-lab-b0b07c26b412.scope/pids.events
```

## 验证与排查建议

- 读取本实验分组的 pids.events 和 pids.max。
- 检查子进程派生速率与回收逻辑，防止任务数打满。
