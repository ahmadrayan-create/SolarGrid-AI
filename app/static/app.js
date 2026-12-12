const HOURS = [8, 9, 10, 11, 12, 13, 14, 15];
let selectedF1 = new Set([14]);
let selectedF2 = new Set([8, 15]);
let latestSchedule = [];
let solarChart = null;
let gaChart = null;

function formatHour(h) {
  return `${String(h).padStart(2, "0")}:00`;
}

function renderOutagePills(containerId, activeSet) {
  const box = document.getElementById(containerId);
  box.innerHTML = "";
  HOURS.forEach((h) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "hour-pill" + (activeSet.has(h) ? " active" : "");
    btn.textContent = formatHour(h);
    btn.addEventListener("click", () => {
      if (activeSet.has(h)) activeSet.delete(h);
      else activeSet.add(h);
      btn.classList.toggle("active");
    });
    box.appendChild(btn);
  });
}

function syncSliders() {
  const pairs = [
    ["temp", "tempVal"],
    ["cloud", "cloudVal"],
    ["humidity", "humidityVal"],
    ["generations", "genVal"],
  ];
  pairs.forEach(([inputId, labelId]) => {
    const inp = document.getElementById(inputId);
    const lbl = document.getElementById(labelId);
    inp.addEventListener("input", () => {
      lbl.textContent = inp.value;
    });
  });
}

async function loadInitialMeta() {
  const [cfgRes, metRes] = await Promise.all([
    fetch("/api/config"),
    fetch("/api/model-metrics"),
  ]);
  const cfg = await cfgRes.json();
  const met = await metRes.json();

  selectedF1 = new Set(cfg.default_outages.F1 || []);
  selectedF2 = new Set(cfg.default_outages.F2 || []);
  renderOutagePills("f1Outages", selectedF1);
  renderOutagePills("f2Outages", selectedF2);

  const batchSel = document.getElementById("batchFilter");
  (cfg.batches || []).forEach((b) => {
    const opt = document.createElement("option");
    opt.value = b;
    opt.textContent = b;
    batchSel.appendChild(opt);
  });

  const mlBox = document.getElementById("mlMetricsBox");
  const comp = met.comparison || {};
  let html = `<div class="ml-row"><span>Selected Model</span><strong>${met.selected_model || "N/A"}</strong></div>`;
  html += `<div class="ml-row"><span>Dataset Rows</span><span>${met.dataset_rows || 0} (80/20 split)</span></div>`;
  Object.entries(comp).forEach(([name, vals]) => {
    html += `<div class="ml-row"><span>${name}</span><span>R&sup2;=${vals.r2_score} | MAE=${vals.mae_kw} kW</span></div>`;
  });
  mlBox.innerHTML = html;
}

function updateKPIs(result) {
  const e = result.energy_summary;
  const b = result.baseline_comparison;

  document.getElementById("kpiSolar").textContent = `${e.solar_utilization_pct}%`;
  document.getElementById("kpiSolarSub").textContent = `vs ${b.baseline_solar_pct}% static baseline (+${b.solar_utilization_gain_pct}%)`;

  document.getElementById("kpiSavings").textContent = `PKR ${b.cost_saved_pkr.toLocaleString()}`;
  document.getElementById("kpiCostSub").textContent = `Optimized: PKR ${e.total_cost_pkr.toLocaleString()} (Base: ${b.baseline_cost_pkr.toLocaleString()})`;

  document.getElementById("kpiDiesel").textContent = `${b.diesel_saved_liters} L`;
  document.getElementById("kpiDieselSub").textContent = `Used: ${e.diesel_liters} L (Base: ${b.baseline_diesel_liters} L)`;

  const vEl = document.getElementById("kpiViolations");
  vEl.textContent = result.hard_violations === 0 ? "0 Clashes" : `${result.hard_violations} Issues`;
  vEl.style.color = result.hard_violations === 0 ? "#34d399" : "#f87171";
  document.getElementById("kpiFitnessSub").textContent = `Best GA Fitness: ${result.best_fitness}`;
}

