"""从已记录的证据生成可复核的实验报告。"""
from typing import Any


def markdown(lab: dict[str, Any]) -> str:
    lines = [f"# 实验：{lab['name']}", "", "## 现象", "",
             f"- 状态：{lab['status']}", f"- cgroup：{lab.get('cgroup') or '未建立'}"]
    if lab.get("note"):
        lines.append(f"- 执行记录：{lab['note']}")
    if lab.get("elapsed_s") is not None:
        lines.append(f"- 运行时长：{lab['elapsed_s']:.1f} 秒")
    alarm = lab.get("alarm")
    lines.extend(("", "## 原因与证据", ""))
    if alarm:
        lines.extend((alarm["conclusion"], "", f"首次诊断延迟：{lab['delay_s']:.1f} 秒", "",
                      "| 路径 | 字段 | 数值 | 采样窗（秒） |", "| --- | --- | --- | --- |"))
        for item in alarm["evidence"]:
            lines.append(f"| {item['path']} | {item['field']} | {item['value']} {item['unit']} | {item['window_s']:.1f} |")
        lines.extend(("", "## 验证方式", "", *(f"- {tip}" for tip in alarm["suggest"])))
    else:
        lines.extend(("本次运行没有取得满足规则的证据。", "", "## 验证方式", "",
                      "复核实验日志及 doctor 能力矩阵，再查看对应内核字段是否可读。"))
    return "\n".join(lines) + "\n"
