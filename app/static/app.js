const HOURS = [8, 9, 10, 11, 12, 13, 14, 15];
const byId = (id) => document.getElementById(id);
const chartInstances = { solar: null, fitness: null };
let selectedF1 = new Set([14]);
let selectedF2 = new Set([8, 15]);
let latestSchedule = [];
let retryAction = null;
let latestPayload = null;

class ApiError extends Error {}

const powerLabels = {
  SOLAR: { icon: "☀", label: "SOLAR", className: "solar" },
  WAPDA: { icon: "⚡", label: "WAPDA", className: "wapda" },
  GENERATOR: { icon: "⚙", label: "GENERATOR", className: "generator" },
  HYBRID: { icon: "◐", label: "HYBRID", className: "hybrid" },
  UNPOWERED: { icon: "!", label: "UNPOWERED", className: "unpowered" },
};

function setText(id, value) {
  byId(id).textContent = String(value ?? "");
}

function formatHour(hour) {
  return `${String(hour).padStart(2, "0")}:00`;
}

function formatPkr(amount) {
  return `PKR ${Number(amount || 0).toLocaleString("en-PK", { maximumFractionDigits: 0 })}`;
}

function showError(error, retry) {
  const banner = byId("errorBanner");
  setText("errorTitle", error.name === "ApiError" ? "The server could not complete that request." : "The dashboard hit a problem.");
  setText("errorMessage", error.message || "Check that the app is running, then try again.");
  retryAction = retry || retryAction;
  byId("retryButton").disabled = !retryAction;
  banner.hidden = false;
}

function clearError() {
  byId("errorBanner").hidden = true;
  setText("errorMessage", "");
}

async function requestJSON(url, options) {
  let response;
  try {
    response = await fetch(url, options);
  } catch (error) {
    throw new Error("Could not reach the local app. Check that the server is running, then retry.");
  }

  let data;
  try {
    data = await response.json();
  } catch (error) {
    throw new Error(`The server returned an unreadable response (HTTP ${response.status}).`);
  }

  if (!response.ok) {
    const details = Array.isArray(data.details)
      ? data.details.map((item) => item.message).filter(Boolean).join(" ")
      : "";
    throw new ApiError([data.message || `Request failed (HTTP ${response.status}).`, details].filter(Boolean).join(" "));
  }
  return data;
}

function setPipelineState(state, status) {
  ["stepForecast", "stepShield", "stepOptimizer", "stepCrisis"].forEach((id) => {
    byId(id).dataset.state = state;
  });
  setText("pipelineStatus", status);
}

function setPipelineBusy(message) {
  setPipelineState("active", message);
  setText("stepForecastText", "Checking the weather and estimating sunlight for each class hour…");
  setText("stepShieldText", "Checking class, teacher, room, outage, and power rules…");
  setText("stepOptimizerText", "Trying different timetables to find a better fit…");
}

function updatePipeline(data, crisisMode) {
  const solar = data.solar_curve || {};
  const peak = Object.entries(solar).reduce(
    (best, entry) => Number(entry[1]) > Number(best[1]) ? entry : best,
    ["12", 0],
  );
  const result = data.result;
  const violations = Number(result.hard_violations || 0);
  const weeklySavings = Number(result.baseline_comparison.cost_saved_pkr || 0) * 7;
  const stageIds = ["stepForecast", "stepShield", "stepOptimizer", "stepCrisis"];
  stageIds.forEach((id) => { byId(id).dataset.state = "done"; });

  setText("stepForecastText", `Estimated ${Number(peak[1]).toFixed(1)} kW of solar power near ${formatHour(Number(peak[0]))}.`);
  setText("stepShieldText", violations === 0
    ? "Checked every class: no room, teacher, batch, or outage-power clashes."
    : `Found ${violations} rule clash${violations === 1 ? "" : "es"} in this schedule.`);
  setText("stepOptimizerText", `Compared the schedule with a simple baseline; estimated weekly savings are ${formatPkr(weeklySavings)}.`);
  setText("stepCrisisText", crisisMode
    ? "Read the alert, applied its constraints, and re-planned the schedule."
    : "Ready to read a live outage or weather alert whenever you need one.");
  setText("pipelineStatus", crisisMode ? "Crisis plan ready" : "Schedule ready");
}

