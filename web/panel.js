"use strict";

const byId = id => document.getElementById(id);
const elem = (tag, text, className) => {
  const node = document.createElement(tag);
  if (text !== undefined && text !== null) node.textContent = String(text);
  if (className) node.className = className;
  return node;
};
const fmt = (value, unit = "", digits = 1) =>
  value === null || value === undefined ? "—" : Number(value).toFixed(digits) + unit;
const clock = wall => wall ? new Date(wall * 1000).toLocaleTimeString([], {hour12: false}) : "—";

function fmtEvidenceValue(value, unit) {
  if (typeof value === "number") {
    const base = Number.isInteger(value) ? String(value) : value.toFixed(2);
    if (unit === "B" && Math.abs(value) >= 1048576) {
      return `${(value / 1048576).toFixed(1)} MiB (${base} B)`;
    }
    if (unit === "KiB" && Math.abs(value) >= 1024) {
      return `${(value / 1024).toFixed(1)} MiB (${base} KiB)`;
    }
    return unit ? `${base} ${unit}` : base;
  }
  return unit ? `${value} ${unit}` : String(value);
}

const labels = {
  memory_leak: "匿名内存增长",
  fd_leak: "描述符泄漏",
  io_wait: "I/O 等待",
  cpu_starvation: "CPU 调度争抢",
  mem_pressure: "系统内存压力",
  pids_limit: "cgroup 任务数触顶"
};
const labNames = {
  mem_leak: "匿名内存增长",
  fork_bomb: "进程数限额",
  io_jitter: "同步写入与 I/O 压力",
  fd_leak: "管道描述符泄漏",
  cpu_starvation: "CPU 调度争抢"
};
const modes = {live: "实时", replay: "离线回放", lab: "教学观察"};
const labButtons = [...document.querySelectorAll("[data-lab]")];
const chart = globalThis.echarts?.init(byId("chart"), null, {renderer: "canvas"});

let alarmVersion = "";
let labId = null;
let currentReport = {name: "", content: ""};
let refreshing = false;
let mode = "";
let processRequest = 0;
let selectedPid = null;
let capsRendered = false;

async function api(path, method = "GET") {
  const response = await fetch("/api/" + path, {method, cache: "no-store"});
  const output = await response.json();
  if (!response.ok || !output.ok) throw new Error(output.error || "接口请求失败");
  return output.data;
}

function renderCapabilities(caps) {
  if (!caps || capsRendered) return;
  const host = byId("capabilities");
  const badges = [];
  if (caps.os) badges.push([caps.os, "ok"]);
  if (caps.kernel && caps.kernel !== "replay") badges.push(["内核 " + caps.kernel, "ok"]);
  if (caps.psi && Object.keys(caps.psi).length) {
    const enabled = Object.entries(caps.psi).filter(([, ok]) => ok).map(([k]) => k);
    badges.push([enabled.length ? "PSI: " + enabled.join("/") : "PSI 不可用", enabled.length ? "ok" : "warn"]);
  }
  if ("cgroup_v2" in caps && caps.kernel !== "replay") {
    badges.push([caps.cgroup_v2 ? "cgroup v2 (" + (caps.controllers?.length || 0) + " 控制器)" : "cgroup v2 不可用",
      caps.cgroup_v2 ? "ok" : "warn"]);
  }
  if ("schedstat" in caps && caps.kernel !== "replay") {
    badges.push([caps.schedstat ? "schedstat 就绪" : "schedstat 降级(ticks)", caps.schedstat ? "ok" : "warn"]);
  }
  host.replaceChildren(...badges.map(([text, cls]) => elem("span", text, "badge " + cls)));
  capsRendered = true;
}

function nearestSample(samples, wall) {
  if (!samples.length) return null;
  let best = samples[0];
  let diff = Math.abs(best.wall - wall);
  for (const s of samples) {
    const d = Math.abs(s.wall - wall);
    if (d < diff) {
      best = s;
      diff = d;
    }
  }
  return diff <= 15 ? best : null;
}

