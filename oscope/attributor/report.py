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


def diagnostic_bundle(health: dict[str, Any], overview: list[dict[str, Any]],
                      signals: list[dict[str, Any]], alarms: list[dict[str, Any]],
                      processes: list[dict[str, Any]]) -> str:
    """将当前运行环境、趋势摘要、统计信号、证据链与 Top 进程打包为完整 Markdown 排障报告。"""
    import time

    caps = health.get("capabilities") or {}
    ts_str = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(health.get("sample_wall") or time.time()))
    lines = [
        "# OScope 系统诊断快照报告",
        "",
        f"- 导出时间：{ts_str}",
        f"- 运行模式：{health.get('mode', 'unknown')}",
        f"- 操作系统：{caps.get('os', '未知')}（内核 `{caps.get('kernel', '未知')}`）",
        f"- 观测能力：cgroup v2={'就绪' if caps.get('cgroup_v2') else '不可用'} · "
        f"schedstat={'就绪' if caps.get('schedstat') else '降级'} · "
        f"在采进程 {health.get('process_count', 0)} 个",
    ]
    if health.get("collect_ms") is not None:
        rss_mib = (health["self_rss_kib"] / 1024) if health.get("self_rss_kib") else 0.0
        cpu_str = f"{health['self_cpu_pct']:.2f}%" if health.get("self_cpu_pct") is not None else "—"
        lines.append(
            f"- 自身开销：单轮采集 {health['collect_ms']:.1f} ms · 检入 {health.get('ingest_ms') or 0:.1f} ms · "
            f"CPU {cpu_str} · RSS {rss_mib:.1f} MiB"
        )

    lines.extend(("", "## 近 5 分钟系统资源摘要", ""))
    if overview:
        cpus = [s["cpu_pct"] for s in overview if s.get("cpu_pct") is not None]
        mems = [s["mem_avail_kib"] for s in overview if s.get("mem_avail_kib") is not None]
        psi_c = [s["psi_cpu10"] for s in overview if s.get("psi_cpu10") is not None]
        psi_m = [s["psi_mem10"] for s in overview if s.get("psi_mem10") is not None]
        psi_i = [s["psi_io10"] for s in overview if s.get("psi_io10") is not None]
        lines.extend((
            "| 指标 | 最新值 | 窗口统计 |",
            "| --- | --- | --- |",
            f"| CPU 使用率 | {f'{cpus[-1]:.1f}%' if cpus else '—'} | "
            f"{f'均值 {sum(cpus)/len(cpus):.1f}% / 峰值 {max(cpus):.1f}%' if cpus else '—'} |",
            f"| 可用内存 | {f'{mems[-1]/1024:.0f} MiB' if mems else '—'} | "
            f"{f'最低 {min(mems)/1024:.0f} MiB' if mems else '—'} |",
            f"| CPU / MEM / IO PSI (avg10) | "
            f"{f'{psi_c[-1]:.1f}%' if psi_c else '—'} / {f'{psi_m[-1]:.1f}%' if psi_m else '—'} / {f'{psi_i[-1]:.1f}%' if psi_i else '—'} | "
            f"峰值 {f'{max(psi_c):.1f}%' if psi_c else '—'} / {f'{max(psi_m):.1f}%' if psi_m else '—'} / {f'{max(psi_i):.1f}%' if psi_i else '—'} |",
        ))
    else:
        lines.append("暂无系统时间序列样本。")

    lines.extend(("", f"## 根因诊断证据链（共 {len(alarms)} 条）", ""))
    if alarms:
        for idx, alarm in enumerate(alarms[:20], 1):
            target = f"PID {alarm['pid']} ({alarm.get('comm') or 'unknown'})" if alarm.get("pid") else "全局"
            lines.extend((
                f"### {idx}. [{alarm['severity'].upper()}] {alarm['type']} · {target}（置信度 {int(alarm['confidence']*100)}%）",
                "",
                alarm["conclusion"],
                "",
                "| 内核路径 | 字段 | 观测值 | 采样窗（秒） |",
                "| --- | --- | --- | --- |",
            ))
            for item in alarm["evidence"]:
                lines.append(
                    f"| `{item['path']}` | {item['field']} | {format_value(item['value'], item['unit'])} | {item['window_s']:.1f} |"
                )
            if alarm.get("verify_cmd"):
                lines.extend(("", f"- 现场复核命令：`{alarm['verify_cmd']}`"))
            if snap := alarm.get("snapshot"):
                if snap.get("cmdline"):
                    lines.append(f"- 进程命令行：`{snap['cmdline']}`")
                if snap.get("cgroup"):
                    lines.append(f"- cgroup 路径：`{snap['cgroup']['path']}`")
            lines.append(f"- 排查建议：{' '.join(alarm.get('suggest') or [])}")
            lines.append("")
    else:
        lines.append("当前窗口内暂无满足证据条件的根因告警。")

    if signals:
        lines.extend(("", f"## 近期统计预警信号（EWMA / Winsorized CUSUM，共 {len(signals)} 条）", ""))
        for sig in signals[-15:]:
            lines.append(f"- `{sig['algorithm']}` · `{sig['field']}` = {sig['value']}%")

    lines.extend(("", "## Top 进程快照", ""))
    if processes:
        lines.extend((
            "| PID | 进程 | 状态 | CPU% | RSS (MiB) | 匿名内存 (MiB) | 调度等待% | FD |",
            "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |",
        ))
        for p in processes[:15]:
            cpu = f"{p['cpu_pct']:.1f}" if p.get("cpu_pct") is not None else "—"
            rss = f"{p['rss_kib']/1024:.1f}" if p.get("rss_kib") is not None else "—"
            anon = f"{p['anon_kib']/1024:.1f}" if p.get("anon_kib") is not None else "—"
            delay = f"{p['run_delay_pct']:.1f}" if p.get("run_delay_pct") is not None else "—"
            fd = str(p["fd_count"]) if p.get("fd_count") is not None else "—"
            lines.append(f"| {p['pid']} | `{p['comm']}` | {p['state']} | {cpu} | {rss} | {anon} | {delay} | {fd} |")
    else:
        lines.append("暂无进程快照。")
    return "\n".join(lines) + "\n"