function renderSolarChart(hourly) {
  const ctx = document.getElementById("solarLoadChart").getContext("2d");
  if (solarChart) solarChart.destroy();

  const labels = hourly.map((h) => h.label.split(" - ")[0]);
  const solarAvail = hourly.map((h) => h.solar_available_kw);
  const campusLoad = hourly.map((h) => h.campus_load_kw);
  const genUsed = hourly.map((h) => h.generator_used_kw);

  solarChart = new Chart(ctx, {
    type: "bar",
    data: {
      labels,
      datasets: [
        {
          type: "line",
          label: "Predicted Solar Available (kW)",
          data: solarAvail,
          borderColor: "#10b981",
          backgroundColor: "rgba(16, 185, 129, 0.16)",
          borderWidth: 2.5,
          fill: true,
          tension: 0.35,
          order: 1,
        },
        {
          type: "bar",
          label: "Scheduled Campus Load (kW)",
          data: campusLoad,
          backgroundColor: "rgba(56, 189, 248, 0.72)",
          borderRadius: 5,
          order: 2,
        },
        {
          type: "bar",
          label: "Diesel Generator Load (kW)",
          data: genUsed,
          backgroundColor: "rgba(239, 68, 68, 0.85)",
          borderRadius: 5,
          order: 3,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { labels: { color: "#cbd5e1", font: { size: 11 } } } },
      scales: {
        x: { ticks: { color: "#94a3b8" }, grid: { color: "rgba(51,65,85,0.35)" } },
        y: {
          beginAtZero: true,
          title: { display: true, text: "Power (kW)", color: "#94a3b8" },
          ticks: { color: "#94a3b8" },
          grid: { color: "rgba(51,65,85,0.35)" },
        },
      },
    },
  });
}

function renderGAChart(history) {
  const ctx = document.getElementById("gaChart").getContext("2d");
  if (gaChart) gaChart.destroy();

  const labels = history.map((h) => `G${h.generation}`);
  const bestFit = history.map((h) => h.best_fitness);
  const avgFit = history.map((h) => h.avg_fitness);

  gaChart = new Chart(ctx, {
    type: "line",
    data: {
      labels,
      datasets: [
        {
          label: "Best Chromosome Fitness",
          data: bestFit,
          borderColor: "#38bdf8",
          borderWidth: 2.5,
          pointRadius: 0,
          tension: 0.25,
        },
        {
          label: "Population Avg Fitness",
          data: avgFit,
          borderColor: "#f59e0b",
          borderDash: [4, 4],
          borderWidth: 1.8,
          pointRadius: 0,
          tension: 0.25,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { labels: { color: "#cbd5e1", font: { size: 11 } } } },
      scales: {
        x: { ticks: { color: "#94a3b8", maxTicksLimit: 10 }, grid: { color: "rgba(51,65,85,0.35)" } },
        y: {
          title: { display: true, text: "Fitness Score", color: "#94a3b8" },
          ticks: { color: "#94a3b8" },
          grid: { color: "rgba(51,65,85,0.35)" },
        },
      },
    },
  });
}

function renderTable() {
  const batchVal = document.getElementById("batchFilter").value;
  const srcVal = document.getElementById("sourceFilter").value;
  const tbody = document.getElementById("timetableBody");

  const filtered = latestSchedule.filter((item) => {
    const okBatch = batchVal === "ALL" || item.batch === batchVal;
    const okSrc = srcVal === "ALL" || item.power_source === srcVal;
    return okBatch && okSrc;
  });

  if (!filtered.length) {
    tbody.innerHTML = `<tr><td colspan="7" class="empty">No scheduled sessions match this filter.</td></tr>`;
    return;
  }

  tbody.innerHTML = filtered
    .map(
      (it) => `
      <tr>
        <td><strong>${it.time_label}</strong></td>
        <td><strong>${it.code}</strong> &mdash; ${it.title}</td>
        <td>${it.batch}</td>
        <td>${it.instructor}</td>
        <td>${it.room_name} (${it.feeder})</td>
        <td>${it.load_kw.toFixed(1)} kW</td>
        <td><span class="badge ${it.power_source}">${it.power_source}</span></td>
      </tr>`
    )
    .join("");
}

function applyDashboardPayload(data) {
  latestSchedule = data.result.schedule;
  updateKPIs(data.result);
  renderSolarChart(data.result.energy_summary.hourly_breakdown);
  renderGAChart(data.result.convergence_history);
  renderTable();
}

async function runOptimization() {
  const btn = document.getElementById("optimizeBtn");
  btn.disabled = true;
  btn.textContent = "Optimizing with CSP + GA...";
  try {
    const payload = {
      season: document.getElementById("season").value,
      temperature_c: Number(document.getElementById("temp").value),
      cloud_cover_pct: Number(document.getElementById("cloud").value),
      humidity_pct: Number(document.getElementById("humidity").value),
      f1_outages: Array.from(selectedF1).sort((a, b) => a - b),
      f2_outages: Array.from(selectedF2).sort((a, b) => a - b),
      generations: Number(document.getElementById("generations").value),
    };
    const res = await fetch("/api/optimize", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    applyDashboardPayload(data);
  } finally {
    btn.disabled = false;
    btn.textContent = "Optimize Solar Timetable";
  }
}

async function runCrisisSimulation() {
  const msg = document.getElementById("crisisInput").value.trim();
  if (!msg) return;

  const btn = document.getElementById("crisisBtn");
  const box = document.getElementById("crisisResultBox");
  btn.disabled = true;
  btn.textContent = "Parsing Crisis & Re-Optimizing...";

  try {
    const payload = {
      message: msg,
      season: document.getElementById("season").value,
      temperature_c: Number(document.getElementById("temp").value),
      cloud_cover_pct: Number(document.getElementById("cloud").value),
      humidity_pct: Number(document.getElementById("humidity").value),
      f1_outages: Array.from(selectedF1).sort((a, b) => a - b),
      f2_outages: Array.from(selectedF2).sort((a, b) => a - b),
      generations: Number(document.getElementById("generations").value),
    };
    const res = await fetch("/api/simulate-crisis", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();

    selectedF1 = new Set(data.outages.F1 || []);
    selectedF2 = new Set(data.outages.F2 || []);
    renderOutagePills("f1Outages", selectedF1);
    renderOutagePills("f2Outages", selectedF2);

    applyDashboardPayload(data);

    const parsed = data.crisis_parsed;
    const shifts = data.shifted_courses || [];
    const shiftLines = shifts
      .slice(0, 6)
      .map((s) => `&bull; ${s.course}: ${s.from} &rarr; ${s.to} (${s.new_source})`)
      .join("<br/>");

    box.classList.remove("hidden");
    box.innerHTML = `
      <div><strong>${parsed.crisis_title}</strong></div>
      <div style="color:#94a3b8; margin:3px 0 6px;">Engine: ${parsed.mode}</div>
      <div>${parsed.summary}</div>
      ${shifts.length ? `<div style="margin-top:8px;"><strong>Shifted Sessions (${shifts.length}):</strong><br/>${shiftLines}</div>` : ""}
      <pre>${JSON.stringify({
        solar_multiplier: parsed.solar_multiplier,
        cloud_cover_override: parsed.cloud_cover_override,
        outages_override: parsed.outages_override,
        unavailable_instructors: parsed.unavailable_instructors,
      }, null, 2)}</pre>
    `;
  } finally {
    btn.disabled = false;
    btn.textContent = "Run Crisis Re-Optimizer";
  }
}

document.addEventListener("DOMContentLoaded", async () => {
  syncSliders();
  await loadInitialMeta();

  document.getElementById("optimizeBtn").addEventListener("click", runOptimization);
  document.getElementById("crisisBtn").addEventListener("click", runCrisisSimulation);
  document.getElementById("batchFilter").addEventListener("change", renderTable);
  document.getElementById("sourceFilter").addEventListener("change", renderTable);

  document.querySelectorAll(".preset-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.getElementById("crisisInput").value = btn.dataset.msg;
    });
  });

  await runOptimization();
});
