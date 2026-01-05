function qs(id) {
  return document.getElementById(id);
}

function fmtSeconds(value) {
  if (value === null || value === undefined) return "—";
  const sign = value >= 0 ? "" : "−";
  const v = Math.abs(value);
  if (v >= 3600) return `${sign}${(v / 3600).toFixed(2)} h`;
  if (v >= 60) return `${sign}${(v / 60).toFixed(1)} min`;
  return `${sign}${v.toFixed(0)} s`;
}

function safeText(value) {
  if (value === null || value === undefined) return "";
  return String(value);
}

function parseStopKey(value) {
  if (!value) return { stop_uid: "", direction: null };
  const parts = String(value).split("|");
  if (parts.length !== 2) return { stop_uid: String(value), direction: null };
  const direction = Number(parts[0]);
  return { stop_uid: parts[1], direction: Number.isFinite(direction) ? direction : null };
}

async function fetchJson(url) {
  const res = await fetch(url);
  if (!res.ok) {
    const msg = await res.text();
    throw new Error(`${res.status} ${res.statusText}: ${msg}`);
  }
  return res.json();
}

async function postJson(url, body = undefined) {
  const init = { method: "POST", headers: {} };
  if (body !== undefined) {
    init.headers["content-type"] = "application/json";
    init.body = JSON.stringify(body);
  }
  const res = await fetch(url, init);
  if (!res.ok) {
    const msg = await res.text();
    throw new Error(`${res.status} ${res.statusText}: ${msg}`);
  }
  return res.json();
}

function isEditingText() {
  const el = document.activeElement;
  if (!el) return false;
  const tag = (el.tagName || "").toLowerCase();
  return tag === "input" || tag === "textarea" || tag === "select";
}

function showEl(el) {
  if (!el) return;
  el.classList.remove("hidden");
}

function hideEl(el) {
  if (!el) return;
  el.classList.add("hidden");
}

function readNumberInput(id, { allowEmpty = true, integer = false } = {}) {
  const el = qs(id);
  if (!el) return null;
  const raw = String(el.value ?? "").trim();
  if (!raw) return allowEmpty ? null : 0;
  const n = Number(raw);
  if (!Number.isFinite(n)) throw new Error(`Invalid number: ${id}`);
  return integer ? Math.trunc(n) : n;
}

function readTextInput(id) {
  const el = qs(id);
  if (!el) return "";
  return String(el.value ?? "").trim();
}

function readBoolSelect(id, defaultValue = false) {
  const el = qs(id);
  if (!el) return defaultValue;
  return String(el.value ?? "").toLowerCase() === "true";
}

function setOptions(selectEl, options, { valueKey, labelKey, placeholder } = {}) {
  selectEl.innerHTML = "";
  if (placeholder) {
    const opt = document.createElement("option");
    opt.value = "";
    opt.textContent = placeholder;
    selectEl.appendChild(opt);
  }
  for (const o of options) {
    const opt = document.createElement("option");
    opt.value = o[valueKey];
    opt.textContent = o[labelKey];
    selectEl.appendChild(opt);
  }
}

function _setHint(id, message) {
  const el = qs(id);
  if (!el) return;
  el.textContent = message || "";
}

function _setDisabledInput(id, message) {
  const el = qs(id);
  if (!el) return;
  el.value = message || "";
}

function renderOverall(overall) {
  const grid = qs("overallGrid");
  grid.innerHTML = "";

  const absP90 = overall?.abs_percentiles_seconds?.p90 ?? null;
  const absP95 = overall?.abs_percentiles_seconds?.p95 ?? null;

  const items = [
    { label: "Samples", value: overall?.count ?? 0, raw: true },
    { label: "Bias (mean)", value: fmtSeconds(overall?.bias_mean_seconds) },
    { label: "MAE", value: fmtSeconds(overall?.mae_seconds) },
    { label: "RMSE", value: fmtSeconds(overall?.rmse_seconds) },
    { label: "Median", value: fmtSeconds(overall?.median_seconds) },
    { label: "Abs P90", value: fmtSeconds(absP90) },
    { label: "Abs P95", value: fmtSeconds(absP95) },
    { label: "Range", value: overall?.count ? `${fmtSeconds(overall.min_seconds)} … ${fmtSeconds(overall.max_seconds)}` : "—" },
  ];

  for (const it of items) {
    const div = document.createElement("div");
    div.className = "metric";
    div.innerHTML = `<div class="label">${it.label}</div><div class="value">${it.raw ? safeText(it.value) : it.value}</div>`;
    grid.appendChild(div);
  }
}

function renderTable(containerEl, rows, columns) {
  if (!rows || rows.length === 0) {
    containerEl.innerHTML = "<p class='hint'>No data.</p>";
    return;
  }
  const table = document.createElement("table");
  const thead = document.createElement("thead");
  const trh = document.createElement("tr");
  for (const c of columns) {
    const th = document.createElement("th");
    th.textContent = c.label;
    trh.appendChild(th);
  }
  thead.appendChild(trh);
  table.appendChild(thead);

  const tbody = document.createElement("tbody");
  for (const r of rows) {
    const tr = document.createElement("tr");
    for (const c of columns) {
      const td = document.createElement("td");
      td.textContent = c.render(r);
      tr.appendChild(td);
    }
    tbody.appendChild(tr);
  }
  table.appendChild(tbody);
  containerEl.innerHTML = "";
  containerEl.appendChild(table);
}

function renderTimeseries(points) {
  const svg = qs("tsChart");
  svg.innerHTML = "";
  const width = 900;
  const height = 240;
  const padX = 24;
  const padY = 20;

  if (!points || points.length < 2) {
    const text = document.createElementNS("http://www.w3.org/2000/svg", "text");
    text.setAttribute("x", "20");
    text.setAttribute("y", "120");
    text.setAttribute("fill", "rgba(148, 163, 184, 0.9)");
    text.textContent = "Not enough points to render.";
    svg.appendChild(text);
    return;
  }

  const xs = points.map((p) => new Date(p.arrived_at).getTime());
  const ys = points.map((p) => p.error_seconds);

  const minX = Math.min(...xs);
  const maxX = Math.max(...xs);
  const minY = Math.min(...ys);
  const maxY = Math.max(...ys);

  const xScale = (x) => {
    if (maxX === minX) return padX;
    return padX + ((x - minX) / (maxX - minX)) * (width - 2 * padX);
  };
  const yScale = (y) => {
    if (maxY === minY) return height / 2;
    return padY + (1 - (y - minY) / (maxY - minY)) * (height - 2 * padY);
  };

  // baseline y=0
  const y0 = yScale(0);
  const axis = document.createElementNS("http://www.w3.org/2000/svg", "line");
  axis.setAttribute("x1", "0");
  axis.setAttribute("x2", String(width));
  axis.setAttribute("y1", String(y0));
  axis.setAttribute("y2", String(y0));
  axis.setAttribute("stroke", "rgba(148, 163, 184, 0.35)");
  axis.setAttribute("stroke-width", "1");
  svg.appendChild(axis);

  const poly = document.createElementNS("http://www.w3.org/2000/svg", "polyline");
  const pts = xs.map((x, i) => `${xScale(x).toFixed(1)},${yScale(ys[i]).toFixed(1)}`).join(" ");
  poly.setAttribute("points", pts);
  poly.setAttribute("fill", "none");
  poly.setAttribute("stroke", "rgba(96, 165, 250, 0.95)");
  poly.setAttribute("stroke-width", "2");
  svg.appendChild(poly);

  const label = document.createElementNS("http://www.w3.org/2000/svg", "text");
  label.setAttribute("x", "12");
  label.setAttribute("y", "16");
  label.setAttribute("fill", "rgba(148, 163, 184, 0.9)");
  label.textContent = `error range: ${fmtSeconds(minY)} … ${fmtSeconds(maxY)}`;
  svg.appendChild(label);
}

