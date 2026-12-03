# 实验：io_jitter

## 现象

- 状态：finished
- cgroup：/user.slice/user-1000.slice/user@1000.service/app.slice/oscope-lab-b14af7cfd334.scope
- 运行时长：26.2 秒

## I/O 观测

- 内核确认的限额：`/sys/fs/cgroup/user.slice/user-1000.slice/user@1000.service/app.slice/oscope-lab-b14af7cfd334.scope/io.max` · `252:0 rbps=max wbps=2097152 riops=max wiops=max`
- /proc/2637/io 的 write_bytes 在 23.0 秒内从 1056768 B 变为 49291264 B。
- /sys/fs/cgroup/user.slice/user-1000.slice/user@1000.service/app.slice/oscope-lab-b14af7cfd334.scope/io.pressure 中实际读到的 some.avg10 峰值为 60.07%。

## 原因与证据

D 态占 71%，与 I/O PSI 升高同时出现。

首次诊断延迟：4.5 秒

| 路径 | 字段 | 数值 | 采样窗（秒） |
| --- | --- | --- | --- |
| /sys/fs/cgroup/user.slice/user-1000.slice/user@1000.service/app.slice/oscope-lab-b14af7cfd334.scope/io.pressure | some.avg10 | 30.88 % | 10.0 |
| /proc/2637/stat | state | D  | 6.0 |
| /proc/2637/stat | state=D 采样占比 | 71.42857142857143 % | 6.0 |

## 验证方式

- 核对压力窗口，检查对应块设备及同步写入。
