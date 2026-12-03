"use strict";

const byId = id => document.getElementById(id);
const elem = (tag, text) => {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  return node;
};
const fmt = (value, unit = "", digits = 1) =>
  value === null || value === undefined ? "—" : Number(value).toFixed(digits) + unit;
const clock = wall => wall ? new Date(wall * 1000).toLocaleTimeString() : "—";
const labels = {
  memory_leak: "匿名内存增长", fd_leak: "描述符增长", io_wait: "I/O 等待",
  cpu_starvation: "CPU 争抢", mem_pressure: "系统内存压力", pids_limit: "cgroup 任务数触顶"
};
const modes = {live: "实时", replay: "离线回放", lab: "教学观察"};
const labButtons = [...document.querySelectorAll("[data-lab]")];
const chart = globalThis.echarts?.init(byId("chart"), null, {renderer: "canvas"});
let alarmVersion = "";
let labId = null;
let refreshing = false;
let mode = "";
let processRequest = 0;

async function api(path, method = "GET") {
  const response = await fetch("/api/" + path, {method, cache: "no-store"});
  const output = await response.json();
  if (!response.ok || !output.ok) throw new Error(output.error || "接口请求失败");
  return output.data;
}

function renderChart(samples) {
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
    type: "value", name, nameTextStyle: {color: "#a6b8c9"},
    axisLabel: {color: "#a6b8c9", formatter: "{value}" + unit},
    splitLine: {lineStyle: {color: "#263747"}}
  });
  const t0 = samples[0]?.ts || 0;
  chart.setOption({
    color: fields.map(field => field[2]),
    animation: false,
    aria: {enabled: true},
    legend: {bottom: 8, textStyle: {color: "#a6b8c9"}},
    tooltip: {trigger: "axis", confine: true},
    grid: {left: 62, right: 64, top: 43, bottom: 64},
    xAxis: {type: "value", min: 0, minInterval: 1, name: "秒",
      axisLabel: {color: "#a6b8c9"}, nameTextStyle: {color: "#a6b8c9"},
      splitLine: {show: false}},
    yAxis: [valueAxis("CPU / PSI", "%"), valueAxis("内存", " MiB")],
    series: fields.map(([name, field]) => ({
      name, type: "line", showSymbol: samples.length < 3,
      yAxisIndex: field === "mem_avail_kib" ? 1 : 0,
      data: samples.map(sample => {
        const value = sample[field];
        return [Number((sample.ts - t0).toFixed(2)),
          value === null ? null : field === "mem_avail_kib" ? Math.round(value / 1024) : value];
      })
    }))
  });
}

function evidenceRow(item) {
  const row = elem("li");
  row.append(elem("code", item.path), document.createTextNode(
    " · " + item.field + " = " + item.value + " " + item.unit + " · " + fmt(item.window_s, " 秒")));
  if (item.start_value !== null && item.start_value !== undefined) row.append(" · 起点 " + item.start_value);
  if (item.slope_per_min !== null && item.slope_per_min !== undefined) row.append(" · 每分钟 " + fmt(item.slope_per_min));
  return row;
}

function renderAlarms(alarms) {
  const version = alarms.map(a => a.id).join(",");
  if (version === alarmVersion && byId("alarm-count").textContent) return;
  const parent = byId("alarm-list");
  const open = new Set([...parent.querySelectorAll("details[open]")].map(x => x.dataset.alarm));
  const fragment = document.createDocumentFragment();
  for (const alarm of alarms) {
    const details = elem("details");
    details.open = open.has(alarm.id);
    details.dataset.alarm = alarm.id;
    const title = elem("summary");
    const titleText = elem("strong", labels[alarm.type] || alarm.type);
    titleText.className = "alarm-type";
    title.append(titleText, elem("span", [clock(alarm.ts), modes[alarm.scope], alarm.pid ? "PID " + alarm.pid : "全局"].filter(Boolean).join(" · ")));
    const list = elem("ul");
    list.append(...alarm.evidence.map(evidenceRow));
    details.append(title, elem("p", alarm.conclusion), list, elem("p", alarm.suggest.join(" ")));
    if (alarm.snapshot?.ancestry?.length) {
      details.append(elem("p", "进程链 " + alarm.snapshot.ancestry.map(p => p.comm + " (" + p.pid + ")").join(" ← ")));
    }
    if (alarm.snapshot?.cgroup) {
      const group = alarm.snapshot.cgroup;
      details.append(elem("p", "cgroup " + group.path));
      const fields = elem("ul");
      for (const [key, value] of Object.entries(group.fields)) fields.append(elem("li", key + " · " + value));
      details.append(fields);
    }
    fragment.append(details);
  }
  if (!alarms.length) {
    const empty = elem("p", "暂无满足证据条件的诊断。");
    empty.className = "empty";
    fragment.append(empty);
  }
  parent.replaceChildren(fragment);
  byId("alarm-count").textContent = alarms.length + " 条";
  alarmVersion = version;
}

