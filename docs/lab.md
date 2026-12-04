# OScope 操作系统课程教学实验手册

本手册配套高校《操作系统》课程与 openEuler 系统实践教学，围绕 **虚拟内存管理、进程创建与资源隔离、块设备 I/O 与回写、VFS 文件描述符表、CFS 进程调度** 五大核心知识点，提供 5 个安全隔离、一键可复现、可手动交叉核验内核字段的教学实验。

---

## 1. 实验前置环境检查

普通非 root 用户即可运行系统采样；启动隔离教学实验需要满足三项条件：
1. Linux 内核启用 **cgroup v2** 统一层级；
2. 存在可访问的 **systemd 用户会话**（`systemctl --user status`）；
3. 父层级已向用户会话委派对应控制器（`memory`、`pids`，I/O 实验需 `io`，CPU 争抢实验需 `cpu`）。

```bash
python -m oscope doctor           # 检查 /proc、PSI、cgroup v2 能力矩阵
systemctl --user status           # 检查 systemd 用户会话是否活跃
```

### openEuler 24.03 LTS 云镜像配置指南

openEuler 24.03 LTS 官方 x86_64 云镜像默认挂载 cgroup v1 且关闭 PSI，按以下步骤启用完整实验能力：

1. **开启 cgroup v2 与 PSI**：在 `/etc/default/grub` 的 `GRUB_CMDLINE_LINUX` 中追加：
   ```text
   systemd.unified_cgroup_hierarchy=1 psi=1
   ```
   执行 `sudo grub2-mkconfig -o /boot/grub2/grub.cfg` 并重启，重启后运行 `python -m oscope doctor` 确认 `cgroup v2` 与三类 `PSI` 均可用。
2. **启用 systemd 用户会话与控制器委派**：
   ```bash
   sudo mkdir -p /etc/systemd/system/user@.service.d
   cat <<'EOF' | sudo tee /etc/systemd/system/user@.service.d/oscope.conf
   [Service]
   Environment=XDG_RUNTIME_DIR=/run/user/%i
   Delegate=cpu memory pids io
   IOAccounting=yes
   EOF
   sudo systemctl daemon-reload
   sudo loginctl enable-linger "$(id -un)"
   sudo systemctl restart "user@$(id -u).service"
   ```
3. **SSH 终端环境变量**（若非本地桌面登录）：
   ```bash
   export XDG_RUNTIME_DIR="/run/user/$(id -u)"
   export DBUS_SESSION_BUS_ADDRESS="unix:path=$XDG_RUNTIME_DIR/bus"
   ```

---

## 2. 安全隔离约束（防止资源耗尽）

所有实验均通过 `systemd-run --user --scope` 运行在独立的 `oscope-lab-<id>.scope` 中，并在真正分配资源前执行**双层内核上限核验**：

| 安全维度 | 强制上限 | 兜底保护机制 |
| --- | --- | --- |
| 内存上限 | `MemoryMax = 160 MiB` | `worker()` 启动先回读 `memory.max` 核验生效 |
| 任务数上限 | `TasksMax = 6` | 杜绝传统真 fork 炸弹，`worker()` 先核验 `pids.max` |
| CPU 配额 | `CPUQuota = 50%` | 防止单实验打满宿主机所有核 |
| 写带宽上限（`io_jitter`） | `IOWriteBandwidthMax = 2 MiB/s` | 写入前核验 `io.max` 中 `wbps` 实际生效，结束自动删临时文件 |
| 双重硬超时与清理 | systemd `RuntimeMaxSec` + 服务侧硬超时 | 超时或服务关闭时执行 `systemctl --user stop` + `SIGKILL` 清理整组 |

---

## 3. 五项受控教学实验详解

启动监控服务后，可通过 Web 面板「受控教学实验」一键触发，或在另一终端执行 `python -m oscope lab <name> --output <report.md>`：