function renderTransferRisk(data) {
  const grid = qs("transferGrid");
  grid.innerHTML = "";

  const missProb = data?.miss_probability;
  const riskScore = data?.risk_score;
  const expWait = data?.expected_additional_wait_seconds;
  const buffer = data?.buffer_seconds;
  const samples = data?.samples ?? 0;

  const items = [
    { label: "Samples", value: samples, raw: true },
    { label: "Buffer", value: fmtSeconds(buffer) },
    { label: "Miss probability", value: missProb === null || missProb === undefined ? "—" : `${(missProb * 100).toFixed(1)}%` },
    { label: "Risk score", value: riskScore === null || riskScore === undefined ? "—" : `${riskScore.toFixed(1)}` },
    { label: "Expected extra wait", value: expWait === null || expWait === undefined ? "—" : fmtSeconds(expWait) },
  ];

  for (const it of items) {
    const div = document.createElement("div");
    div.className = "metric";
    div.innerHTML = `<div class="label">${it.label}</div><div class="value">${it.raw ? safeText(it.value) : it.value}</div>`;
    grid.appendChild(div);
  }

  const recEl = qs("transferRecommendations");
  const recs = data?.recommended_buffer_seconds ?? [];
  const notes = data?.notes ?? [];

  let html = "";
  if (recs.length) {
    html += "<p class='hint'><strong>Recommended minimum buffer</strong> (seconds) to keep miss probability under target:</p>";
    html += "<table><thead><tr><th>Target miss</th><th>Min buffer</th></tr></thead><tbody>";
    for (const r of recs) {
      html += `<tr><td>${(r.target_miss_probability * 100).toFixed(0)}%</td><td>${fmtSeconds(r.recommended_min_buffer_seconds)}</td></tr>`;
    }
    html += "</tbody></table>";
  }
  if (notes.length) {
    html += "<p class='hint'><strong>Notes</strong>: " + notes.map((n) => safeText(n)).join(" ") + "</p>";
  }
  recEl.innerHTML = html || "<p class='hint'>No transfer risk data.</p>";
}

function renderBusRanking(data) {
  const container = qs("rankingTable");
  const details = qs("rankingDetails");
  if (details) details.textContent = "";

  const routes = data?.routes ?? [];
  if (!routes.length) {
    container.innerHTML = "<p class='hint'>No ranked routes. Collect ETA snapshots first.</p>";
    return;
  }

  const table = document.createElement("table");
  const thead = document.createElement("thead");
  thead.innerHTML =
    "<tr><th>Route</th><th>Score</th><th>Evaluations</th><th>MAE</th><th>Abs P90</th><th>Bias</th></tr>";
  table.appendChild(thead);

  const tbody = document.createElement("tbody");
  for (const r of routes) {
    const tr = document.createElement("tr");
    tr.style.cursor = "pointer";
    tr.addEventListener("click", () => {
      if (details) details.textContent = JSON.stringify(r, null, 2);
    });

    const routeLabel = safeText(r.route_name_zh || r.route_id);
    const score = r.score === null || r.score === undefined ? "—" : String(r.score.toFixed(1));
    const evals = safeText(r.evaluations ?? "");
    const mae = fmtSeconds(r.metrics?.mae_seconds ?? null);
    const absP90 = fmtSeconds(r.metrics?.abs_error_percentile_seconds ?? null);
    const bias = fmtSeconds(r.metrics?.bias_mean_seconds ?? null);

    const values = [routeLabel, score, evals, mae, absP90, bias];
    for (const v of values) {
      const td = document.createElement("td");
      td.textContent = safeText(v);
      tr.appendChild(td);
    }
    tbody.appendChild(tr);
  }
  table.appendChild(tbody);

  container.innerHTML = "";
  container.appendChild(table);

  if (details) details.textContent = JSON.stringify(routes[0], null, 2);
}

async function loadRoutes({ refresh }) {
  const city = qs("cityInput").value.trim();
  const url = new URL("/bus/routes", window.location.origin);
  if (city) url.searchParams.set("city", city);
  if (refresh) url.searchParams.set("refresh", "true");
  const data = await fetchJson(url.toString());

  const routes = data.routes.map((r) => ({
    route_uid: r.route_uid,
    label: `${safeText(r.route_name_zh || r.route_id || r.route_uid)} (${safeText(r.route_uid)})`,
  }));
  setOptions(qs("routeSelect"), routes, { valueKey: "route_uid", labelKey: "label" });
}

async function loadStops({ refresh }) {
  const city = qs("cityInput").value.trim();
  const routeId = qs("routeSelect").value;
  if (!routeId) return;

  const url = new URL("/bus/stops", window.location.origin);
  url.searchParams.set("route_id", routeId);
  if (city) url.searchParams.set("city", city);
  if (refresh) url.searchParams.set("refresh", "true");
  const data = await fetchJson(url.toString());

  const stops = data.stops.map((s) => ({
    stop_key: `${safeText(s.direction)}|${safeText(s.stop_uid)}`,
    label: `${safeText(s.stop_name_zh || s.stop_id || s.stop_uid)} [D${safeText(s.direction)} #${safeText(s.stop_sequence)}]`,
  }));
  setOptions(qs("stopSelect"), stops, { valueKey: "stop_key", labelKey: "label", placeholder: "All stops" });
}

function initDateRange() {
  const end = new Date();
  const start = new Date(end.getTime() - 24 * 3600 * 1000);

  const toLocalInput = (d) => {
    const pad = (n) => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
  };

  qs("startInput").value = toLocalInput(start);
  qs("endInput").value = toLocalInput(end);
}

async function loadMetrics() {
  const city = qs("cityInput").value.trim();
  const routeId = qs("routeSelect").value;
  const stopKey = qs("stopSelect").value;
  const { stop_uid: stopId, direction } = parseStopKey(stopKey);
  const start = qs("startInput").value;
  const end = qs("endInput").value;
  const horizon = qs("horizonInput").value;

  if (!routeId) throw new Error("Select a route first.");
  if (!start || !end) throw new Error("Provide start/end.");

  const url = new URL("/eta/metrics", window.location.origin);
  url.searchParams.set("route_id", routeId);
  url.searchParams.set("start", start);
  url.searchParams.set("end", end);
  if (city) url.searchParams.set("city", city);
  if (stopId) url.searchParams.set("stop_id", stopId);
  if (direction !== null) url.searchParams.set("direction", String(direction));
  if (horizon) url.searchParams.set("horizon_seconds", horizon);

  const data = await fetchJson(url.toString());
  renderOverall(data.overall);
  renderTimeseries(data.timeseries);

  renderTable(
    qs("bucketTable"),
    data.by_time_bucket,
    [
      { label: "Bucket", render: (r) => r.bucket },
      { label: "Samples", render: (r) => String(r.metrics.count) },
      { label: "Bias", render: (r) => fmtSeconds(r.metrics.bias_mean_seconds) },
      { label: "MAE", render: (r) => fmtSeconds(r.metrics.mae_seconds) },
      { label: "Abs P90", render: (r) => fmtSeconds(r.metrics.abs_percentiles_seconds?.p90 ?? null) },
    ]
  );

  renderTable(
    qs("stopTable"),
    data.by_stop.slice(0, 40),
    [
      { label: "Stop", render: (r) => safeText(r.stop_name_zh || r.stop_uid) },
      { label: "Samples", render: (r) => String(r.metrics.count) },
      { label: "Bias", render: (r) => fmtSeconds(r.metrics.bias_mean_seconds) },
      { label: "MAE", render: (r) => fmtSeconds(r.metrics.mae_seconds) },
      { label: "Abs P90", render: (r) => fmtSeconds(r.metrics.abs_percentiles_seconds?.p90 ?? null) },
    ]
  );
}