async function renderProcesses() {
  const request = ++processRequest;
  const result = await api("processes?sort=" + byId("sort").value + "&limit=20");
  if (request !== processRequest) return;
  const rows = result.map(item => {
    const row = elem("tr");
    const values = [item.pid, item.comm, item.state, fmt(item.cpu_pct, "%"),
      fmt(item.rss_kib === null ? null : item.rss_kib / 1024, " MiB"),
      fmt(item.run_delay_pct, "%"), fmt(item.fd_count, "", 0)];
    row.append(...values.map(value => elem("td", value)));
    return row;
  });
  byId("proc-list").replaceChildren(...rows);
}

function showError(error) {
  byId("error").textContent = error.message;
  byId("error").hidden = false;
}

async function refresh() {
  if (refreshing) return;
  refreshing = true;
  try {
    const [health, samples, alarms] = await Promise.all([
      api("health"), api("overview"), api("alarms"), renderProcesses()
    ]);
    const latest = samples.at(-1) || {};
    mode = health.mode;
    byId("status").textContent = mode === "replay" ? "离线回放" : health.sampling ? "实时采集" : "等待采样";
    byId("sample-time").textContent = "最近采样 " + clock(health.sample_wall);
    byId("cpu").textContent = fmt(latest.cpu_pct, "%");
    byId("memory").textContent = fmt(latest.mem_avail_kib == null ? null : latest.mem_avail_kib / 1024, " MiB", 0);
    byId("io").textContent = fmt(latest.psi_io10, "%");
    byId("count").textContent = String(health.process_count);
    byId("observer").textContent = "采样周期 " + fmt(health.interval_s, " 秒") + " · 单轮采集 " +
      fmt(health.collect_ms, " ms") + " · OScope CPU " + fmt(health.self_cpu_pct, "%") +
      " · RSS " + fmt(health.self_rss_kib == null ? null : health.self_rss_kib / 1024, " MiB");
    byId("signal").hidden = !health.signals.length;
    byId("signal").textContent = health.signals.map(s => s.algorithm + " · " + s.field + " " + fmt(s.value, "%")).join(" / ");
    renderChart(samples);
    renderAlarms(alarms);
    if (mode === "replay") byId("lab-status").textContent = "回放时实验入口停用";
    else if (!labId && byId("lab-status").textContent === "正在检查模式") byId("lab-status").textContent = "选择一个实验，运行结束后查看报告。";
    if (labId && labId !== "starting") {
      const lab = await api("labs/" + labId);
      const status = {starting:"准备中",running:"运行中",finished:"已结束",failed:"失败",timeout:"超时",interrupted:"已中断"};
      byId("lab-status").textContent = (labels[lab.name] || lab.name) + " · " + (status[lab.status] || lab.status);
      if (lab.report) {
        byId("lab-report").textContent = lab.report;
        byId("lab-report").hidden = false;
      }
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
    byId("lab-status").textContent = "准备实验";
    byId("lab-report").hidden = true;
    await refresh();
  } catch (error) {
    labId = null;
    byId("lab-status").textContent = error.message;
    for (const item of labButtons) item.disabled = mode !== "live";
  }
});
byId("sort").addEventListener("change", () => renderProcesses().catch(showError));
if (chart) new ResizeObserver(() => chart.resize()).observe(byId("chart"));
refresh();
setInterval(refresh, 3000);
