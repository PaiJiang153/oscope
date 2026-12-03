# 3 分钟高光演示流程

演示目标：在 180 秒内完整呈现 **“真实 openEuler 内核能力 → 一键故障注入 → 曲线标点联动 → 证据链定位根因 → 终端现场复核 `/proc` → 进程实时下钻 → 性能与算法对比 → 离线回放兜底”** 闭环。

| 时间窗 | 演示动作 | 解说要点（直击评分项） |
| --- | --- | --- |
| **00:00–00:20** | 终端运行 `python -m oscope doctor`，切换浏览器打开 `http://127.0.0.1:8000/` | 展示顶部 **openEuler 24.03 LTS + 内核版本 + PSI + cgroup v2 + schedstat** 能力徽章，强调“零侵入、纯 Python、离线 ECharts、一条命令启动” |
| **00:20–00:35** | 在面板「受控教学实验」点击启动 **匿名内存增长 (`mem_leak`)** | 解释 cgroup v2 `systemd-run --user --scope` 双层上限核验（160 MiB / 6 任务 / 50% CPU），绝不打爆宿主机 |
| **00:35–01:05** | 在「进程排行」搜索筛选实验进程，**点击该行展开实时内核明细抽屉** | 现场展示 `cmdline`、私有匿名页 `Anonymous` 实时上涨、FD 分类与所属 `cgroup` 路径；等待 ~25 秒趋势图上自动冒出告警菱形标点 |
| **01:05–01:35** | 展开右侧「诊断证据链」卡片，**点击「复制复核命令」粘贴到终端执行** | 读出结构化证据表（`/proc/PID/smaps_rollup` 起点/终点/Theil-Sen 斜率）；终端立刻输出一致的真实内核数值——证明**结论 100% 可复核，非黑盒猜测** |
| **01:35–02:05** | 展示「下载 Markdown 报告」与 `fork_bomb` / `io_jitter` / `fd_leak` / `cpu_starvation` 实测成果 | 点明 5 条根因规则对应 5 个受控教学实验全闭环：用 `pids.events.max` 抓任务数触顶、用组内 `io.pressure` 抓局部 I/O 阻塞、用 `schedstat` 区分 CPU 争抢 |
| **02:05–02:35** | 展示实测数据页（`docs/test.md`） | 亮出三张硬核成绩单：① 400 进程单轮总耗时 **27.8 ms**，Ubuntu 同机 CPU **1.89%**（优于 `node_exporter`）；② Winsorized CUSUM 毛刺误报降 **93.8%**、缓漂比固定阈值快 **2.25×**；③ 39 项自动化单测全绿 |
| **02:35–03:00** | 演示离线回放 `python -m oscope replay demo/mem_leak.jsonl --port 8001` | 展示无网环境防翻车能力与可复现仓库结构，收尾总结 |

### 现场防翻车预案

- 提前核对 `python -m oscope doctor` 输出及 `systemctl --user status` 状态；
- 若答辩现场电脑无 Linux 或无权限运行隔离实验，直接用 `python -m oscope replay demo/mem_leak.jsonl --port 8001` 启动离线回放面板，完整展示趋势标点、证据链卡片、复核命令与进程排行。