```bash
# 终端 1：启动观测与面板（I/O 实验若 /tmp 为 tmpfs，可加 --lab-dir "$PWD" 指向本地磁盘）
python -m oscope run --lab-dir "$PWD"

# 终端 2：按需运行任一实验并保存自动生成的 Markdown 报告
python -m oscope lab mem_leak --output results/mem_leak.md
python -m oscope lab fork_bomb --output results/fork_bomb.md
python -m oscope lab io_jitter --output results/io_jitter.md
python -m oscope lab fd_leak --output results/fd_leak.md
python -m oscope lab cpu_starvation --output results/cpu_starvation.md
```

---

### 实验一：`mem_leak` — 虚拟内存、按需调页与堆匿名页泄漏

- **对应 OS 知识点**：虚拟地址空间、缺页异常（Demand Paging）、私有匿名页（Anonymous）与文件页缓存（Page Cache）的区别。
- **负载行为**：子进程每 0.5 秒申请 `1 MiB` 字节数组并按 4 KiB 页步长写入触发缺页（上限 80 MiB，约 42 秒），使 `Anonymous` 持续增长。
- **预期现象**：运行约 **25~26 秒**，面板趋势图出现告警标点，诊断栏报出 `memory_leak`，给出起点、终点、Theil-Sen 斜率与窗口长度。
- **手动交叉复核命令**（实验运行期间在终端执行）：
  ```bash
  grep -E '^(Rss|Pss|Anonymous|Shared_Clean):' /proc/<PID>/smaps_rollup
  ```
- **思考题**：
  1. 为什么实验中 `bytearray(1024*1024)` 之后还必须执行 `block[::4096] = ...`？
     > *参考解析*：Linux 采用按需调页（Lazy Allocation），仅调用 `malloc`/`mmap` 只会增加虚拟内存 `VmSize`，直到首次写访问触发 Minor Page Fault 后内核才真正分配物理页帧并计入 `Rss` 与 `Anonymous`。
  2. 为什么 OScope 用 `smaps_rollup.Anonymous` 而不是 `/proc/meminfo` 的 `MemFree` 来判定内存泄漏？
     > *参考解析*：Linux 会主动利用空闲内存做文件缓存（Page Cache），`MemFree` 降低通常是健康的缓存命中，而非泄漏；只有进程级私有匿名页持续单调上涨才指向未释放的堆内存。

---

### 实验二：`fork_bomb` — 进程派生与 cgroup v2 `pids` 控制器限流

- **对应 OS 知识点**：`fork`/`exec` 进程控制块（`task_struct`）创建、内核资源隔离（cgroup v2 `pids` 子系统）。
- **负载行为**：在 `pids.max=6` 的隔离组内单层尝试派生 8 个短命子进程（遇到 `EAGAIN` 即停止，严禁无界递归炸弹）。
- **预期现象**：**1 秒内**触发 `pids_limit` 告警，证据指向本组 `pids.events` 的 `max` 计数增加与 `pids.max=6`。
- **手动交叉复核命令**：
  ```bash
  cat /sys/fs/cgroup<cgroup路径>/pids.max /sys/fs/cgroup<cgroup路径>/pids.current /sys/fs/cgroup<cgroup路径>/pids.events
  ```
- **思考题**：
  1. `pids.current` 与 `pids.events` 中的 `max` 有何本质区别？
     > *参考解析*：`pids.current` 是当前瞬时存活任务数（子进程退出即下降），容易在轮询间隙被漏看；`pids.events.max` 是内核维护的累计触顶计数器，只要发生过一次 `fork()` 被拒（`EAGAIN`）就会永久递增，可作为事后归因的直接依据。

---

### 实验三：`io_jitter` — 同步回写（`fsync`）、D 态阻塞与 I/O PSI 压力

