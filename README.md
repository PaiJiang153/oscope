# OScope

**面向 openEuler 24.03 LTS 的零侵入 Linux 系统观测、证据链根因诊断与受控教学实验工具。**

> 传统监控面板只给你曲线，OScope 给你 **根因结论 + 原始内核证据链 + 现场一键复核命令**。

## 赛题与项目信息

| 字段 | 内容 |
| --- | --- |
| **项目名称** | OScope — 面向 openEuler 的零侵入系统观测、证据归因与受控教学实验工具 |
| **选题方向** | OS应用开发 |
| **题目内容** | 面向 openEuler 24.03 LTS 设计并实现零侵入 Linux 系统观测、基于 `/proc` / PSI / `schedstat` / `cgroup v2` 的多维根因证据归因与五项受控操作系统教学实验系统 |
| **参赛高校与队伍** | 上海应用技术大学 · `π队`（队伍 ID：`T2026102599913640`） |
| **项目演示视频** | [百度网盘（oscope-demo.mp4）](https://pan.baidu.com/s/10fwYJp2OD9gyZq_MICJ2xw?pwd=i8jh)（提取码：`i8jh`） · [Google Drive 备用链接](https://drive.google.com/file/d/1QeDxF6MbYQwO7IdB0RwPNo1e_GsHaPrR/view?usp=sharing) · 仓库内置录像 [demo/oscope-demo.mp4](demo/oscope-demo.mp4) |

本项目面向 **2026 全国大学生计算机系统能力大赛 · 操作系统设计赛（华东区域赛 · OS应用开发方向）**，全栈纯 Python 实现，零外部数据库/消息队列/Node 构建链，静态图表本地离线加载，一条命令即可在 openEuler 24.03 LTS 与 Ubuntu 22.04 上运行完整闭环。

![OScope 在 openEuler 24.03 LTS 上的实机观测与证据归因面板](docs/panel-openeuler.png)

---

## 核心亮点

| 维度 | OScope 方案 | 相比传统监控工具的优势 |
| --- | --- | --- |
| **零侵入内核观测** | 直接解析 `/proc`、PSI（`/proc/pressure/*`）、`schedstat`、`smaps_rollup` 与 `cgroup v2` | 无需内核模块或侵入式埋点；普通用户即可跑通核心功能，缺失接口自动降级 |
| **双层统计 + 证据归因** | 统计预检（EWMA + MAD & Winsorized 限幅 CUSUM）联动 5 条独立纯函数根因规则 | 既抓突跳又抓缓漂；同分母下毛刺误报较经典 CUSUM 降低 **95.4%**（413→19 / 9,500），每条告警强制携带真实内核路径、数值、时间窗与复核命令 |
| **全规则受控教学实验** | 基于 `systemd-run --user --scope` + `cgroup v2` 的 5 个一键隔离实验 | 严格双层核验 `MemoryMax`/`TasksMax`/`CPUQuota`/`io.max` 与硬超时，自动生成「现象—证据—复核」Markdown 报告 |
| **极低观测开销** | `stat` 第 24 列直算 RSS（免读 `status`）+ 内核线程/跨用户跳过 + SQLite WAL 长连接 | **openEuler 24.03 LTS (KVM)** 60s 实测单核 CPU **1.94%**、RSS **52.59 MiB**；400 进程单轮总耗时 **23.3 ms** |
| **一键留证与离线回放** | 内置 `GET /api/export` 完整 Markdown 排障快照导出 + JSONL 录制回放 + 本地 ECharts 5.6.0 | 无外网环境下仍可完整复现“故障注入 → 曲线标点 → 证据归因 → 进程下钻 → 报告导出”全流程 |

---

## 系统架构

```mermaid
flowchart LR
    K["Linux 内核接口\nprocfs / PSI / cgroup v2"] --> C["collector\n轮转采集 / PID+starttime 防复用\n内核线程过滤"]
    C --> S["store\nSQLite WAL 长连接\n原始样本 + 分钟级归档 + 信号库"]
    C --> D["detector\nEWMA+MAD / Winsorized CUSUM\n五条独立根因规则"]
    D --> A["attributor\n强制证据链 + 进程快照\n现场复核命令 + 报告生成"]
    A --> S
    S --> W["FastAPI + 离线 ECharts 面板\n曲线标点 / 进程下钻 / 报告导出"]
    L["labs\ncgroup v2 五项受控教学实验"] --> K
    C --> R["JSONL 录制与离线回放"]
    R --> D
```

---

## 快速开始

环境要求：Linux（推荐 **openEuler 24.03 LTS** 或 **Ubuntu 22.04+**），Python ≥ 3.10。Windows 可直接运行单元测试与离线回放面板。

```bash
git clone https://github.com/PaiJiang153/oscope.git
cd oscope
python3 -m venv .venv
source .venv/bin/activate
python -m pip install '.[test,bench]'

# 1. 探测当前内核与观测接口能力矩阵
python -m oscope doctor

# 2. 终端快速查看进程 CPU / RSS / FD / 调度等待排行
python -m oscope top

# 3. 一条命令启动采集、检测归因与离线 Web 面板
python -m oscope run
```

浏览器访问 **[http://127.0.0.1:8000/](http://127.0.0.1:8000/)** 即可查看：
- 顶部 OS/内核能力徽章、5 分钟趋势图与告警/统计异常标点联动；
- 可展开的诊断证据链卡片（含结构化证据表、进程命令行/祖先链/cgroup 快照、一键复制 `/proc` 复核命令）；
- 支持搜索过滤与点击展开实时内核明细的进程排行榜；
- 5 个 cgroup v2 受控教学实验一键启动与 Markdown 报告下载。

### 常用命令速查

```bash
# 录制实时采样用于离线分析或回放复现
python -m oscope run --record results/live.jsonl

# 在独立端口离线回放已有录制文件（重新运行全部检测与归因规则）
python -m oscope replay demo/mem_leak.jsonl --port 8001

# 命令行启动隔离教学实验并保存 Markdown 报告
# 支持: mem_leak | fork_bomb | io_jitter | fd_leak | cpu_starvation
python -m oscope lab mem_leak --output results/mem_leak.md

# 运行编译检查、40 项单元测试与多维度基准对比
make check PYTHON=python
make bench PYTHON=python
python -m scripts.bench_profile
python -m scripts.bench_diagnosis
```

---

## 核心实测摘要

- **openEuler 24.03 LTS（4 vCPU KVM，内核 `6.6.0-28.0.0.34.oe2403.x86_64`）实测结果**：
  - **自身资源开销（60.32s 独立测量）**：平均单核 CPU **`1.94%`**（< 5% 门槛），峰值 RSS **`52.59 MiB`**（< 80 MiB 门槛）；40 项单元测试 **100% 通过**；
  - **`mem_leak`（匿名内存增长）**：**25.6 秒**产出 `/proc/PID/smaps_rollup` 证据（`Anonymous` 净增 50.2 MiB，斜率 120.4 MiB/min，教学 25s 窗）；
  - **`fork_bomb`（任务数限额）**：**0.7 秒**产出 `pids.events.max` 触顶证据；
  - **`io_jitter`（同步写与 I/O 压力）**：**4.6 秒**产出组内 `io.pressure`（峰值 **71.36%**）+ `state=D` 100% 证据，核对 `io.max` 2 MiB/s 限额；
  - **`fd_leak`（管道描述符泄漏）**：**15.8 秒**产出 `/proc/PID/fd` 证据（`pipe` 占比 **96%**，FD 从 7 增至 83，斜率 299.7/min）；
  - **`cpu_starvation`（CPU 调度争抢）**：**3.7 秒**产出 `/proc/PID/schedstat` 证据（同一 2s 窗内等待 **82.16%**、在核 **10.05%**）。
- **同机工具与高进程开销对比**：Ubuntu 22.04 60.39s 同机相对开销：OScope **1.888%**（49.67 MiB）、`node_exporter` 4.339%（21.22 MiB）、`Netdata` 1.076%（47.97 MiB）；400 进程 30 轮剖析单轮均值 **23.332 ms**（采集 21.263 ms / 91.1%）；563 进程重载桌面机单轮采集由 118.2 ms 降至 **23.2–33.1 ms**（CPU **2.1%–2.6%**）。
- **同分母算法对照与 25 次正负例诊断评测**：固定种子 100 次试验、同分母 `9,500` 负样本点下，Winsorized 限幅 CUSUM 将毛刺误报由经典 CUSUM 的 `413/9,500` 降至 **`19/9,500`（-95.4%）**、正常误报由 `129/9,500` 降至 **`16/9,500`（-87.6%）**，缓漂首检 `18.0s` 较固定阈值 `40.5s` 快 **2.25×**；5 类场景 × 5 次 = 25 次正负例引擎评测正例 **`10/10`** 命中、负例（含正常高计算与内存涨后回落）**`0/15` 零误报**（另附 [双人盲测记录表](docs/measurements/blind-test-sheet.md)）。

---

## 文档与验收材料

- **[系统架构与核心设计](docs/design.md)** — 分层架构、内核接口机理、统计检测与归因模型、SQLite 双时钟归档与安全边界
- **[功能测试与性能评测](docs/test.md)** — 40 项单测矩阵、开销对比、400 进程耗时剖析、同分母检测器评测、25 次正负例评测与 openEuler 实测记录
- **[操作系统课程实验手册](docs/lab.md)** — 5 个受控隔离实验的内核原理、openEuler 配置、手动交叉复核命令、课堂探究任务与实验报告模板
- **[端到端功能演示指南](docs/demo.md)** — 功能演示路径、原始计数手算复核步骤与离线回放命令
- **[技术常见问题（FAQ）](docs/faq.md)** — 采样机制、算法选型、隔离边界与工程实现说明
- **[项目介绍演示文稿](docs/OScope-项目介绍.pptx)** — 系统架构、算法与性能对比及实机演示概览
- **[AI 辅助工具使用说明](docs/ai-usage.md)** — 工具模型、使用场景与人工复核记录
- **[实机演示视频（百度网盘）](https://pan.baidu.com/s/10fwYJp2OD9gyZq_MICJ2xw?pwd=i8jh)**（提取码：`i8jh`） · **[Google Drive](https://drive.google.com/file/d/1QeDxF6MbYQwO7IdB0RwPNo1e_GsHaPrR/view?usp=sharing)** · **[仓库录像](demo/oscope-demo.mp4)** · **[公开回放样本](demo/)** · **[公开实测数据](docs/measurements/)** · **[GitHub Actions 验收记录](https://github.com/PaiJiang153/oscope/actions)**

---

## 开源许可与致谢

- 源代码采用 **Apache-2.0** 许可（见 [LICENSE](LICENSE)）；文档采用 **CC BY-SA 4.0** 许可。
- 图表组件 Apache ECharts 5.6.0 按其上游许可随包离线分发（见 `web/ECHARTS-LICENSE.txt` 与 `web/ECHARTS-NOTICE.txt`）。
- 初始基线来源、第三方组件授权及 AI 辅助开发声明详见 [系统设计文档第 9–10 节](docs/design.md#9-ai-辅助工具使用说明) 与 [AI 辅助使用与交互记录](docs/ai-usage.md)。