function renderChart(samples, signals, alarms) {
  if (!chart) {
    byId("chart").textContent = "图表组件未加载";
    return;
  }
  const fields = [
    ["CPU 使用率", "cpu_pct", "#6ee7cf"],
    ["可用内存", "mem_avail_kib", "#a5aaff"],
    ["CPU PSI", "psi_cpu10", "#8cc0ff"],
    ["内存 PSI", "psi_mem10", "#ffa2bd"],
    ["I/O PSI", "psi_io10", "#ffca83"]
  ];
  const valueAxis = (name, unit) => ({
    type: "value", name, nameTextStyle: {color: "#9cb0c4"},
    axisLabel: {color: "#9cb0c4", formatter: "{value}" + unit},
    splitLine: {lineStyle: {color: "#223344"}}
  });
  const xLabels = samples.map(s => clock(s.wall));
  const alarmPoints = [];
  for (const alarm of alarms.slice(0, 12)) {
    const match = nearestSample(samples, alarm.ts);
    if (!match) continue;
    const idx = samples.indexOf(match);
    alarmPoints.push({
      name: labels[alarm.type] || alarm.type,
      coord: [idx, match.cpu_pct ?? 0],
      value: (labels[alarm.type] || alarm.type) + (alarm.pid ? ` (PID ${alarm.pid})` : ""),
      symbol: "diamond",
      symbolSize: 12,
      itemStyle: {color: alarm.severity === "critical" ? "#ff5c7c" : "#ffca83"}
    });
  }
  const signalPoints = [];
  for (const sig of signals.slice(-12)) {
    const match = nearestSample(samples, sig.wall);
    if (!match) continue;
    const idx = samples.indexOf(match);
    signalPoints.push({
      name: sig.algorithm,
      coord: [idx, match.cpu_pct ?? 0],
      value: `${sig.algorithm} · ${sig.field}=${sig.value}%`,
      symbol: "circle",
      symbolSize: 8,
      itemStyle: {color: sig.algorithm === "CUSUM" ? "#b6baff" : "#6ee7cf"}
    });
  }

  chart.setOption({
    color: fields.map(field => field[2]),
    animation: false,
    aria: {enabled: true},
    legend: {bottom: 6, textStyle: {color: "#9cb0c4"}},
    tooltip: {trigger: "axis", confine: true},
    grid: {left: 58, right: 66, top: 42, bottom: 60},
    xAxis: {
      type: "category", data: xLabels, boundaryGap: false,
      axisLabel: {color: "#9cb0c4"},
      splitLine: {show: false}
    },
    yAxis: [valueAxis("CPU / PSI", "%"), valueAxis("内存 (MiB)", "")],
    series: fields.map(([name, field], idx) => ({
      name, type: "line", showSymbol: samples.length < 3, smooth: false,
      yAxisIndex: field === "mem_avail_kib" ? 1 : 0,
      data: samples.map(sample => {
        const value = sample[field];
        return value === null || value === undefined ? null :
          field === "mem_avail_kib" ? Math.round(value / 1024) : Number(value.toFixed(2));
      }),
      ...(idx === 0 ? {markPoint: {label: {show: false}, data: [...signalPoints, ...alarmPoints]}} : {})
    }))
  });
}

function buildEvidenceTable(evidenceList) {
  const table = elem("table", null, "ev-table");
  const thead = elem("thead");
  const headRow = elem("tr");
  for (const text of ["内核路径", "字段", "观测值", "窗口"]) headRow.append(elem("th", text));
  thead.append(headRow);
  const tbody = elem("tbody");
  for (const item of evidenceList) {
    const tr = elem("tr");
    const pathCell = elem("td");
    pathCell.append(elem("code", item.path));
    const valParts = [fmtEvidenceValue(item.value, item.unit)];
    if (item.start_value !== null && item.start_value !== undefined) {
      valParts.push("起点 " + fmtEvidenceValue(item.start_value, item.unit));
    }
    if (item.slope_per_min !== null && item.slope_per_min !== undefined) {
      valParts.push("斜率 " + fmtEvidenceValue(item.slope_per_min, item.unit) + "/min");
    }
    tr.append(pathCell, elem("td", item.field), elem("td", valParts.join(" · ")),
      elem("td", fmt(item.window_s, "s")));
    tbody.append(tr);
  }
  table.append(thead, tbody);
  return table;
}

function buildVerifyBox(cmd) {
  const box = elem("div", null, "verify-box");
  box.append(elem("code", cmd));
  const btn = elem("button", "复制复核命令", "copy-btn");
  btn.type = "button";
  btn.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(cmd);
      btn.textContent = "已复制";
      setTimeout(() => { btn.textContent = "复制复核命令"; }, 1600);
    } catch {
      btn.textContent = "请手动复制";
    }
  });
  box.append(btn);
  return box;
}

