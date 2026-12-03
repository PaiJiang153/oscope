# OScope

面向 openEuler 24.03 LTS 的系统观测与诊断工具。当前版本完成 M1 采集器，暂未实现告警、面板、存储和教学实验。

## 从源码运行

需要 Python 3.10+。在 openEuler 24.03 LTS 或 Ubuntu 22.04 上进入项目目录：

    python3 -m oscope doctor
    python3 -m oscope top --limit 15

doctor 显示实际可读的内核接口。top 间隔采样两次，按进程 CPU 占用排序。采集需要 Linux；在 Windows 上直接运行 doctor 仍可检查支持情况，top 需要 WSL 或 Linux 虚拟机。

## 测试

    python3 -m unittest discover -s tests -v
    make check

详见 [采集设计](docs/design.md)。比赛正式评测和 openEuler 实机验证尚未完成。
