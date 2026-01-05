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

async function postJson(url, body) {
  const res = await fetch(url, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const msg = await res.text();
    throw new Error(`${res.status} ${res.statusText}: ${msg}`);
  }
  return res.json();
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
  await loadRoutes({ refresh: false });
  await loadStops({ refresh: false });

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