- **对应 OS 知识点**：页缓存回写（Page Cache Writeback）、不可中断睡眠态（`TASK_UNINTERRUPTIBLE` / `D` 态）、Pressure Stall Information（PSI）与块设备带宽限流（`io.max`）。
- **负载行为**：以无缓冲模式向本地块设备临时文件每次写入 `1 MiB` 并立即 `os.fsync()`（上限 48 MiB），在 `io.max` `wbps=2 MiB/s` 限速下制造持续 I/O 队列阻塞。
- **预期现象**：约 **4~10 秒**触发 `io_wait` 告警，证据包含组内 `io.pressure` `some.avg10` 飙升（openEuler 实测峰值 60.07%）及进程 `state=D` 占比 > 50%。
- **手动交叉复核命令**：
  ```bash
  cat /sys/fs/cgroup<cgroup路径>/io.max /sys/fs/cgroup<cgroup路径>/io.pressure
  awk '{print "state="$3}' /proc/<PID>/stat && cat /proc/<PID>/io
  ```
- **思考题**：
  1. 为什么在 `io_jitter` 实验时宿主机 `/proc/pressure/io` 可能不高，而 cgroup 组内 `io.pressure` 却高达 60%？
     > *参考解析*：cgroup v2 支持层级化 PSI 统计；当系统存在大量空闲核或仅某容器受 `io.max` 限速时，局部 I/O 阻塞会被全局统计稀释，而读取该分组的 `io.pressure` 能精准暴露受限任务组的真实等待比例。
  2. 为什么要求 `--lab-dir` 指向本地块设备而非 `tmpfs`？
     > *参考解析*：`tmpfs` 驻留在内存页缓存中，不经过内核块层（Block Layer），`io.max` 无法对其限速，也不会触发块设备 I/O 队列等待。

---

### 实验四：`fd_leak` — VFS 文件描述符表与句柄泄漏诊断

- **对应 OS 知识点**：虚拟文件系统（VFS）、每进程打开文件表（`files_struct`）、匿名管道（`pipe`）与 `RLIMIT_NOFILE` 限制。
- **负载行为**：在隔离组内每 0.4 秒调用 `os.pipe()` 创建一对匿名管道且暂不关闭（严格上限 120 个 FD，远低于默认 1024 上限，退出自动全部 `os.close()` 回收）。
- **预期现象**：运行约 **16~20 秒**触发 `fd_leak` 告警，证据给出 `/proc/PID/fd` 目录项总数斜率及 `pipe` 类型占比（> 70%）。
- **手动交叉复核命令**：
  ```bash
  ls -l /proc/<PID>/fd | head -n 30
  ls -l /proc/<PID>/fd | grep -c 'pipe:'
  ```
- **思考题**：
  1. 仅统计 FD 总数上涨为什么不足以断定“单一资源泄漏”？
     > *参考解析*：高并发服务正常扩容时可能同时打开多种文件、日志与连接；通过 `readlink` 分类统计确认某一特定类型（如 `socket:`、`pipe:` 或 `regular`）占比持续超过 70% 且斜率为正，能大幅降低误报并直接指明排查方向（网络连接池 vs 管道通信 vs 文件句柄）。

---

### 实验五：`cpu_starvation` — CFS 公平调度器与就绪队列争抢

- **对应 OS 知识点**：Linux 完全公平调度器（CFS）、时间片配额限流（`cpu.max` / `CPUQuota`）、调度延迟统计（`/proc/PID/schedstat`）。
- **负载行为**：在 `CPUQuota=50%` 的 cgroup scope 内，主进程与 3 个子进程（共 4 个可运行计算任务，小于 `TasksMax=6`）共同争抢 0.5 核 CPU 配额，使单任务 `on-CPU` 维持在约 10%~15%，而就绪队列等待 `run_delay / wall` 迅速超过 50%。
- **预期现象**：运行约 **4~8 秒**触发 `cpu_starvation` 告警，证据列出 `/proc/PID/schedstat` 的 `Δrun_delay_ns / Δwall_ns` 与 `Δon_cpu_ns / Δwall_ns`。
- **手动交叉复核命令**：
  ```bash
  cat /proc/<PID>/schedstat
  cat /sys/fs/cgroup<cgroup路径>/cpu.stat   # 观察 nr_throttled 与 throttled_usec 递增
  ```