function renderOutagePills(containerId, selected) {
  const container = byId(containerId);
  container.replaceChildren();
  HOURS.forEach((hour) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "hour-pill";
    button.textContent = formatHour(hour);
    button.setAttribute("aria-pressed", String(selected.has(hour)));
    button.setAttribute("aria-label", `${formatHour(hour)} outage ${selected.has(hour) ? "selected" : "not selected"}`);
    button.addEventListener("click", () => {
      if (selected.has(hour)) selected.delete(hour);
      else selected.add(hour);
      button.setAttribute("aria-pressed", String(selected.has(hour)));
      button.setAttribute("aria-label", `${formatHour(hour)} outage ${selected.has(hour) ? "selected" : "not selected"}`);
    });
    container.append(button);
  });
}

function addOption(select, value, label) {
  const option = document.createElement("option");
  option.value = value;
  option.textContent = label;
  select.append(option);
}

function renderMetrics(metrics) {
  const box = byId("mlMetricsBox");
  box.replaceChildren();
  const mode = metrics.mode === "fallback_physics" ? "Physics fallback (no ML runtime)" : "Scikit-learn model";
  const rows = [
    ["Active forecast", mode],
    ["Training rows", Number(metrics.dataset_rows || 0).toLocaleString()],
  ];
  Object.entries(metrics.comparison || {}).forEach(([name, values]) => {
    rows.push([`${name} · R²`, String(values.r2_score ?? "—")]);
    rows.push(["Average error", `${values.mae_kw ?? "—"} kW MAE`]);
  });
  rows.forEach(([label, value]) => {
    const row = document.createElement("div");
    row.className = "metric-row";
    const title = document.createElement("span");
    title.textContent = label;
    const result = document.createElement("strong");
    result.textContent = value;
    row.append(title, result);
    box.append(row);
  });
}

async function loadInitialMeta() {
  const [config, metrics] = await Promise.all([
    requestJSON("/api/config"),
    requestJSON("/api/model-metrics"),
  ]);
  selectedF1 = new Set(config.default_outages.F1 || []);
  selectedF2 = new Set(config.default_outages.F2 || []);
  renderOutagePills("f1Outages", selectedF1);
  renderOutagePills("f2Outages", selectedF2);

  const batchSelect = byId("batchFilter");
  (config.batches || []).forEach((batch) => addOption(batchSelect, batch, batch));
  const roomSelect = byId("roomFilter");
  (config.rooms || []).forEach((room) => addOption(roomSelect, room.id, `${room.id} · ${room.name}`));
  renderMetrics(metrics);
}

function updateKpis(result) {
  const energy = result.energy_summary;
  const baseline = result.baseline_comparison;
  const weeklyCost = Number(energy.total_cost_pkr || 0) * 7;
  const weeklySavings = Number(baseline.cost_saved_pkr || 0) * 7;
  setText("kpiSolar", `${energy.solar_utilization_pct}%`);
  setText("kpiSolarSub", `${energy.solar_used_kwh} kWh used from ${energy.total_load_kwh} kWh scheduled`);
  setText("kpiWeeklyCost", formatPkr(weeklyCost));
  setText("kpiSavings", formatPkr(weeklySavings));
  setText("kpiSavingsSub", `${formatPkr(Number(baseline.cost_saved_pkr || 0))} estimated per day`);
  setText("kpiViolations", String(result.hard_violations));
  const badge = byId("kpiClashBadge");
  badge.dataset.state = Number(result.hard_violations) === 0 ? "pass" : "warn";
  badge.textContent = Number(result.hard_violations) === 0
    ? "✓ All hard rules passed"
    : `! ${result.hard_violations} rule clashes to review`;
}