async function loadTransferRisk() {
  const city = qs("cityInput").value.trim();
  const routeId = qs("routeSelect").value;
  const stopKey = qs("stopSelect").value;
  const { stop_uid: stopId, direction } = parseStopKey(stopKey);
  const start = qs("startInput").value;
  const end = qs("endInput").value;
  const horizon = qs("horizonInput").value;

  const bufferMin = Number(qs("bufferMinutesInput").value);
  const headwayMin = Number(qs("headwayMinutesInput").value);

  if (!routeId) throw new Error("Select a route first.");
  if (!stopId) throw new Error("Select a specific stop for transfer risk.");
  if (!start || !end) throw new Error("Provide start/end.");
  if (Number.isNaN(bufferMin)) throw new Error("Invalid buffer minutes.");
  if (Number.isNaN(headwayMin)) throw new Error("Invalid headway minutes.");

  const url = new URL("/transfer/risk", window.location.origin);
  url.searchParams.set("route_id", routeId);
  url.searchParams.set("stop_id", stopId);
  if (direction !== null) url.searchParams.set("direction", String(direction));
  url.searchParams.set("start", start);
  url.searchParams.set("end", end);
  url.searchParams.set("buffer_seconds", String(bufferMin * 60));
  url.searchParams.set("headway_seconds", String(headwayMin * 60));
  if (city) url.searchParams.set("city", city);
  if (horizon) url.searchParams.set("horizon_seconds", horizon);

  const data = await fetchJson(url.toString());
  renderTransferRisk(data);
}

async function loadBusRanking() {
  const city = qs("cityInput").value.trim();
  const start = qs("startInput").value;
  const end = qs("endInput").value;
  const horizon = qs("horizonInput").value;

  const topN = qs("rankTopNInput").value;
  const minObs = qs("rankMinObsInput").value;

  if (!start || !end) throw new Error("Provide start/end.");

  const url = new URL("/ranking/bus", window.location.origin);
  url.searchParams.set("start", start);
  url.searchParams.set("end", end);
  if (city) url.searchParams.set("city", city);
  if (horizon) url.searchParams.set("horizon_seconds", horizon);
  if (topN) url.searchParams.set("top_n", topN);
  if (minObs) url.searchParams.set("min_observations", minObs);

  const data = await fetchJson(url.toString());
  renderBusRanking(data);
}

let lastSettings = null;

function _fillControlCenterFromSettings(settings) {
  if (!settings) return;

  const opsCity = qs("opsCityInput");
  if (opsCity && !opsCity.value) opsCity.value = safeText(settings?.tdx?.default_city || "");

  const opsOperator = qs("opsMetroOperatorInput");
  if (opsOperator && !opsOperator.value) opsOperator.value = safeText(settings?.tdx?.default_metro_operator || "");

  const pollCycle = qs("opsPollCycleInput");
  if (pollCycle) {
    const v = settings?.ingestion?.eta_multi_cycle_interval_seconds;
    if (Number.isFinite(Number(v))) pollCycle.placeholder = `Use config default (${v}s)`;
  }

  const pollBetween = qs("opsPollBetweenInput");
  if (pollBetween) {
    const v = settings?.ingestion?.eta_multi_between_routes_seconds;
    if (Number.isFinite(Number(v))) pollBetween.placeholder = `Use config default (${v}s)`;
  }

  const originRadius = qs("cfgOriginRadiusInput");
  if (originRadius) originRadius.value = safeText(settings?.candidates?.bus_direct?.origin_radius_meters ?? "");

  const destRadius = qs("cfgDestRadiusInput");
  if (destRadius) destRadius.value = safeText(settings?.candidates?.bus_direct?.destination_radius_meters ?? "");

  const transferRadius = qs("cfgTransferRadiusInput");
  if (transferRadius) transferRadius.value = safeText(settings?.candidates?.bus_to_bus?.transfer_radius_meters ?? "");

  const maxDirect = qs("cfgMaxDirectInput");
  if (maxDirect) maxDirect.value = safeText(settings?.candidates?.bus_direct?.max_candidates ?? "");

  const maxBusToBus = qs("cfgMaxBusToBusInput");
  if (maxBusToBus) maxBusToBus.value = safeText(settings?.candidates?.bus_to_bus?.max_candidates ?? "");

  const maxBusToMetro = qs("cfgMaxBusToMetroInput");
  if (maxBusToMetro) maxBusToMetro.value = safeText(settings?.candidates?.bus_to_metro?.max_candidates ?? "");

  const wBus = qs("cfgCommuteWeightBusInput");
  if (wBus) wBus.value = safeText(settings?.commute?.weights?.bus_reliability ?? "");

  const wTransfer = qs("cfgCommuteWeightTransferInput");
  if (wTransfer) wTransfer.value = safeText(settings?.commute?.weights?.transfer_reliability ?? "");

  const transferBuffer = qs("cfgTransferBufferInput");
  if (transferBuffer) transferBuffer.value = safeText(settings?.commute?.default_transfer_buffer_seconds ?? "");
}

async function loadCurrentSettings() {
  _setHint("cfgStatus", "Loading current settings...");
  const url = new URL("/settings", window.location.origin);
  const settings = await fetchJson(url.toString());
  lastSettings = settings;
  _fillControlCenterFromSettings(settings);
  _setHint("cfgStatus", "Loaded.");
  return settings;
}

function _buildSettingsPatchFromInputs() {
  const patch = {};

  const originRadius = readNumberInput("cfgOriginRadiusInput");
  if (originRadius !== null) {
    patch.candidates = patch.candidates || {};
    patch.candidates.bus_direct = patch.candidates.bus_direct || {};
    patch.candidates.bus_direct.origin_radius_meters = originRadius;
    patch.candidates.bus_to_bus = patch.candidates.bus_to_bus || {};
    patch.candidates.bus_to_bus.origin_radius_meters = originRadius;
    patch.candidates.bus_to_metro = patch.candidates.bus_to_metro || {};
    patch.candidates.bus_to_metro.origin_radius_meters = originRadius;
  }

  const destRadius = readNumberInput("cfgDestRadiusInput");
  if (destRadius !== null) {
    patch.candidates = patch.candidates || {};
    patch.candidates.bus_direct = patch.candidates.bus_direct || {};
    patch.candidates.bus_direct.destination_radius_meters = destRadius;
    patch.candidates.bus_to_bus = patch.candidates.bus_to_bus || {};
    patch.candidates.bus_to_bus.destination_radius_meters = destRadius;
    patch.candidates.bus_to_metro = patch.candidates.bus_to_metro || {};
    patch.candidates.bus_to_metro.destination_station_radius_meters = destRadius;
  }

  const transferRadius = readNumberInput("cfgTransferRadiusInput");
  if (transferRadius !== null) {
    patch.candidates = patch.candidates || {};
    patch.candidates.bus_to_bus = patch.candidates.bus_to_bus || {};
    patch.candidates.bus_to_bus.transfer_radius_meters = transferRadius;
    patch.candidates.bus_to_metro = patch.candidates.bus_to_metro || {};
    patch.candidates.bus_to_metro.station_radius_meters = transferRadius;
  }

  const maxDirect = readNumberInput("cfgMaxDirectInput", { integer: true });
  if (maxDirect !== null) {
    patch.candidates = patch.candidates || {};
    patch.candidates.bus_direct = patch.candidates.bus_direct || {};
    patch.candidates.bus_direct.max_candidates = maxDirect;
  }

  const maxBusToBus = readNumberInput("cfgMaxBusToBusInput", { integer: true });
  if (maxBusToBus !== null) {
    patch.candidates = patch.candidates || {};
    patch.candidates.bus_to_bus = patch.candidates.bus_to_bus || {};
    patch.candidates.bus_to_bus.max_candidates = maxBusToBus;
  }

  const maxBusToMetro = readNumberInput("cfgMaxBusToMetroInput", { integer: true });
  if (maxBusToMetro !== null) {
    patch.candidates = patch.candidates || {};
    patch.candidates.bus_to_metro = patch.candidates.bus_to_metro || {};
    patch.candidates.bus_to_metro.max_candidates = maxBusToMetro;
  }

  const wBus = readNumberInput("cfgCommuteWeightBusInput");
  if (wBus !== null) {
    patch.commute = patch.commute || {};
    patch.commute.weights = patch.commute.weights || {};
    patch.commute.weights.bus_reliability = wBus;
  }

  const wTransfer = readNumberInput("cfgCommuteWeightTransferInput");
  if (wTransfer !== null) {
    patch.commute = patch.commute || {};
    patch.commute.weights = patch.commute.weights || {};
    patch.commute.weights.transfer_reliability = wTransfer;
  }

  const transferBuffer = readNumberInput("cfgTransferBufferInput");
  if (transferBuffer !== null) {
    patch.commute = patch.commute || {};
    patch.commute.default_transfer_buffer_seconds = transferBuffer;
  }

  return patch;
}