function renderAlarms(alarms) {
  const version = alarms.map(a => a.id).join(",");
  if (version === alarmVersion && byId("alarm-count").textContent) return;
  const parent = byId("alarm-list");
  const open = new Set([...parent.querySelectorAll("details[open]")].map(x => x.dataset.alarm));
  const fragment = document.createDocumentFragment();
  alarms.forEach((alarm, index) => {
    const details = elem("details");
    details.open = open.has(alarm.id) || (open.size === 0 && index === 0);
    details.dataset.alarm = alarm.id;
    const summary = elem("summary");
    const head = elem("div", null, "alarm-head");
    const sevClass = alarm.severity === "critical" ? "badge crit" : "badge warn";
    head.append(
      elem("span", alarm.severity === "critical" ? "严重" : "告警", sevClass),
      elem("strong", labels[alarm.type] || alarm.type, "alarm-type " + alarm.severity),
      elem("span", `置信 ${Math.round((alarm.confidence || 0) * 100)}%`, "badge")
    );
    const metaText = [clock(alarm.ts), modes[alarm.scope], alarm.pid ? `PID ${alarm.pid}${alarm.comm ? " (" + alarm.comm + ")" : ""}` : "全局"].filter(Boolean).join(" · ");
    summary.append(head, elem("span", metaText, "alarm-meta"));
    details.append(summary, elem("p", alarm.conclusion), buildEvidenceTable(alarm.evidence));
    if (alarm.verify_cmd) details.append(buildVerifyBox(alarm.verify_cmd));
    details.append(elem("p", "排查建议：" + alarm.suggest.join(" ")));
    if (alarm.snapshot) {
      const snap = elem("div", null, "snap-block");
      if (alarm.snapshot.cmdline) snap.append(elem("p", "命令行：" + alarm.snapshot.cmdline));
      if (alarm.snapshot.status?.Threads) {
        const swap = alarm.snapshot.status.VmSwap ?? 0;
        snap.append(elem("p", `线程数：${alarm.snapshot.status.Threads} · Swap：${swap} KiB`));
      }
      if (alarm.snapshot.ancestry?.length) {
        snap.append(elem("p", "进程链：" + alarm.snapshot.ancestry.map(p => `${p.comm}(${p.pid})`).join(" ← ")));
      }
      if (alarm.snapshot.cgroup) {
        const group = alarm.snapshot.cgroup;
        snap.append(elem("p", "cgroup：" + group.path));
        const fields = elem("ul");
        for (const [key, value] of Object.entries(group.fields)) {
          fields.append(elem("li", `${key}: ${value.replace(/\n/g, " | ")}`));
        }
        snap.append(fields);
      }
      if (snap.childNodes.length) details.append(snap);
    }
    fragment.append(details);
  });
  if (!alarms.length) fragment.append(elem("p", "暂无满足证据条件的诊断。", "empty"));
  parent.replaceChildren(fragment);
  byId("alarm-count").textContent = alarms.length + " 条";
  alarmVersion = version;
}