function chartColors() {
  const styles = getComputedStyle(document.documentElement);
  return {
    text: styles.getPropertyValue("--text-muted").trim(),
    grid: styles.getPropertyValue("--border").trim(),
    solar: styles.getPropertyValue("--accent-solar").trim(),
    load: styles.getPropertyValue("--focus").trim(),
    generator: styles.getPropertyValue("--accent-gen").trim(),
    average: styles.getPropertyValue("--accent-wapda").trim(),
  };
}

function svgNode(name, attributes, text) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", name);
  Object.entries(attributes || {}).forEach(([key, value]) => node.setAttribute(key, String(value)));
  if (text !== undefined) node.textContent = String(text);
  return node;
}

function renderSvgChart(svg, labels, series, description) {
  svg.replaceChildren();
  svg.hidden = false;
  const width = 600;
  const height = 250;
  const left = 48;
  const right = 16;
  const top = 16;
  const bottom = 42;
  const plotWidth = width - left - right;
  const plotHeight = height - top - bottom;
  const values = series.flatMap((item) => item.values.map(Number).filter(Number.isFinite));
  const maxValue = Math.max(1, ...values);
  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  svg.setAttribute("preserveAspectRatio", "none");
  svg.append(svgNode("title", {}, description));
  svg.append(svgNode("desc", {}, `${series.map((item) => item.label).join(", ")} across ${labels.length} values.`));

  for (let tick = 0; tick <= 4; tick += 1) {
    const y = top + (plotHeight * tick) / 4;
    const value = maxValue * (1 - tick / 4);
    svg.append(svgNode("line", { x1: left, y1: y, x2: width - right, y2: y, class: "chart-grid" }));
    svg.append(svgNode("text", { x: left - 8, y: y + 4, "text-anchor": "end" }, value.toFixed(0)));
  }

  series.forEach((item) => {
    const points = item.values.map((value, index) => {
      const x = left + (labels.length < 2 ? plotWidth / 2 : (plotWidth * index) / (labels.length - 1));
      const y = top + plotHeight - (Math.max(0, Number(value)) / maxValue) * plotHeight;
      return `${x},${y}`;
    }).join(" ");
    svg.append(svgNode("polyline", { points, class: item.className }));
  });

  const labelStride = Math.max(1, Math.ceil(labels.length / 6));
  labels.forEach((label, index) => {
    if (index % labelStride !== 0 && index !== labels.length - 1) return;
    const x = left + (labels.length < 2 ? plotWidth / 2 : (plotWidth * index) / (labels.length - 1));
    svg.append(svgNode("text", { x, y: height - 12, "text-anchor": "middle" }, label));
  });
}

function showChartFallback(canvasId, svgId, labels, series, description) {
  const canvas = byId(canvasId);
  const svg = byId(svgId);
  canvas.hidden = true;
  renderSvgChart(svg, labels, series, description);
  byId(canvasId === "solarLoadChart" ? "solarChartMode" : "gaChartMode").textContent = "Offline chart";
  byId("chartNotice").textContent = "Chart.js could not load. The charts are shown using built-in offline graphics instead.";
  byId("chartNotice").hidden = false;
}