async function applyRuntimeSettings({ persist = false } = {}) {
  const patch = _buildSettingsPatchFromInputs();
  const keys = Object.keys(patch);
  if (!keys.length) {
    _setHint("cfgStatus", "No changes to apply.");
    return;
  }

  _setHint("cfgStatus", persist ? "Saving settings..." : "Applying settings...");
  const url = new URL("/settings/apply", window.location.origin);
  const persistPath = persist ? "configs/overrides.local.yaml" : null;
  const res = await postJson(url.toString(), { patch, persist_path: persistPath });
  _setHint("cfgStatus", res?.note ? `Applied. ${res.note}` : "Applied.");
  await loadCurrentSettings();
}

function _formatJob(job, { name }) {
  if (!job) return `${name}: idle`;
  const parts = [`${name}: ${job.status}`];
  if (job.thread_alive) parts.push("thread_alive");
  if (job.stop_requested) parts.push("stop_requested");
  const prog = job.progress || {};
  if (prog.cached_routes !== undefined && prog.total_routes !== undefined) {
    parts.push(`cached_routes=${prog.cached_routes}/${prog.total_routes}`);
  }
  if (prog.inserted_total !== undefined) parts.push(`inserted_total=${prog.inserted_total}`);
  if (prog.cycles !== undefined) parts.push(`cycles=${prog.cycles}`);
  if (prog.last_route_uid) parts.push(`last_route=${prog.last_route_uid}`);
  if (job.error) parts.push(`error=${job.error}`);
  return parts.join(" • ");
}

async function refreshControlCenter() {
  _setDisabledInput("cacheStatusInput", "Loading...");
  _setDisabledInput("opsStatusInput", "Loading...");
  _setHint("opsDetails", "");

  const city = readTextInput("opsCityInput");
  const operator = readTextInput("opsMetroOperatorInput");

  const cacheUrl = new URL("/cache/status", window.location.origin);
  if (city) cacheUrl.searchParams.set("city", city);
  if (operator) cacheUrl.searchParams.set("metro_operator", operator);
  const cache = await fetchJson(cacheUrl.toString());

  const cacheSummary = `routes=${cache?.bus_routes?.rows ?? 0}, stops=${cache?.bus_route_stops?.rows ?? 0}, metro=${cache?.metro_stations?.rows ?? 0}`;
  _setDisabledInput("cacheStatusInput", cacheSummary);

  const opsUrl = new URL("/ops/status", window.location.origin);
  const ops = await fetchJson(opsUrl.toString());

  const jobCacheBus = ops?.cache_bus_city || null;
  const jobCacheMetro = ops?.cache_metro || null;
  const jobPoll = ops?.poll_eta_multi || null;

  const opsSummary = [
    jobCacheBus?.status || "idle",
    jobCacheMetro?.status || "idle",
    jobPoll?.status || "idle",
  ].join(" / ");
  _setDisabledInput("opsStatusInput", opsSummary);

  const lines = [
    _formatJob(jobCacheBus, { name: "cache_bus_city" }),
    _formatJob(jobCacheMetro, { name: "cache_metro" }),
    _formatJob(jobPoll, { name: "poll_eta_multi" }),
  ];
  _setHint("opsDetails", lines.join("\n"));

  const pre = qs("opsStatusJson");
  if (pre) pre.textContent = JSON.stringify({ cache, ops }, null, 2);
}

async function opsCacheBusCityStart() {
  const body = {
    city: readTextInput("opsCityInput") || null,
    refresh: readBoolSelect("opsRefreshSelect", false),
    max_routes: readNumberInput("opsCacheMaxRoutesInput", { integer: true, allowEmpty: false }) ?? 0,
    sleep_seconds: readNumberInput("opsCacheSleepInput", { allowEmpty: false }) ?? 0,
  };
  const url = new URL("/ops/cache/bus_city/start", window.location.origin);
  await postJson(url.toString(), body);
}

async function opsCacheBusCityStop() {
  const url = new URL("/ops/cache/bus_city/stop", window.location.origin);
  await postJson(url.toString());
}

async function opsCacheMetroStart() {
  const body = {
    operator: readTextInput("opsMetroOperatorInput") || null,
    refresh: readBoolSelect("opsRefreshSelect", false),
  };
  const url = new URL("/ops/cache/metro/start", window.location.origin);
  await postJson(url.toString(), body);
}

function _parseRouteIds(value) {
  return String(value || "")
    .split(/[,\s]+/g)
    .map((s) => s.trim())
    .filter(Boolean);
}

async function opsPollEtaStart() {
  const routes = _parseRouteIds(readTextInput("opsPollRoutesInput"));
  const body = {
    city: readTextInput("opsCityInput") || null,
    route_ids: routes,
    from_commute_plans: readBoolSelect("opsPollFromPlansSelect", true),
    cycle_interval_seconds: readNumberInput("opsPollCycleInput", { integer: true }) ?? 0,
    between_routes_seconds: readNumberInput("opsPollBetweenInput", { integer: true }) ?? 0,
  };
  const url = new URL("/ops/poll_eta_multi/start", window.location.origin);
  await postJson(url.toString(), body);
}

async function opsPollEtaStop() {
  const url = new URL("/ops/poll_eta_multi/stop", window.location.origin);
  await postJson(url.toString());
}

let paletteCommands = [];
let paletteFiltered = [];
let paletteActiveIndex = 0;
let activeModal = null; // null | "palette" | "hotkeys"

function isModalOpen() {
  return activeModal !== null;
}

function closeModals() {
  activeModal = null;
  hideEl(qs("modalBackdrop"));
  hideEl(qs("paletteModal"));
  hideEl(qs("hotkeysModal"));
}

function openPalette() {
  activeModal = "palette";
  showEl(qs("modalBackdrop"));
  showEl(qs("paletteModal"));
  hideEl(qs("hotkeysModal"));

  const input = qs("paletteSearchInput");
  if (input) {
    input.value = "";
    input.focus();
  }
  paletteActiveIndex = 0;
  renderPalette();
}

function openHotkeys() {
  activeModal = "hotkeys";
  showEl(qs("modalBackdrop"));
  showEl(qs("hotkeysModal"));
  hideEl(qs("paletteModal"));
  renderHotkeys();
}

