# 教学实验手册

普通用户可运行系统采样。启动实验需 cgroup v2、可访问的 systemd 用户会话，以及父层级允许向该会话分配所需控制器。用 `python -m oscope doctor` 检查内核接口，用 `systemctl --user status` 检查会话。

```bash
python -m oscope run
python -m oscope lab mem_leak --output mem_leak.md
python -m oscope lab fork_bomb --output pids.md
python -m oscope lab io_jitter --output io.md
```

也可在面板的「教学实验」中启动。CLI 实验复用运行中的监控服务。若用 `--port` 修改服务端口，同样传给 `lab`。I/O 实验需要普通用户可写的本地块设备目录。默认使用系统临时目录，若挂载为 tmpfs 可在启动服务时使用 `--lab-dir "$PWD"` 指向本地磁盘目录。

### openEuler 24.03 LTS 云镜像

实际验收使用官方 x86_64 云镜像。该镜像默认挂载 cgroup v1，内核 PSI 默认关闭。验收虚拟机在 GRUB 启动参数中添加 `systemd.unified_cgroup_hierarchy=1 psi=1`，重启后用 `doctor` 核对两个接口。普通采样可以在原始镜像的能力范围内运行。

云镜像若无法启动 systemd 用户会话，可先检查 `systemctl status "user@$(id -u).service"` 的日志。验收虚拟机为该服务设置了 `Environment=XDG_RUNTIME_DIR=/run/user/%i`、`Delegate=memory pids io` 与 `IOAccounting=yes`。SSH 会话手动设置 `XDG_RUNTIME_DIR=/run/user/$(id -u)`，以及 `DBUS_SESSION_BUS_ADDRESS=unix:path=$XDG_RUNTIME_DIR/bus`。Ubuntu 桌面会话可直接从 `doctor` 和 `systemctl --user status` 开始检查。

| 实验 | 操作与观察 | 核对字段 |
| --- | --- | --- |
| 匿名内存增长 | 逐块分配并触页，观察私有匿名内存趋势。上限 80 MiB 数据，持续约 42 秒 | /proc/PID/smaps_rollup 的 Anonymous |
| 进程数限额 | 单层创建短期任务，最多尝试 8 次；隔离组任务上限为 6 | pids.max、pids.current、pids.events 的 max |
| 同步写入与 I/O 压力 | 写入并同步单个临时文件，最多 48 MiB，组写入速率上限 2 MiB/s | io.max、io.pressure、/proc/PID/io.write_bytes |

OScope 在每次运行前验证独立 cgroup、内存 160 MiB 与任务 6。用户会话提供 CPU 控制器时，还验证 CPU 配额至多为单核的 50%。同步写入必须额外核对内核中可见的写带宽上限。运行时由 systemd 和服务分别执行超时控制，结束后清理临时文件。没有用户会话或必要控制器时，服务返回原因。PSI 未满足条件的实验报告保留执行状态和缺少证据的说明。

## 实验报告表

| 项目 | 记录 |
| --- | --- |
| 实验、发行版和内核 | |
| 启动时间与状态 | |
| 现象和首条诊断的延迟 | |
| 原始内核路径、字段、数值和时间窗 | |
| 一次手动复读或对照 | |
| 近似假设、缺测与解释 | |

观察进程数时，`pids.current` 表示瞬时任务量，`pids.events.max` 是触及上限的累计事件。观察 I/O 时，复读组内和系统级的 PSI，检查局部等待是否被整个机器的活动稀释。进程结束后其 procfs 路径会消失，先截图或保存运行期的报告证据。