function renderSolarChart(hourly) {
  const labels = hourly.map((item) => item.label.split(" - ")[0]);
  const solar = hourly.map((item) => item.solar_available_kw);
  const load = hourly.map((item) => item.campus_load_kw);
  const generator = hourly.map((item) => item.generator_used_kw);
  if (typeof window.Chart !== "function") {
    showChartFallback("solarLoadChart", "solarLoadFallback", labels, [
      { label: "Solar available", values: solar, className: "series-solar" },
      { label: "Campus load", values: load, className: "series-load" },
      { label: "Generator", values: generator, className: "series-gen" },
    ], "Solar available, campus load, and generator output by hour.");
    return;
  }
  try {
    byId("solarLoadFallback").hidden = true;
    byId("solarLoadChart").hidden = false;
    if (chartInstances.solar) chartInstances.solar.destroy();
    const colors = chartColors();
    chartInstances.solar = new window.Chart(byId("solarLoadChart"), {
      type: "line",
      data: {
        labels,
        datasets: [
          { label: "Solar available (kW)", data: solar, borderColor: colors.solar, backgroundColor: colors.solar, tension: 0.3 },
          { label: "Campus load (kW)", data: load, borderColor: colors.load, backgroundColor: colors.load, tension: 0.3 },
          { label: "Generator (kW)", data: generator, borderColor: colors.generator, backgroundColor: colors.generator, borderDash: [6, 4], tension: 0.3 },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { labels: { color: colors.text } } },
        scales: {
          x: { ticks: { color: colors.text }, grid: { color: colors.grid } },
          y: { beginAtZero: true, ticks: { color: colors.text }, grid: { color: colors.grid }, title: { display: true, text: "Power (kW)", color: colors.text } },
        },
      },
    });
  } catch (error) {
    showChartFallback("solarLoadChart", "solarLoadFallback", labels, [
      { label: "Solar available", values: solar, className: "series-solar" },
      { label: "Campus load", values: load, className: "series-load" },
      { label: "Generator", values: generator, className: "series-gen" },
    ], "Solar available, campus load, and generator output by hour.");
  }
}

function renderFitnessChart(history) {
  const labels = history.map((item) => `R${item.generation}`);
  const best = history.map((item) => item.best_fitness);
  const average = history.map((item) => item.avg_fitness);
  if (typeof window.Chart !== "function") {
    showChartFallback("gaChart", "gaFallback", labels, [
      { label: "Best score", values: best, className: "series-best" },
      { label: "Average score", values: average, className: "series-average" },
    ], "Best and average genetic optimizer fitness by round.");
    return;
  }
  try {
    byId("gaFallback").hidden = true;
    byId("gaChart").hidden = false;
    if (chartInstances.fitness) chartInstances.fitness.destroy();
    const colors = chartColors();
    chartInstances.fitness = new window.Chart(byId("gaChart"), {
      type: "line",
      data: {
        labels,
        datasets: [
          { label: "Best timetable score", data: best, borderColor: colors.solar, backgroundColor: colors.solar, pointRadius: 0, tension: 0.25 },
          { label: "Population average", data: average, borderColor: colors.average, backgroundColor: colors.average, borderDash: [6, 4], pointRadius: 0, tension: 0.25 },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { labels: { color: colors.text } } },
        scales: {
          x: { ticks: { color: colors.text, maxTicksLimit: 8 }, grid: { color: colors.grid } },
          y: { ticks: { color: colors.text }, grid: { color: colors.grid }, title: { display: true, text: "Fitness score", color: colors.text } },
        },
      },
    });
  } catch (error) {
    showChartFallback("gaChart", "gaFallback", labels, [
      { label: "Best score", values: best, className: "series-best" },
      { label: "Average score", values: average, className: "series-average" },
    ], "Best and average genetic optimizer fitness by round.");
  }
}

function addCell(row, value, className) {
  const cell = document.createElement("td");
  if (className) cell.className = className;
  cell.textContent = String(value ?? "—");
  row.append(cell);
  return cell;
}

function renderPowerBadge(source) {
  const details = powerLabels[source] || { icon: "?", label: String(source || "UNKNOWN"), className: "unpowered" };
  const badge = document.createElement("span");
  badge.className = `power-badge ${details.className}`;
  badge.setAttribute("aria-label", `Power source: ${details.label}`);
  badge.textContent = `${details.icon} ${details.label}`;
  return badge;
}