function buildCommands() {
  const wrap = (fn) => async () => {
    try {
      await fn();
    } catch (e) {
      console.error(e);
      alert(e.message || String(e));
    }
  };

  paletteCommands = [
    { title: "Control Center: Refresh status", shortcut: "Shift+R", run: wrap(refreshControlCenter) },
    { title: "Routes: Refresh routes", shortcut: "", run: wrap(async () => loadRoutes({ refresh: true })) },
    { title: "ETA: Load metrics", shortcut: "", run: wrap(loadMetrics) },
    { title: "Transfer: Compute risk (bus → metro)", shortcut: "", run: wrap(loadTransferRisk) },
    { title: "Ranking: Rank bus routes", shortcut: "", run: wrap(loadBusRanking) },
    { title: "Commute: Recommend configured plans", shortcut: "", run: wrap(loadCommuteRecommendations) },
    { title: "Candidates: Generate", shortcut: "G", run: wrap(loadCandidates) },
    { title: "Candidates: Score", shortcut: "Shift+G", run: wrap(scoreCandidates) },
    { title: "Candidates: Save scored Top N", shortcut: "", run: wrap(saveTopCandidatesAsPlans) },
    { title: "Candidates: Save all as plans", shortcut: "", run: wrap(saveCandidatesAsPlans) },
    { title: "Ops: Cache bus city", shortcut: "", run: wrap(async () => (await opsCacheBusCityStart(), await refreshControlCenter())) },
    { title: "Ops: Stop bus cache", shortcut: "", run: wrap(async () => (await opsCacheBusCityStop(), await refreshControlCenter())) },
    { title: "Ops: Cache metro", shortcut: "", run: wrap(async () => (await opsCacheMetroStart(), await refreshControlCenter())) },
    { title: "Ops: Start ETA polling", shortcut: "", run: wrap(async () => (await opsPollEtaStart(), await refreshControlCenter())) },
    { title: "Ops: Stop ETA polling", shortcut: "", run: wrap(async () => (await opsPollEtaStop(), await refreshControlCenter())) },
    { title: "Settings: Load current", shortcut: "", run: wrap(loadCurrentSettings) },
    { title: "Settings: Apply runtime", shortcut: "", run: wrap(async () => applyRuntimeSettings({ persist: false })) },
    { title: "Settings: Save overrides.local.yaml", shortcut: "", run: wrap(async () => applyRuntimeSettings({ persist: true })) },
    { title: "UI: Open hotkeys", shortcut: "?", run: wrap(openHotkeys) },
  ];
}

function _filterCommands(query) {
  const q = String(query || "").trim().toLowerCase();
  if (!q) return paletteCommands;
  return paletteCommands.filter((c) => c.title.toLowerCase().includes(q));
}

function renderPalette() {
  const listEl = qs("paletteList");
  if (!listEl) return;

  const query = readTextInput("paletteSearchInput");
  paletteFiltered = _filterCommands(query);
  paletteActiveIndex = Math.max(0, Math.min(paletteActiveIndex, Math.max(0, paletteFiltered.length - 1)));

  listEl.innerHTML = "";
  if (!paletteFiltered.length) {
    const empty = document.createElement("div");
    empty.className = "palette-item";
    empty.innerHTML = "<div class='palette-title'>No commands</div>";
    listEl.appendChild(empty);
    return;
  }

  paletteFiltered.forEach((cmd, idx) => {
    const row = document.createElement("div");
    row.className = "palette-item" + (idx === paletteActiveIndex ? " active" : "");
    row.addEventListener("click", async () => {
      closeModals();
      await cmd.run();
    });

    const title = document.createElement("div");
    title.className = "palette-title";
    title.textContent = cmd.title;

    const shortcut = document.createElement("div");
    shortcut.className = "palette-shortcut";
    shortcut.textContent = cmd.shortcut || "";

    row.appendChild(title);
    row.appendChild(shortcut);
    listEl.appendChild(row);
  });
}

function renderHotkeys() {
  const listEl = qs("hotkeysList");
  if (!listEl) return;

  const rows = [
    { k: "Ctrl/Cmd+K", d: "Open command palette" },
    { k: "?", d: "Open hotkeys" },
    { k: "Esc", d: "Close overlays" },
    { k: "W/A/S/D", d: "Nudge coordinates (selected target)" },
    { k: "Shift+W/A/S/D", d: "Nudge coordinates (5× step)" },
    { k: "Q / E", d: "Set nudge target: origin / destination" },
    { k: "[ / ]", d: "Decrease / increase nudge step" },
    { k: "G", d: "Generate candidates" },
    { k: "Shift+G", d: "Score candidates" },
  ];

  listEl.innerHTML = "";
  for (const r of rows) {
    const row = document.createElement("div");
    row.className = "hotkey-row";

    const k = document.createElement("div");
    k.className = "k";
    k.textContent = r.k;

    const d = document.createElement("div");
    d.className = "d";
    d.textContent = r.d;

    row.appendChild(k);
    row.appendChild(d);
    listEl.appendChild(row);
  }
}

function _getNudgeTarget() {
  const target = readTextInput("coordNudgeTargetSelect") || "origin";
  if (target === "dest") return { latId: "destLatInput", lonId: "destLonInput", label: "destination" };
  return { latId: "originLatInput", lonId: "originLonInput", label: "origin" };
}

function _setNudgeTarget(value) {
  const sel = qs("coordNudgeTargetSelect");
  if (!sel) return;
  sel.value = value;
}

function _metersToLatDegrees(meters) {
  return meters / 111_320;
}

function _metersToLonDegrees(meters, atLatDegrees) {
  const latRad = (atLatDegrees * Math.PI) / 180.0;
  const denom = 111_320 * Math.cos(latRad);
  if (!denom) return 0;
  return meters / denom;
}

function nudgeCoordinates({ dxMeters = 0, dyMeters = 0 }) {
  const step = readNumberInput("coordNudgeMetersInput", { allowEmpty: false }) ?? 20;
  const scale = Number.isFinite(step) ? Number(step) : 20;
  const dx = dxMeters * scale;
  const dy = dyMeters * scale;

  const target = _getNudgeTarget();
  const latEl = qs(target.latId);
  const lonEl = qs(target.lonId);
  if (!latEl || !lonEl) throw new Error("Coordinate inputs not found.");

  const lat = Number(latEl.value);
  const lon = Number(lonEl.value);
  if (!Number.isFinite(lat) || !Number.isFinite(lon)) {
    throw new Error(`Invalid ${target.label} lat/lon.`);
  }

  const newLat = lat + _metersToLatDegrees(dy);
  const newLon = lon + _metersToLonDegrees(dx, lat);

  latEl.value = newLat.toFixed(6);
  lonEl.value = newLon.toFixed(6);
}

function adjustNudgeStep(multiplier) {
  const el = qs("coordNudgeMetersInput");
  if (!el) return;
  const v = Number(el.value);
  const next = Number.isFinite(v) ? Math.max(1, Math.round(v * multiplier)) : 20;
  el.value = String(next);
}

