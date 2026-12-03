# 实验：io_jitter

## 现象

- 状态：finished
- cgroup：/user.slice/user-1000.slice/user@1000.service/app.slice/oscope-lab-0a8ea64b4b02.scope
- 实验进程 PID：1237
- 运行时长：25.8 秒

## I/O 观测

- 内核确认的限额：`/sys/fs/cgroup/user.slice/user-1000.slice/user@1000.service/app.slice/oscope-lab-0a8ea64b4b02.scope/io.max` · `252:0 rbps=max wbps=2097152 riops=max wiops=max`
- /proc/1237/io 的 write_bytes 在 24.1 秒内从 2105344 B (2.0 MiB) 变为 50339840 B (48.0 MiB)。
- /sys/fs/cgroup/user.slice/user-1000.slice/user@1000.service/app.slice/oscope-lab-0a8ea64b4b02.scope/io.pressure 中实际读到的 some.avg10 峰值为 71.36%。

## 原因与证据

PID 1237(python) I/O 等待为主：D 态占 100%，PSI io some.avg10=23.5%。

首次诊断延迟：4.6 秒

| 路径 | 字段 | 数值 | 采样窗（秒） |
| --- | --- | --- | --- |
| `/sys/fs/cgroup/user.slice/user-1000.slice/user@1000.service/app.slice/oscope-lab-0a8ea64b4b02.scope/io.pressure` | some.avg10 | 23.50 % | 10.0 |
| `/proc/1237/stat` | state | D | 4.0 |
| `/proc/1237/stat` | state=D 采样占比 | 100.00 % | 4.0 |

## 现场内核复核命令

```bash
cat /sys/fs/cgroup/user.slice/user-1000.slice/user@1000.service/app.slice/oscope-lab-0a8ea64b4b02.scope/io.pressure /proc/1237/io
```

## 验证与排查建议

- 核对 PSI 压力窗口与 cgroup io.max 限额。
- 检查同步写入（fsync/O_DIRECT）频率及目标块设备队列深度。