function renderTable() {
  const selectedBatch = byId("batchFilter").value;
  const selectedRoom = byId("roomFilter").value;
  const body = byId("timetableBody");
  const filtered = latestSchedule.filter((item) =>
    (selectedBatch === "ALL" || item.batch === selectedBatch)
    && (selectedRoom === "ALL" || item.room_id === selectedRoom),
  );
  body.replaceChildren();

  if (!filtered.length) {
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = 7;
    cell.className = "empty-cell";
    cell.textContent = latestSchedule.length
      ? "No scheduled classes match these filters. Choose another batch or room."
      : "No schedule is available yet. Build a timetable to see classes here.";
    row.append(cell);
    body.append(row);
    setText("timetableCount", "No matching classes");
    return;
  }

  filtered.forEach((item) => {
    const row = document.createElement("tr");
    addCell(row, item.time_label);
    const courseCell = document.createElement("td");
    const code = document.createElement("strong");
    code.textContent = String(item.code || "Class");
    const title = document.createElement("span");
    title.className = "course-title";
    title.textContent = String(item.title || "");
    courseCell.append(code, title);
    row.append(courseCell);
    addCell(row, item.batch);
    addCell(row, item.instructor);
    addCell(row, `${item.room_name} · ${item.feeder}`);
    addCell(row, `${Number(item.load_kw || 0).toFixed(1)} kW`);
    const powerCell = document.createElement("td");
    powerCell.append(renderPowerBadge(item.power_source));
    row.append(powerCell);
    body.append(row);
  });
  setText("timetableCount", `${filtered.length} of ${latestSchedule.length} scheduled classes`);
}

function updateCrisisResults(data) {
  const parsed = data.crisis_parsed;
  const list = byId("crisisShiftList");
  list.replaceChildren();
  setText("crisisResultTitle", parsed.crisis_title || "Schedule updated");
  setText("crisisResultSummary", parsed.summary || "The alert was applied to the schedule.");
  setText("crisisResultMode", `Parser: ${parsed.mode || "Local fallback"}`);

  const shifts = data.shifted_courses || [];
  if (!shifts.length) {
    const item = document.createElement("li");
    item.textContent = "No class needed to move; the new power and weather rules already fit the timetable.";
    list.append(item);
  } else {
    shifts.forEach((shift) => {
      const item = document.createElement("li");
      item.textContent = `${shift.course}: ${shift.from} → ${shift.to}. Updated power source: ${shift.new_source}. The timetable adjusted to the new alert constraints.`;
      list.append(item);
    });
  }

  const constraints = {
    solar_multiplier: parsed.solar_multiplier,
    cloud_cover_override: parsed.cloud_cover_override,
    outages_override: parsed.outages_override,
    unavailable_instructors: parsed.unavailable_instructors,
  };
  byId("crisisDetails").textContent = JSON.stringify(constraints, null, 2);
  byId("crisisResultBox").hidden = false;
}

function applyDashboardPayload(data, crisisMode) {
  latestPayload = data;
  latestSchedule = Array.isArray(data.result.schedule) ? data.result.schedule : [];
  updateKpis(data.result);
  renderSolarChart(data.result.energy_summary.hourly_breakdown || []);
  renderFitnessChart(data.result.convergence_history || []);
  renderTable();
  updatePipeline(data, crisisMode);
  if (crisisMode) updateCrisisResults(data);
  clearError();
}

function currentWeatherPayload() {
  return {
    season: byId("season").value,
    temperature_c: Number(byId("temp").value),
    cloud_cover_pct: Number(byId("cloud").value),
    humidity_pct: Number(byId("humidity").value),
    f1_outages: Array.from(selectedF1).sort((a, b) => a - b),
    f2_outages: Array.from(selectedF2).sort((a, b) => a - b),
    generations: Number(byId("generations").value),
  };
}

async function runOptimization() {
  const button = byId("optimizeBtn");
  button.disabled = true;
  button.textContent = "Searching for a smart schedule…";
  setPipelineBusy("Optimizing timetable");
  retryAction = runOptimization;
  try {
    const data = await requestJSON("/api/optimize", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(currentWeatherPayload()),
    });
    applyDashboardPayload(data, false);
  } catch (error) {
    showError(error, runOptimization);
    setText("pipelineStatus", "Needs a retry");
  } finally {
    button.disabled = false;
    button.textContent = "✦ Build my timetable";
  }
}