function renderCommuteRecommendations(data) {
  const container = qs("commuteTable");
  const details = qs("commuteDetails");
  const status = qs("commuteStatus");
  if (details) details.textContent = "";
  if (status) status.value = "Loaded";

  const plans = data?.plans ?? [];
  if (!plans.length) {
    container.innerHTML =
      "<p class='hint'>No configured commute plans. Add entries under <code>commute.plans</code> in <code>configs/default.yaml</code>.</p>";
    return;
  }

  const table = document.createElement("table");
  const thead = document.createElement("thead");
  thead.innerHTML =
    "<tr><th>Plan</th><th>Score</th><th>Bus score</th><th>Transfer success</th><th>Transfers</th><th>Extra wait</th><th>Notes</th></tr>";
  table.appendChild(thead);

  const tbody = document.createElement("tbody");
  for (const p of plans) {
    const plan = p.plan || {};
    const tr = document.createElement("tr");
    tr.style.cursor = "pointer";
    tr.addEventListener("click", () => {
      if (details) details.textContent = JSON.stringify(p, null, 2);
    });

    const planLabel = safeText(plan.name || plan.id || "");
    const score = p.score === null || p.score === undefined ? "—" : String(p.score.toFixed(1));
    const busScore = p.bus_score === null || p.bus_score === undefined ? "—" : String(p.bus_score.toFixed(1));
    const transferSuccess =
      p.transfer_success_probability === null || p.transfer_success_probability === undefined
        ? "—"
        : `${(p.transfer_success_probability * 100).toFixed(1)}%`;
    const transfers = p.transfer_count === null || p.transfer_count === undefined ? "—" : String(p.transfer_count);
    const extraWait =
      p.expected_additional_wait_seconds_total === null || p.expected_additional_wait_seconds_total === undefined
        ? "—"
        : fmtSeconds(p.expected_additional_wait_seconds_total);
    const notes = (p.notes || []).slice(0, 2).join(" ");

    const values = [planLabel, score, busScore, transferSuccess, transfers, extraWait, notes];
    for (const v of values) {
      const td = document.createElement("td");
      td.textContent = safeText(v);
      tr.appendChild(td);
    }
    tbody.appendChild(tr);
  }
  table.appendChild(tbody);

  container.innerHTML = "";
  container.appendChild(table);

  if (details) details.textContent = JSON.stringify(plans[0], null, 2);
}

let lastCandidatePlans = [];
let lastCandidatesRaw = null;
let lastCandidateSelectedPlans = [];

function _extractCandidateRow(plan, type) {
  const legs = plan.legs || [];
  const busLegs = legs.filter((l) => l && (l.mode === "bus" || l.bus));
  const metroLeg = legs.find((l) => l && (l.mode === "metro" || l.metro)) || null;

  const bus1 = busLegs.length > 0 ? busLegs[0].bus || {} : {};
  const bus2 = busLegs.length > 1 ? busLegs[1].bus || {} : null;
  const transfer = busLegs.length > 0 ? busLegs[0].transfer || null : null;
  const metro = metroLeg ? metroLeg.metro || null : null;

  let routeLabel = bus1.route_id || "";
  if (bus2) routeLabel = `${bus1.route_id || ""} → ${bus2.route_id || ""}`;
  else if (metro) routeLabel = `${bus1.route_id || ""} → metro`;

  const dirLabel = bus2 ? `${bus1.direction ?? ""}→${bus2.direction ?? ""}` : bus1.direction ?? "";
  const stopLabel = bus2 ? `${bus1.stop_id || ""} → ${bus2.stop_id || ""}` : bus1.stop_id || "";

  let to = "—";
  if (transfer?.to_mode === "metro") {
    const from = transfer.to_station_name_zh || transfer.to_station_id || "";
    const toStation = metro ? metro.to_station_name_zh || metro.to_station_id || "" : "";
    to = toStation ? `metro:${from}→${toStation}` : `metro:${from}`;
  } else if (transfer?.to_mode === "bus") {
    to = `bus:${transfer.to_route_id || (bus2 ? bus2.route_id || "" : "")}`;
  }

  return {
    type,
    id: plan.id,
    name: plan.name,
    route_id: routeLabel,
    direction: dirLabel,
    stop_id: stopLabel,
    to,
  };
}

function renderCandidateRecommendations(data) {
  const container = qs("candidatesTable");
  const details = qs("candidatesDetails");
  const status = qs("candidatesStatus");
  if (details) details.textContent = "";
  if (status) status.value = "Scored";

  const plans = data?.plans ?? [];
  if (!plans.length) {
    container.innerHTML =
      "<p class='hint'>No scored candidates. You may need ETA snapshots in SQLite first.</p>";
    return;
  }

  const table = document.createElement("table");
  const thead = document.createElement("thead");
  thead.innerHTML =
    "<tr><th>Plan</th><th>Score</th><th>Bus score</th><th>Transfer success</th><th>Transfers</th><th>Extra wait</th><th>Notes</th></tr>";
  table.appendChild(thead);

  const tbody = document.createElement("tbody");
  for (const p of plans) {
    const plan = p.plan || {};
    const tr = document.createElement("tr");
    tr.style.cursor = "pointer";
    tr.addEventListener("click", () => {
      if (details) details.textContent = JSON.stringify(p, null, 2);
    });

    const planLabel = safeText(plan.name || plan.id || "");
    const score = p.score === null || p.score === undefined ? "—" : String(p.score.toFixed(1));
    const busScore = p.bus_score === null || p.bus_score === undefined ? "—" : String(p.bus_score.toFixed(1));
    const transferSuccess =
      p.transfer_success_probability === null || p.transfer_success_probability === undefined
        ? "—"
        : `${(p.transfer_success_probability * 100).toFixed(1)}%`;
    const transfers = p.transfer_count === null || p.transfer_count === undefined ? "—" : String(p.transfer_count);
    const extraWait =
      p.expected_additional_wait_seconds_total === null || p.expected_additional_wait_seconds_total === undefined
        ? "—"
        : fmtSeconds(p.expected_additional_wait_seconds_total);
    const notes = (p.notes || []).slice(0, 2).join(" ");

    const values = [planLabel, score, busScore, transferSuccess, transfers, extraWait, notes];
    for (const v of values) {
      const td = document.createElement("td");
      td.textContent = safeText(v);
      tr.appendChild(td);
    }
    tbody.appendChild(tr);
  }
  table.appendChild(tbody);

  container.innerHTML = "";
  container.appendChild(table);
  if (details) details.textContent = JSON.stringify(plans[0], null, 2);
}

function renderCandidates(data) {
  lastCandidatesRaw = data;
  const status = qs("candidatesStatus");
  if (status) status.value = "Loaded";

  const summary = qs("candidatesSummary");
  const busStops = data?.data_status?.bus_route_stops_rows ?? 0;
  const metroStations = data?.data_status?.metro_stations_rows ?? 0;
  const c1 = data?.count?.bus_direct ?? 0;
  const c2 = data?.count?.bus_to_metro ?? 0;
  const c3 = data?.count?.bus_to_bus ?? 0;
  if (summary) {
    summary.textContent = `Cached route stops: ${busStops}. Cached metro stations: ${metroStations}. Candidates: bus_direct=${c1}, bus_to_metro=${c2}, bus_to_bus=${c3}.`;
  }

  const combined = [];
  for (const p of data?.bus_direct ?? []) combined.push(_extractCandidateRow(p, "bus_direct"));
  for (const p of data?.bus_to_metro ?? []) combined.push(_extractCandidateRow(p, "bus_to_metro"));
  for (const p of data?.bus_to_bus ?? []) combined.push(_extractCandidateRow(p, "bus_to_bus"));
  lastCandidatePlans = [...(data?.bus_direct ?? []), ...(data?.bus_to_metro ?? []), ...(data?.bus_to_bus ?? [])];

  const container = qs("candidatesTable");
  const details = qs("candidatesDetails");
  if (details) details.textContent = "";

  if (!combined.length) {
    container.innerHTML =
      "<p class='hint'>No candidates. You may need to cache bus route stops (cache_bus_city) and metro stations (cache_metro) first.</p>";
    return;
  }

  const table = document.createElement("table");
  const thead = document.createElement("thead");
  thead.innerHTML = "<tr><th>Type</th><th>Name</th><th>Route</th><th>Dir</th><th>Stop</th><th>Transfer to</th></tr>";
  table.appendChild(thead);

  const tbody = document.createElement("tbody");
  const planById = new Map();
  for (const p of lastCandidatePlans) planById.set(p.id, p);

  for (const r of combined) {
    const tr = document.createElement("tr");
    tr.style.cursor = "pointer";
    tr.addEventListener("click", () => {
      const plan = planById.get(r.id);
      if (details) details.textContent = JSON.stringify(plan, null, 2);
    });
    const values = [r.type, r.name, r.route_id, String(r.direction), r.stop_id, r.to];
    for (const v of values) {
      const td = document.createElement("td");
      td.textContent = safeText(v);
      tr.appendChild(td);
    }
    tbody.appendChild(tr);
  }
  table.appendChild(tbody);
  container.innerHTML = "";
  container.appendChild(table);

  if (details) details.textContent = JSON.stringify(lastCandidatePlans[0], null, 2);
}

