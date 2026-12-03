# 实验：fork_bomb

## 现象

- 状态：finished
- cgroup：/user.slice/user-1000.slice/user@1000.service/app.slice/oscope-lab-a4906f574d3e.scope
- 运行时长：12.8 秒

## 原因与证据

cgroup 的 pids.events.max 计数增加，任务创建触及本组上限。

首次诊断延迟：0.2 秒

| 路径 | 字段 | 数值 | 采样窗（秒） |
| --- | --- | --- | --- |
| /sys/fs/cgroup/user.slice/user-1000.slice/user@1000.service/app.slice/oscope-lab-a4906f574d3e.scope/pids.events | max | 2 次 | 1.8 |
| /sys/fs/cgroup/user.slice/user-1000.slice/user@1000.service/app.slice/oscope-lab-a4906f574d3e.scope/pids.max | limit | 6 个 | 1.8 |

## 验证方式

- 读取本实验分组的 pids.events 和 pids.max。
