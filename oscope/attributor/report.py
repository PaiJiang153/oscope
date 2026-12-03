"""从已记录的证据生成可复核的实验报告。"""
from typing import Any


def format_value(value: Any, unit: str) -> str:
    if isinstance(value, float):
        text = f"{value:.2f}"
    else:
        text = str(value)
    if unit == "B" and isinstance(value, (int, float)) and abs(value) >= 1024 * 1024:
        return f"{text} B ({value / 1048576:.1f} MiB)"
    if unit == "KiB" and isinstance(value, (int, float)) and abs(value) >= 1024:
        return f"{text} KiB ({value / 1024:.1f} MiB)"
    return f"{text} {unit}".strip()


def markdown(lab: dict[str, Any]) -> str:
    lines = [f"# 实验：{lab['name']}", "", "## 现象", "",
             f"- 状态：{lab['status']}", f"- cgroup：{lab.get('cgroup') or '未建立'}"]
    if lab.get("pid") is not None:
        lines.append(f"- 实验进程 PID：{lab['pid']}")
    if lab.get("note"):
        lines.append(f"- 执行记录：{lab['note']}")
    if lab.get("elapsed_s") is not None:
        lines.append(f"- 运行时长：{lab['elapsed_s']:.1f} 秒")
    if io := lab.get("io_observation"):
        lines.extend(("", "## I/O 观测", "",
                      f"- 内核确认的限额：`/sys/fs/cgroup{lab['cgroup']}/io.max` · `{io['io_max']}`"))
        if writes := io.get("writes"):
            lines.append(f"- {writes['path']} 的 write_bytes 在 {writes['window_s']:.1f} 秒内"
                         f"从 {format_value(writes['start_value'], 'B')} 变为 {format_value(writes['value'], 'B')}。")
        if "peak_psi" in io:
            lines.append(f"- {io['psi_path']} 中实际读到的 some.avg10 峰值为 {io['peak_psi']:.2f}%。")
    alarm = lab.get("alarm")
    lines.extend(("", "## 原因与证据", ""))
    if alarm:
        lines.extend((alarm["conclusion"], "", f"首次诊断延迟：{lab['delay_s']:.1f} 秒", "",
                      "| 路径 | 字段 | 数值 | 采样窗（秒） |", "| --- | --- | --- | --- |"))
        for item in alarm["evidence"]:
            lines.append(f"| `{item['path']}` | {item['field']} | {format_value(item['value'], item['unit'])} | {item['window_s']:.1f} |")
        if alarm.get("verify_cmd"):
            lines.extend(("", "## 现场内核复核命令", "", "```bash", alarm["verify_cmd"], "```"))
        lines.extend(("", "## 验证与排查建议", "", *(f"- {tip}" for tip in alarm["suggest"])))
    else:
        lines.extend(("本次运行没有取得满足告警判据的证据。", "", "## 验证与排查建议", "",
                      "- 复核实验日志及 `python -m oscope doctor` 能力矩阵，检查对应内核接口是否可读。"))
    return "\n".join(lines) + "\n"