async function loadCandidates() {
  const status = qs("candidatesStatus");
  if (status) status.value = "Loading...";

  const city = qs("cityInput").value.trim();
  const originLat = Number(qs("originLatInput").value);
  const originLon = Number(qs("originLonInput").value);
  const destLat = Number(qs("destLatInput").value);
  const destLon = Number(qs("destLonInput").value);
  const metroOperator = qs("metroOperatorInput").value.trim();

  if (!Number.isFinite(originLat) || !Number.isFinite(originLon)) throw new Error("Invalid origin lat/lon.");
  if (!Number.isFinite(destLat) || !Number.isFinite(destLon)) throw new Error("Invalid destination lat/lon.");

  const url = new URL("/commute/candidates", window.location.origin);
  url.searchParams.set("origin_lat", String(originLat));
  url.searchParams.set("origin_lon", String(originLon));
  url.searchParams.set("dest_lat", String(destLat));
  url.searchParams.set("dest_lon", String(destLon));
  if (city) url.searchParams.set("city", city);
  if (metroOperator) url.searchParams.set("metro_operator", metroOperator);

  const data = await fetchJson(url.toString());
  renderCandidates(data);
}

async function scoreCandidates() {
  const status = qs("candidatesStatus");
  if (status) status.value = "Scoring...";

  const city = qs("cityInput").value.trim();
  const originLat = Number(qs("originLatInput").value);
  const originLon = Number(qs("originLonInput").value);
  const destLat = Number(qs("destLatInput").value);
  const destLon = Number(qs("destLonInput").value);
  const metroOperator = qs("metroOperatorInput").value.trim();
  const start = qs("startInput").value;
  const end = qs("endInput").value;
  const horizon = qs("horizonInput").value;
  const topN = qs("candidatesTopNInput").value;

  if (!Number.isFinite(originLat) || !Number.isFinite(originLon)) throw new Error("Invalid origin lat/lon.");
  if (!Number.isFinite(destLat) || !Number.isFinite(destLon)) throw new Error("Invalid destination lat/lon.");
  if (!start || !end) throw new Error("Provide start/end.");

  const url = new URL("/commute/candidates/recommendations", window.location.origin);
  url.searchParams.set("origin_lat", String(originLat));
  url.searchParams.set("origin_lon", String(originLon));
  url.searchParams.set("dest_lat", String(destLat));
  url.searchParams.set("dest_lon", String(destLon));
  url.searchParams.set("start", start);
  url.searchParams.set("end", end);
  if (city) url.searchParams.set("city", city);
  if (metroOperator) url.searchParams.set("metro_operator", metroOperator);
  if (horizon) url.searchParams.set("horizon_seconds", horizon);
  if (topN) url.searchParams.set("top_n", topN);

  const data = await fetchJson(url.toString());
  renderCandidates(data.candidates);
  renderCandidateRecommendations(data.recommendations);
  lastCandidateSelectedPlans = (data?.recommendations?.plans ?? []).map((p) => p.plan);
}

async function saveCandidatesAsPlans() {
  if (!lastCandidatePlans || lastCandidatePlans.length === 0) {
    throw new Error("No candidates to save. Generate candidates first.");
  }
  const url = new URL("/commute/plans/save", window.location.origin);
  const res = await postJson(url.toString(), { plans: lastCandidatePlans });
  alert(`Saved ${res.saved} plans to ${res.path}.`);
}

async function saveTopCandidatesAsPlans() {
  if (!lastCandidateSelectedPlans || lastCandidateSelectedPlans.length === 0) {
    throw new Error("No scored candidates to save. Score candidates first.");
  }
  const url = new URL("/commute/plans/save", window.location.origin);
  const res = await postJson(url.toString(), { plans: lastCandidateSelectedPlans });
  alert(`Saved ${res.saved} plans to ${res.path}.`);
}

async function loadCommuteRecommendations() {
  const status = qs("commuteStatus");
  if (status) status.value = "Loading...";

  const city = qs("cityInput").value.trim();
  const start = qs("startInput").value;
  const end = qs("endInput").value;
  const horizon = qs("horizonInput").value;
  const topN = qs("commuteTopNInput").value;

  if (!start || !end) throw new Error("Provide start/end.");

  const url = new URL("/commute/recommendations", window.location.origin);
  url.searchParams.set("start", start);
  url.searchParams.set("end", end);
  if (city) url.searchParams.set("city", city);
  if (horizon) url.searchParams.set("horizon_seconds", horizon);
  if (topN) url.searchParams.set("top_n", topN);

  const data = await fetchJson(url.toString());
  renderCommuteRecommendations(data);
}