async function runCrisisSimulation() {
  const message = byId("crisisInput").value.trim();
  if (message.length < 3) {
    byId("crisisInput").focus();
    showError(new Error("Enter a crisis alert with at least three characters."), runCrisisSimulation);
    return;
  }
  const button = byId("crisisBtn");
  button.disabled = true;
  button.textContent = "Reading alert and re-planning…";
  setPipelineBusy("Applying crisis constraints");
  retryAction = runCrisisSimulation;
  try {
    const data = await requestJSON("/api/simulate-crisis", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...currentWeatherPayload(), message }),
    });
    selectedF1 = new Set(data.outages.F1 || []);
    selectedF2 = new Set(data.outages.F2 || []);
    renderOutagePills("f1Outages", selectedF1);
    renderOutagePills("f2Outages", selectedF2);
    applyDashboardPayload(data, true);
  } catch (error) {
    showError(error, runCrisisSimulation);
    setText("pipelineStatus", "Needs a retry");
  } finally {
    button.disabled = false;
    button.textContent = "Re-plan for this alert";
  }
}

function syncRange(inputId, outputId) {
  const input = byId(inputId);
  const output = byId(outputId);
  const update = () => { output.value = input.value; output.textContent = input.value; };
  input.addEventListener("input", update);
  update();
}

function setupTheme() {
  const root = document.documentElement;
  let savedTheme = "dark";
  try {
    const stored = localStorage.getItem("solargrid-theme");
    if (stored === "light" || stored === "dark") savedTheme = stored;
  } catch (error) {
    savedTheme = "dark";
  }
  root.dataset.theme = savedTheme;
  updateThemeButton(savedTheme);
  byId("themeToggle").addEventListener("click", () => {
    const nextTheme = root.dataset.theme === "dark" ? "light" : "dark";
    root.dataset.theme = nextTheme;
    updateThemeButton(nextTheme);
    try {
      localStorage.setItem("solargrid-theme", nextTheme);
    } catch (error) {
      setText("pipelineStatus", `Using ${nextTheme} theme for this visit`);
    }
    if (latestSchedule.length) {
      if (latestPayload) {
        renderSolarChart(latestPayload.result.energy_summary.hourly_breakdown || []);
        renderFitnessChart(latestPayload.result.convergence_history || []);
      }
    }
  });
}

function updateThemeButton(theme) {
  const isLight = theme === "light";
  byId("themeToggle").setAttribute("aria-pressed", String(isLight));
  setText("themeLabel", isLight ? "Use dark theme" : "Use light theme");
}

async function initializeDashboard() {
  try {
    await loadInitialMeta();
    await runOptimization();
  } catch (error) {
    showError(error, initializeDashboard);
  }
}

document.addEventListener("DOMContentLoaded", () => {
  setupTheme();
  syncRange("temp", "tempVal");
  syncRange("cloud", "cloudVal");
  syncRange("humidity", "humidityVal");
  syncRange("generations", "genVal");
  renderOutagePills("f1Outages", selectedF1);
  renderOutagePills("f2Outages", selectedF2);

  byId("optimizeBtn").addEventListener("click", runOptimization);
  byId("crisisBtn").addEventListener("click", runCrisisSimulation);
  byId("retryButton").addEventListener("click", () => {
    clearError();
    if (retryAction) retryAction();
  });
  byId("batchFilter").addEventListener("change", renderTable);
  byId("roomFilter").addEventListener("change", renderTable);
  document.querySelectorAll(".preset-btn").forEach((button) => {
    button.addEventListener("click", () => {
      byId("crisisInput").value = button.dataset.msg || "";
      byId("crisisInput").focus();
    });
  });

  window.addEventListener("error", (event) => {
    if (event.target instanceof HTMLScriptElement && event.target.src.includes("chart.js")) {
      byId("chartNotice").textContent = "Chart.js is offline. The built-in charts will be used.";
      byId("chartNotice").hidden = false;
    }
  }, true);

  initializeDashboard();
});
