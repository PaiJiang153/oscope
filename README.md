# OScope

面向 openEuler 24.03 LTS 的 Linux 系统观测与证据归因工具。OScope 读取 procfs、PSI 和 cgroup v2，通过原始字段、观测数值和时间窗解释异常。项目面向 2026 年操作系统设计赛华东区域赛 OS 应用开发方向。

## 快速开始

需要 Linux、Python 3.10+。Windows 可运行单元测试和离线回放。

```bash
git clone https://github.com/PaiJiang153/oscope.git
cd oscope
python3 -m venv .venv
source .venv/bin/activate
python -m pip install '.[test,bench]'
python -m oscope doctor
python -m oscope top
python -m oscope run
```

Ubuntu 22.04 若没有 venv 组件，执行 `sudo apt install python3-venv`。建议从自己的 Linux 用户目录运行项目。

浏览器打开 [本机面板](http://127.0.0.1:8000/)。面板显示五分钟趋势、进程排行、诊断证据和教学实验。静态资源随安装包提供，浏览器可离线加载。

- 用 `python -m oscope run --record results/live.jsonl` 录制采样。
- 用 `python -m oscope replay results/live.jsonl --port 8001` 在独立端口回放。
- 用 `python -m oscope lab mem_leak` 启动实验。内核隔离前提见下方实验手册。

## 文档与验收

- [系统设计](docs/design.md)
- [功能与性能测试](docs/test.md)
- [教学实验手册](docs/lab.md)
- [演示流程](docs/demo.md)
- [3 分钟演示视频](https://github.com/PaiJiang153/oscope/releases/download/v0.2.0/oscope-demo.mp4)
- [Ubuntu 内核实录回放](demo/)
- [Linux 验收记录](https://github.com/PaiJiang153/oscope/actions)

```bash
make check PYTHON=python
make bench PYTHON=python
```

代码使用 Apache-2.0，文档使用 CC BY-SA 4.0。ECharts 依其上游许可随项目分发。具体来源、版本及 AI 辅助范围见系统设计。
