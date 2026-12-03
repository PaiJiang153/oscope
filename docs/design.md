# 采集器设计

| 来源 | 字段 | 不可用时 |
| --- | --- | --- |
| /proc/PID/stat | comm、state、utime、stime、starttime、ppid | 跳过已经退出或不可读的进程；不复用旧 PID 的样本 |
| /proc/PID/status | VmRSS | 显示 — |
| /proc/PID/schedstat | on_cpu_ns、run_delay_ns | CPU 退化到 stat tick；调度等待显示 — |
| /proc/PID/fd/ | 文件描述符数量 | 显示 —；不读目标、不导出路径 |
| /proc/pressure/* | some/full 的 avg10、avg60、avg300、total | 保留缺失，不填假值 |
| /sys/fs/cgroup | controllers 与当前进程所在的 v2 组 | doctor 标注缺失；只读，不修改限制 |

两次采集用 monotonic 纳秒计算窗口。tick 回退使用操作系统给出的 SC_CLK_TCK。进程 CPU% 按单逻辑核归一化，多线程进程可超过 100%。进程退出、权限不足、计数器回退时不编造数据。top 只读取显示行的 fd 数量。