async function main() {
  initDateRange();
  try {
    await loadCurrentSettings();
  } catch (e) {
    console.warn("Failed to load /settings", e);
    _setHint("cfgStatus", "Failed to load current settings.");
  }

  try {
    await refreshControlCenter();
  } catch (e) {
    console.warn("Failed to load control center status", e);
    _setDisabledInput("cacheStatusInput", "Unavailable");
    _setDisabledInput("opsStatusInput", "Unavailable");
  }

  await loadRoutes({ refresh: false });
  await loadStops({ refresh: false });

  buildCommands();

  const paletteBtn = qs("paletteBtn");
  if (paletteBtn) paletteBtn.addEventListener("click", openPalette);

  const hotkeysBtn = qs("hotkeysBtn");
  if (hotkeysBtn) hotkeysBtn.addEventListener("click", openHotkeys);

  const paletteCloseBtn = qs("paletteCloseBtn");
  if (paletteCloseBtn) paletteCloseBtn.addEventListener("click", closeModals);

  const hotkeysCloseBtn = qs("hotkeysCloseBtn");
  if (hotkeysCloseBtn) hotkeysCloseBtn.addEventListener("click", closeModals);

  const backdrop = qs("modalBackdrop");
  if (backdrop) backdrop.addEventListener("click", closeModals);

  const paletteSearch = qs("paletteSearchInput");
  if (paletteSearch) {
    paletteSearch.addEventListener("input", () => renderPalette());
    paletteSearch.addEventListener("keydown", async (ev) => {
      if (ev.key === "Escape") {
        ev.preventDefault();
        closeModals();
        return;
      }
      if (ev.key === "ArrowDown") {
        ev.preventDefault();
        paletteActiveIndex = Math.min(paletteActiveIndex + 1, Math.max(0, paletteFiltered.length - 1));
        renderPalette();
        return;
      }
      if (ev.key === "ArrowUp") {
        ev.preventDefault();
        paletteActiveIndex = Math.max(0, paletteActiveIndex - 1);
        renderPalette();
        return;
      }
      if (ev.key === "Enter") {
        ev.preventDefault();
        const cmd = paletteFiltered[paletteActiveIndex];
        if (!cmd) return;
        closeModals();
        await cmd.run();
      }
    });
  }

  const nudge = (delta) => () => {
    try {
      nudgeCoordinates(delta);
    } catch (e) {
      console.error(e);
      alert(e.message || String(e));
    }
  };

  const nudgeNorthBtn = qs("nudgeNorthBtn");
  if (nudgeNorthBtn) nudgeNorthBtn.addEventListener("click", nudge({ dyMeters: 1 }));
  const nudgeSouthBtn = qs("nudgeSouthBtn");
  if (nudgeSouthBtn) nudgeSouthBtn.addEventListener("click", nudge({ dyMeters: -1 }));
  const nudgeWestBtn = qs("nudgeWestBtn");
  if (nudgeWestBtn) nudgeWestBtn.addEventListener("click", nudge({ dxMeters: -1 }));
  const nudgeEastBtn = qs("nudgeEastBtn");
  if (nudgeEastBtn) nudgeEastBtn.addEventListener("click", nudge({ dxMeters: 1 }));

  document.addEventListener("keydown", async (ev) => {
    if (ev.key === "Escape" && isModalOpen()) {
      ev.preventDefault();
      closeModals();
      return;
    }

    if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === "k") {
      ev.preventDefault();
      openPalette();
      return;
    }

    if (ev.key === "?" && !ev.ctrlKey && !ev.metaKey && !isEditingText()) {
      ev.preventDefault();
      openHotkeys();
      return;
    }

    if (isModalOpen() || isEditingText()) return;

    const safe = async (fn) => {
      try {
        await fn();
      } catch (e) {
        console.error(e);
        alert(e.message || String(e));
      }
    };

    const key = ev.key.toLowerCase();
    const speed = ev.shiftKey ? 5 : 1;

    if (key === "w") {
      ev.preventDefault();
      await safe(async () => nudgeCoordinates({ dyMeters: 1 * speed }));
      return;
    }
    if (key === "s") {
      ev.preventDefault();
      await safe(async () => nudgeCoordinates({ dyMeters: -1 * speed }));
      return;
    }
    if (key === "a") {
      ev.preventDefault();
      await safe(async () => nudgeCoordinates({ dxMeters: -1 * speed }));
      return;
    }
    if (key === "d") {
      ev.preventDefault();
      await safe(async () => nudgeCoordinates({ dxMeters: 1 * speed }));
      return;
    }
    if (key === "q") {
      ev.preventDefault();
      _setNudgeTarget("origin");
      return;
    }
    if (key === "e") {
      ev.preventDefault();
      _setNudgeTarget("dest");
      return;
    }
    if (ev.key === "[") {
      ev.preventDefault();
      adjustNudgeStep(0.5);
      return;
    }
    if (ev.key === "]") {
      ev.preventDefault();
      adjustNudgeStep(2.0);
      return;
    }

    if (key === "g") {
      ev.preventDefault();
      if (ev.shiftKey) await safe(scoreCandidates);
      else await safe(loadCandidates);
      return;
    }

    if (key === "r" && ev.shiftKey) {
      ev.preventDefault();
      await safe(refreshControlCenter);
    }
  });

  const refreshStatusBtn = qs("refreshStatusBtn");
  if (refreshStatusBtn) {
    refreshStatusBtn.addEventListener("click", async () => {
      try {
        await refreshControlCenter();
      } catch (e) {
        console.error(e);
        alert(e.message || String(e));
      }
    });
  }

  const cfgLoadBtn = qs("cfgLoadBtn");
  if (cfgLoadBtn) {
    cfgLoadBtn.addEventListener("click", async () => {
      try {
        await loadCurrentSettings();
      } catch (e) {
        console.error(e);
        alert(e.message || String(e));
      }
    });
  }

  const cfgApplyBtn = qs("cfgApplyBtn");
  if (cfgApplyBtn) {
    cfgApplyBtn.addEventListener("click", async () => {
      try {
        await applyRuntimeSettings({ persist: false });
      } catch (e) {
        console.error(e);
        alert(e.message || String(e));
      }
    });
  }

  const cfgSaveBtn = qs("cfgSaveBtn");
  if (cfgSaveBtn) {
    cfgSaveBtn.addEventListener("click", async () => {
      try {
        await applyRuntimeSettings({ persist: true });
      } catch (e) {
        console.error(e);
        alert(e.message || String(e));
      }
    });
  }

  const opsCacheBusBtn = qs("opsCacheBusBtn");
  if (opsCacheBusBtn) {
    opsCacheBusBtn.addEventListener("click", async () => {
      try {
        await opsCacheBusCityStart();
        await refreshControlCenter();
      } catch (e) {
        console.error(e);
        alert(e.message || String(e));
      }
    });
  }

  const opsStopCacheBusBtn = qs("opsStopCacheBusBtn");
  if (opsStopCacheBusBtn) {
    opsStopCacheBusBtn.addEventListener("click", async () => {
      try {
        await opsCacheBusCityStop();
        await refreshControlCenter();
      } catch (e) {
        console.error(e);
        alert(e.message || String(e));
      }
    });
  }

  const opsCacheMetroBtn = qs("opsCacheMetroBtn");
  if (opsCacheMetroBtn) {
    opsCacheMetroBtn.addEventListener("click", async () => {
      try {
        await opsCacheMetroStart();
        await refreshControlCenter();
      } catch (e) {
        console.error(e);
        alert(e.message || String(e));
      }
    });
  }

  const opsStartPollBtn = qs("opsStartPollBtn");
  if (opsStartPollBtn) {
    opsStartPollBtn.addEventListener("click", async () => {
      try {
        await opsPollEtaStart();
        await refreshControlCenter();
      } catch (e) {
        console.error(e);
        alert(e.message || String(e));
      }
    });
  }

  const opsStopPollBtn = qs("opsStopPollBtn");
  if (opsStopPollBtn) {
    opsStopPollBtn.addEventListener("click", async () => {
      try {
        await opsPollEtaStop();
        await refreshControlCenter();
      } catch (e) {
        console.error(e);
        alert(e.message || String(e));
      }
    });
  }

  qs("routeSelect").addEventListener("change", async () => {
    try {
      await loadStops({ refresh: false });
    } catch (e) {
      console.error(e);
      alert(e.message || String(e));
    }
  });

  qs("refreshRoutesBtn").addEventListener("click", async () => {
    try {
      await loadRoutes({ refresh: true });
      await loadStops({ refresh: false });
    } catch (e) {
      console.error(e);
      alert(e.message || String(e));
    }
  });

  qs("loadBtn").addEventListener("click", async () => {
    try {
      await loadMetrics();
    } catch (e) {
      console.error(e);
      alert(e.message || String(e));
    }
  });

  qs("candidatesBtn").addEventListener("click", async () => {
    try {
      await loadCandidates();
    } catch (e) {
      console.error(e);
      alert(e.message || String(e));
    }
  });

  qs("scoreCandidatesBtn").addEventListener("click", async () => {
    try {
      await scoreCandidates();
    } catch (e) {
      console.error(e);
      alert(e.message || String(e));
    }
  });

  qs("saveTopCandidatesBtn").addEventListener("click", async () => {
    try {
      await saveTopCandidatesAsPlans();
    } catch (e) {
      console.error(e);
      alert(e.message || String(e));
    }
  });

  qs("saveCandidatesBtn").addEventListener("click", async () => {
    try {
      await saveCandidatesAsPlans();
    } catch (e) {
      console.error(e);
      alert(e.message || String(e));
    }
  });

  qs("commuteBtn").addEventListener("click", async () => {
    try {
      await loadCommuteRecommendations();
    } catch (e) {
      console.error(e);
      alert(e.message || String(e));
    }
  });

  qs("rankBtn").addEventListener("click", async () => {
    try {
      await loadBusRanking();
    } catch (e) {
      console.error(e);
      alert(e.message || String(e));
    }
  });

  qs("transferBtn").addEventListener("click", async () => {
    try {
      await loadTransferRisk();
    } catch (e) {
      console.error(e);
      alert(e.message || String(e));
    }
  });
}

main().catch((e) => {
  console.error(e);
  alert(e.message || String(e));
});