- **思考题**：
  1. 为什么传统监控看到某进程 CPU 使用率只有 12% 会误以为“CPU 很闲”，而 OScope 能诊断出它是“CPU 饥饿”？
     > *参考解析*：当多个可运行任务争抢受限配额或高负载物理核时，单个任务分配到的 `on-CPU` 很低，但大量时间花在 `TASK_RUNNING` 队列里排队等待调度（`run_delay` 很高）。只有联合对比 `run_delay_pct > 30%` 与 `cpu_pct < 50%`，才能把“程序在等 CPU”与“程序在睡 I/O”彻底区分开。

---

## 4. 课堂三步式探究任务单（先预测 → 再实测 → 解释差值）

为提升操作系统课程的交互教学价值，建议教师在实验课中采用 **“预测 → 实测内核读数 → 解释差值”** 三步法，以最具反直觉教学价值的 **“两个都很慢的任务对照（正常高计算 vs CPU 调度争抢）”** 为核心课堂任务：

| 课堂步骤 | 学生活动 | 教师引导要点与参考解析 |
| --- | --- | --- |
| **Step 1 · 预测** | 告知学生两个任务都被感知为“运行变慢”：任务 A 独占核心密集计算；任务 B 与 3 个同组任务共同争抢 `CPUQuota=50%`。请学生先预测两者的 `on-CPU%` 与 `run_delay%` 区间。 | 常见误区是认为“任务慢 = CPU 使用率高”。引导学生回顾 CFS 就绪队列排队等待与实际在核执行的区别。 |
| **Step 2 · 实测与手算** | 启动 `cpu_starvation` 实验及对照高计算任务，间隔 Δt 秒两次读取同一 PID 的 `/proc/PID/schedstat` 第 1、2 列，用计算器手工计算 `Δon_cpu_ns / Δwall_ns` 与 `Δrun_delay_ns / Δwall_ns`，与 OScope 证据卡片比对。 | openEuler 24.03 LTS 实测中，任务 B 同一 2 秒窗内等待 `82.16%`、在核 `10.05%`；正常高计算任务 A 在核 `>85%`、等待 `<4%`，OScope 明确区分且对 A 不误报。 |
| **Step 3 · 解释差值** | 请学生解释两个进阶现象：① 为什么任务 B 的 `on-CPU% + run_delay%` 不严格等于 `100%`？② 如果内核关闭 `CONFIG_SCHEDSTATS`，OScope 为什么选择降级而不强行下 `cpu_starvation` 结论？ | ① 除在核与就绪排队外，进程还可能处于睡眠/阻塞（`S`/`D` 态）及 cgroup CFS 带宽限流（throttled）周期；② 无 `run_delay` 原始字段时无法证明调度争抢，必须遵守“证据不足不下结论”的工程底线。 |

---

## 5. 课程实验报告模板

学生完成实验后，可直接下载 OScope 自动生成的 Markdown 报告，并补充以下表格完成课程提交：

| 记录项 | 实验填写内容 |
| --- | --- |
| 实验名称 / 发行版 / 内核版本 | （例如：`mem_leak` / openEuler 24.03 LTS / `6.6.0-28.0.0.34.oe2403`） |
| 实验启动时间、PID 与 cgroup 路径 | |
| 现象描述与首次诊断延迟（秒） | |
| 原始内核证据（路径、字段、起点/终点、斜率、窗口） | |
| 终端手动复读命令与实际输出结果截图/粘贴 | |
| 降级情况、误差原因与内核原理解释 | |
| 思考题作答与排查修复建议 | |