async function openProcessDetail(pid) {
  const drawer = byId("proc-detail");
  if (selectedPid === pid && !drawer.hidden) {
    selectedPid = null;
    drawer.hidden = true;
    renderProcesses().catch(showError);
    return;
  }
  selectedPid = pid;
  drawer.hidden = false;
  drawer.replaceChildren(elem("p", `正在读取 PID ${pid} 的内核实时快照…`, "muted"));
  try {
    const data = await api("processes/" + pid);
    const head = elem("div", null, "drawer-head");
    head.append(elem("strong", `PID ${data.pid} (${data.comm}) · 状态 ${data.state} · CPU 来源 ${data.cpu_source || "—"}`));
    const closeBtn = elem("button", "关闭", "copy-btn");
    closeBtn.type = "button";
    closeBtn.addEventListener("click", () => { selectedPid = null; drawer.hidden = true; });
    head.append(closeBtn);

    const grid = elem("div", null, "drawer-grid");
    const c1 = elem("div", null, "drawer-card");
    c1.append(elem("h3", "进程与内存细分 (smaps_rollup)"));
    c1.append(elem("p", "命令行：" + (data.snapshot?.cmdline || "内核线程或无权限")));
    const d = data.details || {};
    c1.append(elem("p", `RSS：${fmt(data.rss_kib == null ? null : data.rss_kib / 1024, " MiB")} · Anonymous：${fmt(d.anon_kib == null ? null : d.anon_kib / 1024, " MiB")}`));
    c1.append(elem("p", `PSS：${fmt(d.pss_kib == null ? null : d.pss_kib / 1024, " MiB")} · Shared_Clean：${fmt(d.shared_clean_kib == null ? null : d.shared_clean_kib / 1024, " MiB")}`));
    if (data.snapshot?.status?.Threads) {
      c1.append(elem("p", `Threads：${data.snapshot.status.Threads} · VmSwap：${data.snapshot.status.VmSwap ?? 0} KiB`));
    }

    const c2 = elem("div", null, "drawer-card");
    c2.append(elem("h3", "I/O 与文件描述符 (/proc/PID/fd)"));
    c2.append(elem("p", `累计读取：${d.read_bytes != null ? fmtEvidenceValue(d.read_bytes, "B") : "无权限或不可用"}`));
    c2.append(elem("p", `累计写入：${d.write_bytes != null ? fmtEvidenceValue(d.write_bytes, "B") : "无权限或不可用"}`));
    if (d.fd) {
      c2.append(elem("p", `FD 总计 ${d.fd.total}：socket ${d.fd.socket} / pipe ${d.fd.pipe} / regular ${d.fd.regular} / anon_inode ${d.fd.anon_inode}`));
    } else {
      c2.append(elem("p", "FD 明细：无权限或内核线程"));
    }

    const c3 = elem("div", null, "drawer-card");
    c3.append(elem("h3", "进程链与 cgroup v2"));
    if (data.snapshot?.ancestry?.length) {
      c3.append(elem("p", data.snapshot.ancestry.map(p => `${p.comm}(${p.pid})`).join(" ← ")));
    }
    if (data.snapshot?.cgroup) {
      c3.append(elem("p", "分组：" + data.snapshot.cgroup.path));
      const ul = elem("ul");
      for (const [k, v] of Object.entries(data.snapshot.cgroup.fields)) {
        ul.append(elem("li", `${k}: ${v.replace(/\n/g, " | ")}`));
      }
      c3.append(ul);
    } else {
      c3.append(elem("p", "cgroup 信息：未读取或回放模式"));
    }
    grid.append(c1, c2, c3);
    drawer.replaceChildren(head, grid);
  } catch (err) {
    drawer.replaceChildren(elem("p", "读取进程详情失败：" + err.message, "muted"));
  }
}

async function renderProcesses() {
  const request = ++processRequest;
  const query = encodeURIComponent(byId("proc-filter").value.trim());
  const result = await api(`processes?sort=${byId("sort").value}&limit=20&q=${query}`);
  if (request !== processRequest) return;
  const rows = result.map(item => {
    const row = elem("tr", null, "clickable" + (selectedPid === item.pid ? " selected" : ""));
    const values = [
      item.pid, item.comm, item.state, fmt(item.cpu_pct, "%"),
      fmt(item.rss_kib === null ? null : item.rss_kib / 1024, " MiB"),
      fmt(item.anon_kib === null ? null : item.anon_kib / 1024, " MiB"),
      fmt(item.run_delay_pct, "%"), fmt(item.fd_count, "", 0)
    ];
    row.append(...values.map(value => elem("td", value)));
    row.addEventListener("click", () => openProcessDetail(item.pid));
    return row;
  });
  byId("proc-list").replaceChildren(...rows);
}

function showReport(name, content) {
  currentReport = {name, content};
  byId("lab-report").textContent = content;
  byId("lab-report").hidden = false;
  byId("download-report").hidden = !content;
}

function renderLabHistory(items) {
  const box = byId("lab-history");
  if (!items || !items.length) {
    box.hidden = true;
    return;
  }
  box.hidden = false;
  const pills = items.slice(0, 6).map(item => {
    const btn = elem("button", `${labNames[item.name] || item.name} (${item.status}) · ${clock(item.started)}`, "lab-pill");
    btn.type = "button";
    btn.addEventListener("click", () => {
      if (item.report) showReport(item.name, item.report);
    });
    return btn;
  });
  box.replaceChildren(elem("span", "最近记录：", "muted"), ...pills);
}

function showError(error) {
  byId("error").textContent = error.message;
  byId("error").hidden = false;
}

async function refresh() {
  if (refreshing) return;
  refreshing = true;
  try {
    const [health, samples, signals, alarms, labHistory] = await Promise.all([
      api("health"), api("overview"), api("signals"), api("alarms"), api("labs"), renderProcesses()
    ]);
    const latest = samples.at(-1) || {};
    mode = health.mode;
    renderCapabilities(health.capabilities);
    byId("status").textContent = mode === "replay" ? "离线回放" : health.sampling ? "实时采集" : "等待采样";
    byId("sample-time").textContent = "最近采样 " + clock(health.sample_wall);
    byId("cpu").textContent = fmt(latest.cpu_pct, "%");
    byId("load-hint").textContent = `1/5/15m 负载 ${fmt(latest.load1)} / ${fmt(latest.load5)} / ${fmt(latest.load15)}`;
    byId("memory").textContent = fmt(latest.mem_avail_kib == null ? null : latest.mem_avail_kib / 1024, " MiB", 0);
    byId("mem-hint").textContent = `总内存 ${fmt(latest.mem_total_kib == null ? null : latest.mem_total_kib / 1024, " MiB", 0)} · 缓存 ${fmt(latest.cached_kib == null ? null : latest.cached_kib / 1024, " MiB", 0)}`;
    byId("io").textContent = fmt(latest.psi_io10, "%");
    byId("psi-hint").textContent = `CPU PSI ${fmt(latest.psi_cpu10, "%")} · MEM PSI ${fmt(latest.psi_mem10, "%")}`;
    byId("count").textContent = String(health.process_count);
    byId("self-hint").textContent = `OScope CPU ${fmt(health.self_cpu_pct, "%")} · RSS ${fmt(health.self_rss_kib == null ? null : health.self_rss_kib / 1024, " MiB")}`;
    byId("observer").textContent = `采样周期 ${fmt(health.interval_s, " 秒")} · 采集 ${fmt(health.collect_ms, " ms")} · 检入 ${fmt(health.ingest_ms, " ms")} · OScope CPU ${fmt(health.self_cpu_pct, "%")} · RSS ${fmt(health.self_rss_kib == null ? null : health.self_rss_kib / 1024, " MiB")}`;
    const recentSignals = health.signals || [];
    byId("signal").hidden = !recentSignals.length;
    byId("signal").textContent = "近期统计预警：" + recentSignals.map(s => `${s.algorithm}(${s.field}=${fmt(s.value, "%")})`).join(" / ");
    renderChart(samples, signals, alarms);
    renderAlarms(alarms);
    renderLabHistory(labHistory);
    if (mode === "replay") byId("lab-status").textContent = "回放时实验入口停用";
    else if (!labId && byId("lab-status").textContent === "正在检查模式") byId("lab-status").textContent = "选择任一实验一键启动，隔离运行结束后自动生成证据报告。";
    if (labId && labId !== "starting") {
      const lab = await api("labs/" + labId);
      const status = {starting: "准备中", running: "运行中", finished: "已结束", failed: "失败", timeout: "超时", interrupted: "已中断"};
      byId("lab-status").textContent = `${labNames[lab.name] || lab.name} · ${status[lab.status] || lab.status}${lab.pid ? " · PID " + lab.pid : ""}`;
      if (lab.report) showReport(lab.name, lab.report);
      if (lab.ended) labId = null;
    }
    for (const button of labButtons) button.disabled = mode !== "live" || !!labId;
    byId("error").hidden = !health.error;
    if (health.error) byId("error").textContent = health.error;
  } catch (error) {
    showError(error);
  } finally {
    refreshing = false;
  }
}

for (const button of labButtons) button.addEventListener("click", async () => {
  labId = "starting";
  for (const item of labButtons) item.disabled = true;
  try {
    const lab = await api("labs/" + button.dataset.lab + "/start", "POST");
    labId = lab.id;
    byId("lab-status").textContent = "正在创建 cgroup v2 隔离 scope…";
    byId("lab-report").hidden = true;
    byId("download-report").hidden = true;
    await refresh();
  } catch (error) {
    labId = null;
    byId("lab-status").textContent = error.message;
    for (const item of labButtons) item.disabled = mode !== "live";
  }
});

byId("download-report").addEventListener("click", () => {
  if (!currentReport.content) return;
  const blob = new Blob([currentReport.content], {type: "text/markdown;charset=utf-8"});
  const url = URL.createObjectURL(blob);
  const link = elem("a");
  link.href = url;
  link.download = `oscope-lab-${currentReport.name || "report"}.md`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});

byId("export-btn").addEventListener("click", async () => {
  const btn = byId("export-btn");
  btn.disabled = true;
  try {
    const data = await api("export");
    const blob = new Blob([data.markdown], {type: "text/markdown;charset=utf-8"});
    const url = URL.createObjectURL(blob);
    const link = elem("a");
    link.href = url;
    link.download = data.filename || "oscope-diagnosis.md";
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (error) {
    showError(error);
  } finally {
    btn.disabled = false;
  }
});

byId("sort").addEventListener("change", () => renderProcesses().catch(showError));
byId("proc-filter").addEventListener("input", () => renderProcesses().catch(showError));
if (chart) new ResizeObserver(() => chart.resize()).observe(byId("chart"));
refresh();
setInterval(refresh, 3000);
