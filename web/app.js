import { createClient } from "https://esm.sh/@supabase/supabase-js@2";
import { SUPABASE_URL, SUPABASE_ANON_KEY } from "./config.js";
import { initRoutes } from "./routes.js";

const sb = createClient(SUPABASE_URL, SUPABASE_ANON_KEY);
const $ = (s) => document.querySelector(s);
const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();

const TYPE_LABELS = { recovery: "Recupero", easy: "Facile", long: "Lungo", tempo: "Medio/soglia", intervals: "Ripetute", race: "Gara", rest: "Riposo" };
const ZONES = ["Z1 recupero", "Z2 aerobico", "Z3 medio", "Z4 soglia", "Z5 VO2max"];
const zoneColor = (i) => css(`--seq-${i + 1}`);

// Sport: raggruppa i tipi di attività Garmin
const SPORT_GROUPS = [["road", "Corsa su strada", 1], ["trail", "Trail", 3], ["crossfit", "CrossFit / forza", 2], ["swim", "Nuoto", 4], ["bike", "Bici", 5], ["other", "Altro", 6]];
const sportGroup = (a) => {
  const s = (a.sport || "running").toLowerCase();
  if (s.includes("trail")) return "trail";
  if (s.includes("run")) return "road";
  if (s.includes("swim")) return "swim";
  if (/strength|hiit|crossfit|cardio|fitness|boxing|training/.test(s)) return "crossfit";
  if (/cycl|bik|ride|spin/.test(s)) return "bike";
  return "other";
};
const sportLabel = (a) => SPORT_GROUPS.find(([g]) => g === sportGroup(a))[1];
const isRun = (a) => ["road", "trail"].includes(sportGroup(a));

const state = { activities: [], races: [], plans: [], planned: [], settings: null, charts: {} };

// ---------- utilità ----------
const fmtPace = (s) => { if (!s) return "–"; const m = Math.floor(s / 60), r = Math.round(s % 60); return `${m}:${String(r).padStart(2, "0")}/km`; };
const fmtDur = (s) => { if (!s) return "–"; const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), r = Math.round(s % 60); return h ? `${h}:${String(m).padStart(2, "0")}:${String(r).padStart(2, "0")}` : `${m}:${String(r).padStart(2, "0")}`; };
const parseDur = (t) => { if (!t) return null; const p = t.split(":").map(Number); if (p.some(isNaN)) return null; return p.reduce((a, v) => a * 60 + v, 0); };
const fmtDate = (d, opts = { day: "numeric", month: "short", year: "numeric" }) => new Date(d).toLocaleDateString("it-IT", opts);
const fmtHours = (sec) => { const h = Math.floor(sec / 3600), m = Math.round((sec % 3600) / 60); return h ? `${h}h${String(m).padStart(2, "0")}` : `${m} min`; };
const isoWeek = (d) => { const x = new Date(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate())); const day = x.getUTCDay() || 7; x.setUTCDate(x.getUTCDate() + 4 - day); const y0 = new Date(Date.UTC(x.getUTCFullYear(), 0, 1)); return Math.ceil(((x - y0) / 864e5 + 1) / 7); };
const isoDay = (d) => new Date(d).toISOString().slice(0, 10);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const weekStart = (d) => { const x = new Date(d); const wd = (x.getDay() + 6) % 7; x.setHours(0, 0, 0, 0); x.setDate(x.getDate() - wd); return x; };

// ---------- auth ----------
async function init() {
  const { data: { session } } = await sb.auth.getSession();
  sb.auth.onAuthStateChange((_e, s) => { if (s) showApp(); });
  if (session) showApp(); else $("#login").classList.remove("hidden");
}

$("#login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const email = $("#login-email").value.trim();
  const { error } = await sb.auth.signInWithOtp({ email, options: { emailRedirectTo: location.href.split("#")[0], shouldCreateUser: false } });
  $("#login-msg").textContent = error ? `Errore: ${error.message}` : "Controlla la posta e apri il link.";
});
$("#logout").addEventListener("click", async () => { await sb.auth.signOut(); location.reload(); });

let shown = false;
async function showApp() {
  if (shown) return; shown = true;
  $("#login").classList.add("hidden");
  $("#app").classList.remove("hidden");
  await loadAll();
  renderAll();
  initRoutes(sb, state);
}

async function loadAll() {
  const since = new Date(); since.setFullYear(since.getFullYear() - 2);
  const [a, r, p, w, s] = await Promise.all([
    sb.from("activities").select("id,start_time,name,sport,distance_m,duration_s,elevation_gain_m,avg_hr,max_hr,avg_cadence,avg_pace_s_per_km,vo2max,workout_type,trimp,hr_zone_s,decoupling_pct,effectiveness_score,effectiveness_text,goal_score,goal_breakdown,planned_workout_id").gte("start_time", since.toISOString()).order("start_time", { ascending: false }),
    sb.from("races").select("*").order("race_date"),
    sb.from("training_plans").select("*").order("month", { ascending: false }),
    sb.from("planned_workouts").select("*").order("day"),
    sb.from("athlete_settings").select("*").eq("id", 1).maybeSingle(),
  ]);
  for (const res of [a, r, p, w]) if (res.error) console.error(res.error);
  state.activities = a.data || [];
  state.races = r.data || [];
  state.plans = p.data || [];
  state.planned = w.data || [];
  state.settings = s.data;
}

function renderAll() { renderOverview(); renderGoals(); renderWorkouts(); renderRaces(); renderPlan(); renderPlanVsDone(); renderSettings(); renderWeek(); }

// ---------- tabs ----------
document.querySelectorAll("nav button").forEach((b) => b.addEventListener("click", () => {
  document.querySelectorAll("nav button").forEach((x) => x.classList.toggle("active", x === b));
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("hidden", t.id !== `tab-${b.dataset.tab}`));
  window.scrollTo(0, 0);
}));

// ---------- panoramica ----------
function loadSeries() {
  const daily = new Map();
  for (const a of state.activities) if (a.trimp) { const d = isoDay(a.start_time); daily.set(d, (daily.get(d) || 0) + a.trimp); }
  if (!daily.size) return [];
  const start = new Date([...daily.keys()].sort()[0]); const end = new Date();
  let ctl = 0, atl = 0; const out = [];
  for (let d = new Date(start); d <= end; d.setDate(d.getDate() + 1)) {
    const t = daily.get(isoDay(d)) || 0; ctl += (t - ctl) / 42; atl += (t - atl) / 7;
    out.push({ day: isoDay(d), ctl, atl, tsb: ctl - atl });
  }
  return out;
}

function chartDefaults() {
  Chart.defaults.color = css("--text-secondary");
  Chart.defaults.borderColor = css("--grid");
  Chart.defaults.font.family = css("--body");
  Chart.defaults.plugins.tooltip.backgroundColor = css("--surface-1");
  Chart.defaults.plugins.tooltip.titleColor = css("--text-primary");
  Chart.defaults.plugins.tooltip.bodyColor = css("--text-primary");
  Chart.defaults.plugins.tooltip.borderColor = css("--border");
  Chart.defaults.plugins.tooltip.borderWidth = 1;
  Chart.defaults.interaction = { mode: "index", intersect: false };
  Chart.defaults.aspectRatio = matchMedia("(max-width: 700px)").matches ? 1.35 : 2;
}

function makeChart(id, cfg) { state.charts[id]?.destroy(); state.charts[id] = new Chart($(id), cfg); }

function renderOverview() {
  chartDefaults();
  const all = state.activities;
  const acts = all.filter(isRun);
  const now = new Date();
  const wk = weekStart(now);
  const monthStart = new Date(now.getFullYear(), now.getMonth(), 1);
  const sumKm = (from) => acts.filter((a) => new Date(a.start_time) >= from).reduce((s, a) => s + (a.distance_m || 0), 0) / 1000;
  const load = loadSeries(); const last = load.at(-1) || { ctl: 0, atl: 0, tsb: 0 };
  const nextRace = state.races.find((r) => (r.kind || "race") === "race" && r.race_date && new Date(r.race_date) >= new Date(isoDay(now)));
  const recent = all.filter((a) => valueOf(a) != null).slice(0, 10);
  const avgScore = recent.length ? Math.round(recent.reduce((s, a) => s + valueOf(a), 0) / recent.length) : null;
  const tsbLabel = last.tsb > 5 ? "fresco" : last.tsb < -20 ? "affaticato" : "in equilibrio";

  const hours = (list, from) => list.filter((a) => new Date(a.start_time) >= from).reduce((s, a) => s + (a.duration_s || 0), 0);
  const others = all.filter((a) => !isRun(a));
  renderAgenda();
  const wkEnd = new Date(wk); wkEnd.setDate(wkEnd.getDate() + 7);
  const kmWeek = sumKm(wk);
  const kmPlanWeek = state.planned.filter((w) => { const d = new Date(`${w.day}T12:00:00`); return d >= wk && d < wkEnd; }).reduce((s, w) => s + (w.target_distance_km || 0), 0);
  const runsWeek = acts.filter((a) => new Date(a.start_time) >= wk).length;
  $("#hero").innerHTML = `<div class="kicker">Questa settimana · settimana ${isoWeek(now)}</div>
    <div class="big">${kmWeek.toFixed(1).replace(".", ",")}<small>KM</small></div>
    <div class="sub">${runsWeek} ${runsWeek === 1 ? "corsa" : "corse"}${kmPlanWeek ? ` · <strong>${kmPlanWeek.toFixed(0)} km</strong> in piano` : ""}</div>
    ${kmPlanWeek ? `<div class="progress" role="img" aria-label="${Math.round((kmWeek / kmPlanWeek) * 100)}% del piano"><span style="width:${Math.min(100, (kmWeek / kmPlanWeek) * 100)}%"></span></div>` : ""}`;
  $("#tiles").innerHTML = [
    [`Km a ${now.toLocaleDateString("it-IT", { month: "long" })}`, sumKm(monthStart).toFixed(0), `${fmtHours(hours(acts, monthStart))} di corsa`],
    ["Altri sport", fmtHours(hours(others, monthStart)), "questo mese"],
    ["Fitness", last.ctl.toFixed(0), "carico medio 42 giorni"],
    ["Forma", `${last.tsb >= 0 ? "+" : ""}${last.tsb.toFixed(0)}`, tsbLabel],
    [hasGoalScore() ? "Valore" : "Efficacia", avgScore != null ? `${avgScore}` : "–", "media ultimi 10"],
    ["Prossima gara", nextRace ? `${Math.ceil((new Date(nextRace.race_date) - now) / 864e5)} gg` : "–", nextRace ? esc(nextRace.name) : "aggiungine una", "accent"],
  ].map(([l, v, s, c]) => `<div class="tile ${c || ""}"><div class="label">${l}</div><div class="value">${v}</div><div class="sub">${s}</div></div>`).join("");

  // Km a settimana (16 settimane)
  const weeks = [];
  for (let i = 15; i >= 0; i--) { const d = new Date(wk); d.setDate(d.getDate() - 7 * i); weeks.push(d); }
  const weekly = weeks.map((w) => { const e = new Date(w); e.setDate(e.getDate() + 7); return acts.filter((a) => { const t = new Date(a.start_time); return t >= w && t < e; }); });
  const wLabels = weeks.map((w) => fmtDate(w, { day: "numeric", month: "short" }));
  makeChart("#ch-weekly", {
    type: "bar",
    data: { labels: wLabels, datasets: [{ label: "Km", data: weekly.map((l) => +(l.reduce((s, a) => s + (a.distance_m || 0), 0) / 1000).toFixed(1)), backgroundColor: css("--series-1"), borderRadius: { topLeft: 4, topRight: 4 }, borderSkipped: "bottom", maxBarThickness: 28 }] },
    options: { plugins: { legend: { display: false }, tooltip: { callbacks: { label: (c) => ` ${c.parsed.y} km` } } }, scales: { x: { grid: { display: false } }, y: { beginAtZero: true, title: { display: true, text: "km" } } } },
  });

  // Tutti gli allenamenti: ore a settimana per sport
  const weeklyAll = weeks.map((w) => { const e = new Date(w); e.setDate(e.getDate() + 7); return all.filter((a) => { const t = new Date(a.start_time); return t >= w && t < e; }); });
  const usedGroups = SPORT_GROUPS.filter(([g]) => all.some((a) => sportGroup(a) === g));
  makeChart("#ch-sports", {
    type: "bar",
    data: { labels: wLabels, datasets: usedGroups.map(([g, label, c]) => ({ label, data: weeklyAll.map((l) => +(l.filter((a) => sportGroup(a) === g).reduce((s, a) => s + (a.duration_s || 0), 0) / 3600).toFixed(2)), backgroundColor: css(`--series-${c}`), borderColor: css("--surface-1"), borderWidth: { top: 2 }, maxBarThickness: 28 })) },
    options: { plugins: { legend: { position: "top", align: "start", labels: { boxWidth: 10, boxHeight: 10 } }, tooltip: { callbacks: { label: (c) => c.parsed.y ? ` ${c.dataset.label}: ${fmtHours(c.parsed.y * 3600)}` : null } } }, scales: { x: { stacked: true, grid: { display: false } }, y: { stacked: true, beginAtZero: true, title: { display: true, text: "ore" } } } },
  });

  // Corsa al mese: km e ore (12 mesi)
  const months = []; for (let i = 11; i >= 0; i--) months.push(new Date(now.getFullYear(), now.getMonth() - i, 1));
  const monthly = months.map((m) => { const e = new Date(m.getFullYear(), m.getMonth() + 1, 1); return acts.filter((a) => { const t = new Date(a.start_time); return t >= m && t < e; }); });
  makeChart("#ch-monthly", {
    type: "bar",
    data: { labels: months.map((m) => m.toLocaleDateString("it-IT", { month: "short", year: "2-digit" })), datasets: [
      { type: "bar", label: "Km", data: monthly.map((l) => +(l.reduce((s, a) => s + (a.distance_m || 0), 0) / 1000).toFixed(1)), backgroundColor: css("--series-1"), borderRadius: { topLeft: 4, topRight: 4 }, borderSkipped: "bottom", maxBarThickness: 28, yAxisID: "y", order: 2 },
      { type: "line", label: "Ore", data: monthly.map((l) => +(l.reduce((s, a) => s + (a.duration_s || 0), 0) / 3600).toFixed(1)), borderColor: css("--series-2"), backgroundColor: css("--series-2"), borderWidth: 2, pointRadius: 3, tension: 0.3, yAxisID: "y1", order: 1 },
    ] },
    options: { plugins: { legend: { position: "top", align: "start", labels: { boxWidth: 10, boxHeight: 10 } }, tooltip: { callbacks: { label: (c) => c.dataset.label === "Ore" ? ` Ore: ${fmtHours(c.parsed.y * 3600)}` : ` Km: ${c.parsed.y}` } } }, scales: { x: { grid: { display: false } }, y: { beginAtZero: true, title: { display: true, text: "km" } }, y1: { beginAtZero: true, position: "right", grid: { display: false }, title: { display: true, text: "ore" } } } },
  });

  // Fitness / fatica (ultimi 120 giorni)
  const l120 = load.slice(-120);
  makeChart("#ch-load", {
    type: "line",
    data: { labels: l120.map((d) => fmtDate(d.day, { day: "numeric", month: "short" })), datasets: [
      { label: "Fitness (CTL)", data: l120.map((d) => +d.ctl.toFixed(1)), borderColor: css("--series-1"), backgroundColor: css("--series-1"), borderWidth: 2, pointRadius: 0, pointHoverRadius: 4, tension: 0.3 },
      { label: "Fatica (ATL)", data: l120.map((d) => +d.atl.toFixed(1)), borderColor: css("--series-2"), backgroundColor: css("--series-2"), borderWidth: 2, pointRadius: 0, pointHoverRadius: 4, tension: 0.3 },
    ] },
    options: { plugins: { legend: { position: "top", align: "start", labels: { boxWidth: 10, boxHeight: 10 } } }, scales: { x: { grid: { display: false }, ticks: { maxTicksLimit: 8 } }, y: { beginAtZero: true, title: { display: true, text: "TRIMP/giorno" } } } },
  });

  // Passo corse facili per settimana
  const easyPace = weekly.map((l) => { const e = l.filter((a) => ["easy", "long", "recovery"].includes(a.workout_type) && a.distance_m && a.duration_s); const d = e.reduce((s, a) => s + a.distance_m, 0); return d ? Math.round(e.reduce((s, a) => s + a.duration_s, 0) / (d / 1000)) : null; });
  makeChart("#ch-pace", {
    type: "line",
    data: { labels: wLabels, datasets: [{ label: "Passo medio", data: easyPace, borderColor: css("--series-3"), backgroundColor: css("--series-3"), borderWidth: 2, pointRadius: 4, pointBorderColor: css("--surface-1"), pointBorderWidth: 2, spanGaps: true, tension: 0.3 }] },
    options: { plugins: { legend: { display: false }, tooltip: { callbacks: { label: (c) => ` ${fmtPace(c.parsed.y)}` } } }, scales: { x: { grid: { display: false } }, y: { reverse: true, ticks: { callback: (v) => fmtPace(v).replace("/km", "") }, title: { display: true, text: "min/km" } } } },
  });

  // Zone ultime 4 settimane
  const z4 = new Date(); z4.setDate(z4.getDate() - 28);
  const zt = [0, 0, 0, 0, 0];
  for (const a of acts) if (new Date(a.start_time) >= z4 && a.hr_zone_s) a.hr_zone_s.forEach((s, i) => (zt[i] += s || 0));
  const ztot = zt.reduce((a, b) => a + b, 0) || 1;
  makeChart("#ch-zones", {
    type: "bar",
    data: { labels: ZONES, datasets: [{ label: "Tempo", data: zt.map((s) => +(s / 3600).toFixed(2)), backgroundColor: ZONES.map((_, i) => zoneColor(i)), borderRadius: { topRight: 4, bottomRight: 4 }, borderSkipped: "left", maxBarThickness: 22 }] },
    options: { indexAxis: "y", interaction: { mode: "nearest", intersect: false, axis: "y" }, plugins: { legend: { display: false }, tooltip: { callbacks: { label: (c) => ` ${fmtDur(zt[c.dataIndex])} (${Math.round((zt[c.dataIndex] / ztot) * 100)}%)` } } }, scales: { x: { beginAtZero: true, title: { display: true, text: "ore" } }, y: { grid: { display: false } } } },
  });

  // Record
  const runs = acts.filter((a) => a.distance_m && a.duration_s);
  const best = (min) => runs.filter((a) => a.distance_m >= min).sort((a, b) => a.avg_pace_s_per_km - b.avg_pace_s_per_km)[0];
  const longest = [...runs].sort((a, b) => b.distance_m - a.distance_m)[0];
  const rows = [
    ["Corsa più lunga", longest && `${(longest.distance_m / 1000).toFixed(1)} km`, longest],
    ["Passo migliore su 5 km o più", best(5000) && fmtPace(best(5000).avg_pace_s_per_km), best(5000)],
    ["Passo migliore su 10 km o più", best(10000) && fmtPace(best(10000).avg_pace_s_per_km), best(10000)],
    ["Passo migliore su 21 km o più", best(21000) && fmtPace(best(21000).avg_pace_s_per_km), best(21000)],
  ];
  $("#records").innerHTML = "<tr><th>Record</th><th>Valore</th><th>Data</th></tr>" + rows.map(([l, v, a]) => `<tr><td>${l}</td><td>${v || "–"}</td><td>${a ? fmtDate(a.start_time) : "–"}</td></tr>`).join("");
}

// ---------- obiettivi: capacità, gap e seduta con più valore ----------
function renderGoals() {
  const c = state.settings?.capacities;
  const el = $("#goals-panel");
  if (!c?.goals?.length) {
    el.innerHTML = state.races.some((r) => !r.result_time_s) ? "" : `<div class="card"><h2>Imposta un obiettivo</h2><p class="muted">Lo score di ogni allenamento misura quanto ti avvicina ai tuoi obiettivi. Aggiungi una gara o un obiettivo personale (es. 5 km in 20') nella sezione Obiettivi.</p></div>`;
    return;
  }
  const g = c.goals.find((x) => x.tier === "A") || c.goals[0];
  const others = c.goals.filter((x) => x !== g);
  const race = state.races.find((r) => r.id === g.id);
  const days = race?.race_date ? Math.ceil((new Date(race.race_date) - new Date(isoDay(new Date()))) / 864e5) : null;
  const caps = Object.keys(g.weights).filter((k) => g.weights[k] >= 0.03).sort((a, b) => g.weights[b] - g.weights[a]);
  const rows = caps.map((k) => {
    const cur = c.values?.[k], req = g.required?.[k], gap = g.gaps?.[k] ?? 0;
    const pct = Math.round((1 - gap) * 100);
    const focus = g.focus?.includes(k);
    return `<div class="cap-row${focus ? " focus" : ""}">
      <div class="cap-name">${CAP[k]?.[0] || k}${focus ? ' <span class="tag accent-tag">Priorità</span>' : ""}</div>
      <div class="cap-val">${cur != null ? CAP[k][1](cur) : "n.d."}${req ? `<span class="muted"> / ${CAP[k][1](req)}</span>` : ""}</div>
      <div class="cap-bar" role="img" aria-label="${CAP[k]?.[0] || k}: ${pct}% del livello richiesto"><span style="width:${pct}%"></span></div>
    </div>`;
  }).join("");
  const opts = c.tomorrow?.options || [];
  const when = c.tomorrow?.day ? fmtDate(`${c.tomorrow.day}T12:00:00`, { weekday: "long", day: "numeric", month: "short" }) : "";
  const best = opts.filter((o) => o.score != null).slice(0, 4);
  const rest = opts.find((o) => o.key === "rest");
  el.innerHTML = `<div class="card goal-card">
      <div class="row"><div><div class="kicker-s">${TIER[g.tier]} · le tue capacità</div><h2>${esc(g.name)}</h2></div>${days != null ? `<div class="countdown small">${days} gg</div>` : ""}</div>
      <p class="muted">Barra piena = livello richiesto dall'obiettivo raggiunto. In evidenza le capacità su cui il tuo allenamento rende di più adesso.</p>
      ${rows}
      ${others.length ? `<div class="other-goals">${others.map((o) => `<span class="gchip tier-${o.tier}"><b>${esc(o.name)}</b>${(o.focus || []).map(capName).join(" e ")}</span>`).join("")}</div>` : ""}
    </div>
    <div class="card next-card">
      <div class="kicker-s">Domani · ${when}</div><h2>La seduta con più valore</h2>
      ${rest ? `<div class="next-rest">${esc(rest.title)}: ${esc(rest.timing[0])}.</div>` : ""}
      ${best.map((o, i) => `<div class="next-opt${i === 0 && !rest ? " best" : ""}">${scoreRing(o.score, "Valore atteso", true)}<div><strong>${esc(o.title)}</strong><div class="muted">${o.trains.length ? `Allena ${o.trains.map(capName).join(" e ")}` : "Stimolo poco utile ora"}${o.timing.length ? ` · ${esc(o.timing.join(", "))}` : ""}</div></div></div>`).join("")}
      <p class="muted small-note">Valore atteso con una buona esecuzione, calcolato stanotte.</p>
    </div>`;
}

// ---------- oggi / domani ----------
function renderAgenda() {
  const today = new Date(); today.setHours(0, 0, 0, 0);
  const days = [0, 1].map((i) => { const d = new Date(today); d.setDate(d.getDate() + i); return d; });
  const sched = state.settings?.weekly_schedule || {};
  const dayKey = (d) => WEEK_DAYS[(d.getDay() + 6) % 7][0];
  const sportName = (v) => (SPORTS.find(([k]) => k === v) || [v, v])[1];
  $("#agenda").innerHTML = days.map((d, i) => {
    const iso = isoDay(new Date(d.getTime() - d.getTimezoneOffset() * 6e4));
    const plan = state.planned.filter((w) => w.day === iso);
    const done = state.activities.filter((a) => { const t = new Date(a.start_time); t.setHours(0, 0, 0, 0); return t.getTime() === d.getTime(); });
    const acts = (sched[dayKey(d)]?.acts || []);
    const extra = acts.filter((a) => !["road", "trail", "long", "run", "club"].includes(a)).map(sportName);
    const runPlan = plan.filter((w) => w.workout_type !== "rest");
    const lines = [];
    for (const w of runPlan) {
      const target = [w.target_distance_km && `${w.target_distance_km} km`, w.target_duration_min && `${w.target_duration_min} min`, w.target_pace, w.target_hr_zone].filter(Boolean).join(" · ");
      lines.push(`<div class="agenda-item"><span class="tag">Corsa · ${TYPE_LABELS[w.workout_type] || w.workout_type}</span> <strong>${esc(w.title)}</strong>${movedNote(w)}${target ? `<div class="muted">${esc(target)}</div>` : ""}${done.some(isRun) ? "" : moveControls(w)}</div>`);
    }
    const away = state.planned.filter((w) => w.original_day === iso && w.day !== iso);
    for (const w of away) lines.push(`<div class="agenda-item muted"><s>${esc(w.title)}</s> <span class="moved">→ spostata a ${shortDay(w.day)}</span></div>`);
    for (const x of extra) lines.push(`<div class="agenda-item"><span class="tag">${esc(x)}</span> <span class="muted">dalla settimana tipo</span></div>`);
    if (!runPlan.length && !extra.length && !away.length) {
      const rest = plan.find((w) => w.workout_type === "rest");
      lines.push(`<div class="agenda-item muted">${rest ? esc(rest.title) : acts.length ? acts.map(sportName).join(" + ") : "Riposo"}</div>`);
    }
    const doneLine = done.length ? `<div class="agenda-done">✓ Fatto: ${done.map((a) => `${sportLabel(a)} ${isRun(a) ? `${((a.distance_m || 0) / 1000).toFixed(1)} km` : fmtHours(a.duration_s || 0)}`).join(", ")}</div>` : "";
    return `<div class="card agenda-day"><div class="label"><b>${i ? "Domani" : "Oggi"}</b> · ${d.toLocaleDateString("it-IT", { weekday: "long", day: "numeric", month: "short" })}</div>${lines.join("")}${doneLine}</div>`;
  }).join("");
}

// ---------- allenamenti ----------
function zoneBar(z) {
  if (!z) return "";
  const t = z.reduce((a, b) => a + (b || 0), 0) || 1;
  return `<div class="zonebar" role="img" aria-label="${ZONES.map((n, i) => `${n} ${Math.round((z[i] / t) * 100)}%`).join(", ")}">${z.map((s, i) => s ? `<span style="flex:${s};background:${zoneColor(i)}" title="${ZONES[i]}: ${fmtDur(s)} (${Math.round((s / t) * 100)}%)"></span>` : "").join("")}</div>`;
}
function scoreRing(s, what = "Valore per i tuoi obiettivi", small = false) {
  if (s == null) return "";
  const cls = s >= 70 ? "good" : s >= 50 ? "ok" : "bad";
  return `<div class="score ${cls}${small ? " small" : ""}" style="--p:${s}" title="${what} ${s}/100" aria-label="${what} ${s} su 100"><b>${s}</b></div>`;
}
// Score unico: valore per gli obiettivi (sync/goals.py); senza obiettivi resta l'efficacia di esecuzione.
const valueOf = (a) => a.goal_score ?? a.effectiveness_score;
const hasGoalScore = () => state.activities.some((a) => a.goal_score != null);
const TIER = { A: "Stagionale", B: "Importante", C: "Generico" };
const CAP = {
  base: ["Base aerobica", (v) => fmtPace(60000 / v)],
  threshold: ["Soglia", (v) => fmtPace(60000 / v)],
  vo2: ["VO2max", (v) => Math.round(v)],
  durability: ["Resistenza", (v) => `${Math.round(v)} km-sforzo`],
  climb: ["Salita", (v) => `${Math.round(v)} m D+/sett.`],
  descent: ["Discesa", (v) => `${Math.round(v)} m/sett.`],
};
const capName = (c) => c === "vo2" ? "VO2max" : (CAP[c] || [c])[0].toLowerCase();
function goalChips(a) {
  const g = a.goal_breakdown?.goals?.filter((x) => x.tier !== "C") || [];
  if (!g.length) return "";
  return `<div class="goal-chips">${g.map((x) => `<span class="gchip tier-${x.tier}"><b>${esc(x.name)}</b>${x.score}</span>`).join("")}${a.effectiveness_score != null ? `<span class="gchip exec">Esecuzione<b>${a.effectiveness_score}</b></span>` : ""}</div>`;
}
const zoneLegend = () => `<div class="zonelegend">${ZONES.map((n, i) => `<span><i style="background:${zoneColor(i)}"></i>${n}</span>`).join("")}</div>`;
// Fasce dello score di efficacia: le stesse di sync/analysis.py (verdetto nel testo dell'analisi)
const SCORE_BANDS = [["good", "85–100", "Molto utile", "ti ha avvicinato all'obiettivo dove serve di più, ed eseguita bene"], ["good", "70–84", "Utile", "stimolo giusto, con qualcosa da migliorare nell'esecuzione o nel momento"], ["ok", "50–69", "Utilità parziale", "stimolo utile solo in parte per i tuoi obiettivi, o eseguito fuori bersaglio"], ["bad", "0–49", "Poco utile", "non allena ciò che ti serve ora, oppure troppo forte o nel momento sbagliato"]];
const scoreLegend = () => `<div class="score-legend"><div class="score-legend-title">Score: valore per i tuoi obiettivi</div><p class="muted">Quanto ogni allenamento ti ha avvicinato ai tuoi obiettivi: <strong>utilità</strong> dello stimolo per le capacità che ti mancano × <strong>esecuzione</strong> (zone, tenuta cardiaca, piano) × <strong>tempismo</strong> (fatica, vicinanza alla gara). Pesa per il 60% l'obiettivo stagionale e per il 40% gli importanti. Senza obiettivi mostra solo l'esecuzione.</p>
  <div class="score-bands">${SCORE_BANDS.map(([c, r, n, d]) => `<div class="score-band ${c}"><span class="range">${r}</span><span><strong>${n}</strong><span class="d">${d}</span></span></div>`).join("")}</div></div>`;

function renderWorkouts() {
  if (!state.activities.length) { $("#workout-list").innerHTML = `<div class="card"><p class="muted">Nessun allenamento ancora. Arriveranno con la prima sincronizzazione da Garmin.</p></div>`; return; }
  const filter = $("#workout-filter").value;
  const list = state.activities.filter((a) => filter === "all" || (filter === "run") === isRun(a)).slice(0, 150);
  const when = (a) => fmtDate(a.start_time, { weekday: "long", day: "numeric", month: "long" });
  const kpi = (v, l, hero) => `<div class="kpi"><div class="v ${hero ? "hero-v" : ""}">${v}</div><div class="l">${l}</div></div>`;
  const head = (a, title, tags) => `<div class="head"><div><div class="when">${when(a)}</div><h2>${esc(title)}</h2><div style="margin-top:6px">${tags}</div></div>${scoreRing(valueOf(a), a.goal_score != null ? "Valore per i tuoi obiettivi" : "Efficacia")}</div>`;
  $("#workout-list").innerHTML = `<div class="card legend-card">${filter !== "other" ? `<div class="score-legend-title">Zone di frequenza cardiaca</div>${zoneLegend()}` : ""}${scoreLegend()}</div>` + list.map((a) => isRun(a) ? `
    <div class="card workout">
      ${head(a, a.name || "Corsa", `<span class="tag">${sportLabel(a)}</span> <span class="tag">${TYPE_LABELS[a.workout_type] || "–"}</span>`)}
      <div class="kpis">
        ${kpi(((a.distance_m || 0) / 1000).toFixed(2).replace(".", ","), "Km", true)}
        ${kpi(fmtPace(a.avg_pace_s_per_km).replace("/km", ""), "Passo medio")}
        ${kpi(fmtDur(a.duration_s), "Tempo")}
        ${a.avg_hr ? kpi(Math.round(a.avg_hr), "FC media") : ""}
        ${a.elevation_gain_m ? kpi(Math.round(a.elevation_gain_m), "D+ m") : ""}
      </div>
      ${zoneBar(a.hr_zone_s)}
      ${goalChips(a)}
      ${a.goal_breakdown?.text ? `<p class="goal-text">${esc(a.goal_breakdown.text)}</p>` : ""}
      <p>${esc(a.effectiveness_text || "Analisi in arrivo alla prossima sincronizzazione.")}</p>
    </div>` : `
    <div class="card workout">
      ${head(a, a.name || sportLabel(a), `<span class="tag">${sportLabel(a)}</span>`)}
      <div class="kpis">
        ${kpi(fmtHours(a.duration_s || 0), "Durata", true)}
        ${a.distance_m ? kpi(a.distance_m >= 1000 ? (a.distance_m / 1000).toFixed(2).replace(".", ",") : Math.round(a.distance_m), a.distance_m >= 1000 ? "Km" : "Metri") : ""}
        ${a.avg_hr ? kpi(Math.round(a.avg_hr), "FC media") : ""}
        ${a.trimp ? kpi(Math.round(a.trimp), "Carico") : ""}
      </div>
      ${goalChips(a)}
      ${a.goal_breakdown?.text ? `<p class="goal-text">${esc(a.goal_breakdown.text)}</p>` : ""}
      ${a.effectiveness_text ? `<p>${esc(a.effectiveness_text)}</p>` : ""}
    </div>`).join("");
}
$("#workout-filter").addEventListener("change", renderWorkouts);

// ---------- previsioni gara ----------
// Riegel sui "km-sforzo" (km + D+/100): vale per strada e trail. Esponente più alto oltre i 42 km-sforzo
// perché in ultra il calo di velocità è maggiore. Usa le 3 corse migliori degli ultimi 120 giorni.
const effortKm = (km, dplus) => km + (dplus || 0) / 100;
function predictRace(r) {
  const since = Date.now() - 120 * 864e5;
  const target = effortKm(r.distance_km, r.elevation_gain_m);
  const k = target > 42 ? 1.15 : 1.06;
  const preds = state.activities.filter((a) => isRun(a) && a.distance_m >= 5000 && a.duration_s && new Date(a.start_time) >= since)
    .map((a) => a.duration_s * Math.pow(target / effortKm(a.distance_m / 1000, a.elevation_gain_m), k))
    .sort((a, b) => a - b).slice(0, 3);
  if (!preds.length) return null;
  return { time: preds.reduce((s, t) => s + t, 0) / preds.length, n: preds.length, target, maxRef: Math.max(...state.activities.filter((a) => isRun(a) && new Date(a.start_time) >= since).map((a) => effortKm((a.distance_m || 0) / 1000, a.elevation_gain_m))) };
}
function predictionHtml(r) {
  const p = predictRace(r);
  if (!p) return '<p class="muted">Stima tempo: servono corse di almeno 5 km negli ultimi 4 mesi.</p>';
  const pace = r.terrain === "trail" ? `${fmtPace(p.time / p.target).replace("/km", "")}/km-sforzo` : fmtPace(p.time / r.distance_km);
  const gap = r.goal_time_s ? p.time - r.goal_time_s : null;
  const gapTxt = gap == null ? "" : Math.abs(gap) < 120 ? " · in linea con l'obiettivo" : gap > 0 ? ` · ${fmtHours(gap)} sopra l'obiettivo` : ` · ${fmtHours(-gap)} sotto l'obiettivo`;
  const far = p.target > p.maxRef * 2 ? ` La gara vale ${p.target.toFixed(0)} km-sforzo, più del doppio della tua corsa più lunga recente (${p.maxRef.toFixed(0)}): stima molto incerta.` : "";
  return `<p class="prediction">Stima oggi: <strong>${fmtHours(p.time)}</strong> <span class="muted">(${pace}${gapTxt})</span><br><span class="muted">Dalle tue ${p.n} corse migliori degli ultimi 4 mesi, a parità di sforzo.${far}</span></p>`;
}

// ---------- gare ----------
const kindOf = (r) => r.kind || "race";
function goalLine(r) {
  if (kindOf(r) === "capacity") {
    const v = r.target_value; const k = r.capacity_key;
    const txt = ["base", "threshold"].includes(k) ? fmtPace(v) : k === "durability" ? `${v} km-sforzo` : k === "climb" ? `${v} m D+ a settimana` : v;
    return `${CAP[k]?.[0] || k}: ${txt}`;
  }
  const dist = r.distance_km ? `${r.distance_km} km${r.elevation_gain_m ? ` · ${r.elevation_gain_m} m D+` : ""}` : "";
  return `${kindOf(r) === "race" ? (r.terrain === "trail" ? "Trail" : "Strada") + " · " : ""}${dist}${r.location ? ` · ${esc(r.location)}` : ""}`;
}
function renderRaces() {
  const today = isoDay(new Date());
  const open = (r) => !r.result_time_s && (!r.race_date || r.race_date >= today);
  const order = (a, b) => (a.race_date || "9999").localeCompare(b.race_date || "9999");
  const up = state.races.filter(open).sort((a, b) => "ABC".indexOf(a.priority) - "ABC".indexOf(b.priority) || order(a, b));
  const past = state.races.filter((r) => !open(r)).sort(order).reverse();
  const card = (r, future) => `
    <div class="card${r.priority === "A" && future ? " goal-a" : ""}">
      <div class="row race-head">
        <div><h2>${esc(r.name)} <span class="tag tier-tag-${r.priority}">${TIER[r.priority] || r.priority}</span>${kindOf(r) !== "race" ? ' <span class="tag">Obiettivo personale</span>' : ""}</h2>
          <span class="muted">${r.race_date ? `${kindOf(r) === "race" ? "" : "Entro il "}${fmtDate(r.race_date, { weekday: kindOf(r) === "race" ? "long" : undefined, day: "numeric", month: "long", year: "numeric" })} · ` : ""}${goalLine(r)}</span></div>
        ${future && r.race_date ? `<div class="countdown">${Math.ceil((new Date(r.race_date) - new Date(today)) / 864e5)} gg</div>` : ""}
      </div>
      ${future && r.distance_km ? predictionHtml(r) : ""}
      <p>${r.goal_time_s ? `Obiettivo ${fmtDur(r.goal_time_s)}${r.terrain === "trail" || !r.distance_km ? "" : ` (${fmtPace(r.goal_time_s / r.distance_km)})`}` : ""}${r.result_time_s ? ` · Risultato ${fmtDur(r.result_time_s)}` : ""}</p>
      ${r.notes ? `<p class="muted">${esc(r.notes)}</p>` : ""}
      ${r.url && /^https?:\/\//.test(r.url) ? `<p><a href="${esc(r.url)}" target="_blank" rel="noopener">Sito della gara</a></p>` : ""}
      <div class="actions"><button class="btn small" data-edit="${r.id}">Modifica</button>
      <button class="btn small" data-del="${r.id}">Elimina</button></div>
    </div>`;
  $("#race-list").innerHTML = `<h2 class="section-title">Attivi</h2><p class="muted">A · stagionale: uno solo, pesa il 60% dello score. B · importanti: fino a 3, il 40%. C · generici: contano solo se non hai A o B.</p>${up.map((r) => card(r, true)).join("") || '<p class="muted">Nessun obiettivo attivo.</p>'}<h2 class="section-title">Passati</h2>${past.map((r) => card(r, false)).join("") || '<p class="muted">Nessuno.</p>'}`;
  document.querySelectorAll("[data-del]").forEach((b) => b.addEventListener("click", async () => {
    if (!window.confirm("Eliminare questo obiettivo?")) return;
    const { error } = await sb.from("races").delete().eq("id", b.dataset.del);
    if (error) return alert(error.message);
    state.races = state.races.filter((r) => r.id !== b.dataset.del); renderRaces(); renderOverview();
  }));
  document.querySelectorAll("[data-edit]").forEach((b) => b.addEventListener("click", () => {
    const r = state.races.find((x) => x.id === b.dataset.edit); const f = $("#race-form");
    if (!r) return;
    f.kind.value = kindOf(r); syncGoalForm();
    f.elements.namedItem("name").value = r.name; f.race_date.value = r.race_date || ""; f.terrain.value = r.terrain || "road";
    f.distance_km.value = r.distance_km ?? ""; f.elevation_gain_m.value = r.elevation_gain_m ?? "";
    f.location.value = r.location || ""; f.priority.value = r.priority;
    f.capacity_key.value = r.capacity_key || "durability";
    f.target_value.value = r.target_value == null ? "" : ["base", "threshold"].includes(r.capacity_key) ? fmtPace(r.target_value).replace("/km", "") : r.target_value;
    f.goal.value = r.goal_time_s ? fmtHms(r.goal_time_s) : ""; f.url.value = r.url || ""; f.notes.value = r.notes || "";
    f.dataset.editId = r.id; f.querySelector("button[type=submit]").textContent = "Aggiorna";
    f.closest("details").open = true; f.scrollIntoView({ behavior: "smooth" });
  }));
}

// Il form cambia campi in base al tipo: gara, tempo su distanza, capacità.
function syncGoalForm() {
  const f = $("#race-form"), k = f.kind.value;
  f.querySelectorAll(".only-distance").forEach((el) => el.classList.toggle("hidden", k === "capacity"));
  f.querySelectorAll(".only-capacity").forEach((el) => el.classList.toggle("hidden", k !== "capacity"));
  f.querySelectorAll(".only-race").forEach((el) => el.classList.toggle("hidden", k !== "race"));
  f.distance_km.required = k !== "capacity";
  f.race_date.required = k === "race";
  f.querySelector(".date-label").textContent = k === "race" ? "Data" : "Entro il (facoltativa)";
  f.target_value.required = k === "capacity";
  f.target_value.placeholder = { durability: "35", base: "6:00", threshold: "5:15", vo2: "52", climb: "1500" }[f.capacity_key.value];
}
$("#race-form").kind.addEventListener("change", syncGoalForm);
$("#race-form").capacity_key.addEventListener("change", syncGoalForm);

function fmtHms(sec) {
  const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = Math.round(sec % 60);
  return `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

$("#race-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = new FormData(e.target);
  const kind = f.get("kind"), cap = kind === "capacity", editId = e.target.dataset.editId;
  const key = f.get("capacity_key"), tv = f.get("target_value");
  const row = { kind, name: f.get("name"), race_date: f.get("race_date") || null, priority: f.get("priority"),
    distance_km: cap ? null : +f.get("distance_km"), terrain: cap ? "road" : f.get("terrain"),
    elevation_gain_m: cap || f.get("elevation_gain_m") === "" ? null : +f.get("elevation_gain_m"),
    goal_time_s: cap ? null : parseDur(f.get("goal")),
    capacity_key: cap ? key : null, target_value: cap ? (["base", "threshold"].includes(key) ? parseDur(tv) : +String(tv).replace(",", ".")) : null,
    location: kind === "race" ? f.get("location") || null : null, url: kind === "race" ? f.get("url") || null : null, notes: f.get("notes") || null };
  const today = isoDay(new Date());
  const active = state.races.filter((r) => r.id !== editId && !r.result_time_s && (!r.race_date || r.race_date >= today));
  const a = active.find((r) => r.priority === "A");
  if (row.priority === "A" && a) return alert(`Puoi avere un solo obiettivo stagionale: ora è "${a.name}". Cambia prima la sua priorità.`);
  if (row.priority === "B" && active.filter((r) => r.priority === "B").length >= 3) return alert("Hai già 3 obiettivi importanti: mettine uno in C prima di aggiungerne un altro.");
  const q = editId ? sb.from("races").update(row).eq("id", editId) : sb.from("races").insert(row);
  const { data, error } = await q.select().single();
  if (error) return alert(error.message);
  state.races = state.races.filter((r) => r.id !== data.id).concat(data);
  delete e.target.dataset.editId; e.target.querySelector("button[type=submit]").textContent = "Salva";
  e.target.reset(); syncGoalForm(); e.target.closest("details").open = false; renderRaces(); renderOverview();
});

// ---------- piano ----------
function renderPlan() {
  const sel = $("#plan-month");
  if (!state.plans.length) { $("#plan-title").textContent = "Piano"; $("#plan-summary").textContent = "Nessun piano ancora. Il primo arriva a inizio mese, costruito sulle tue gare e sul mese precedente."; sel.classList.add("hidden"); $("#plan-list").innerHTML = ""; return; }
  if (!sel.options.length) {
    sel.innerHTML = state.plans.map((p) => `<option value="${p.id}">${fmtDate(p.month, { month: "long", year: "numeric" })}</option>`).join("");
    sel.addEventListener("change", renderPlan);
  }
  const plan = state.plans.find((p) => p.id === sel.value) || state.plans[0];
  $("#plan-title").textContent = `Piano di ${fmtDate(plan.month, { month: "long", year: "numeric" })}`;
  $("#plan-summary").textContent = plan.summary || "";
  const today = isoDay(new Date());
  const byId = new Map(state.activities.map((a) => [a.id, a]));
  const items = state.planned.filter((w) => w.plan_id === plan.id);
  $("#plan-list").innerHTML = items.map((w) => {
    const done = w.completed_activity_id && byId.get(w.completed_activity_id);
    const status = w.workout_type === "rest" ? ["todo", "Riposo"] : done ? ["done", `✓ Fatto · ${valueOf(done) ?? "–"}/100`] : w.day < today ? ["missed", "✗ Saltato"] : ["todo", "Da fare"];
    const move = !done ? moveControls(w) : "";
    const target = [w.target_distance_km && `${w.target_distance_km} km`, w.target_duration_min && `${w.target_duration_min} min`, w.target_pace, w.target_hr_zone].filter(Boolean).join(" · ");
    return `<div class="card plan-item"><div class="day">${fmtDate(w.day, { weekday: "short", day: "numeric", month: "short" })}</div>
      <div><strong>${esc(w.title)}</strong> <span class="tag">${TYPE_LABELS[w.workout_type] || w.workout_type}</span>${movedNote(w)}${target ? `<div class="muted">${esc(target)}</div>` : ""}${w.description ? `<div>${esc(w.description)}</div>` : ""}${move}</div>
      <div class="status ${status[0]}">${status[1]}</div></div>`;
  }).join("");
}

// ---------- piano vs fatto (settimana) ----------
let vsWeekOffset = 0;
const localIso = (d) => isoDay(new Date(d.getTime() - d.getTimezoneOffset() * 6e4));
function renderPlanVsDone() {
  const start = weekStart(new Date()); start.setDate(start.getDate() + 7 * vsWeekOffset);
  const end = new Date(start); end.setDate(end.getDate() + 6);
  $("#week-title").textContent = `Settimana ${isoWeek(start)} · ${fmtDate(start, { day: "numeric", month: "short" })} – ${fmtDate(end, { day: "numeric", month: "short" })}`;
  const sched = state.settings?.weekly_schedule || {};
  const todayIso = localIso(new Date());
  let kmPlan = 0, kmDone = 0, runsPlan = 0, runsDone = 0, otherPlan = 0, otherDone = 0;
  const rows = [];
  for (let i = 0; i < 7; i++) {
    const d = new Date(start); d.setDate(d.getDate() + i);
    const iso = localIso(d);
    const plan = state.planned.filter((w) => w.day === iso && w.workout_type !== "rest");
    const rest = state.planned.find((w) => w.day === iso && w.workout_type === "rest");
    const acts = state.activities.filter((a) => localIso(new Date(a.start_time)) === iso);
    const runs = acts.filter(isRun), others = acts.filter((a) => !isRun(a));
    const schedOther = (sched[WEEK_DAYS[i][0]]?.acts || []).filter((a) => ["crossfit", "swim"].includes(a));
    // previsto
    const planTxt = plan.map((w) => `<strong>${esc(w.title)}</strong>${w.target_distance_km ? ` · ${w.target_distance_km} km` : ""}${movedNote(w)}`);
    const schedTxt = schedOther.map((a) => esc((SPORTS.find(([k]) => k === a) || [a, a])[1]));
    const away = state.planned.filter((w) => w.original_day === iso && w.day !== iso).map((w) => `<span class="muted"><s>${esc(w.title)}</s> <span class="moved">→ spostata a ${shortDay(w.day)}</span></span>`);
    const prev = [...planTxt, ...schedTxt, ...away].join("<br>") || `<span class="muted">${rest ? esc(rest.title) : "Riposo"}</span>`;
    // fatto
    const done = acts.map((a) => `${sportLabel(a)} ${isRun(a) ? `${((a.distance_m || 0) / 1000).toFixed(1)} km` : fmtHours(a.duration_s || 0)}${valueOf(a) != null ? ` · ${valueOf(a)}/100` : ""}`).join("<br>") || '<span class="muted">–</span>';
    // esito
    const tgt = plan.reduce((s, w) => s + (w.target_distance_km || 0), 0);
    const km = runs.reduce((s, a) => s + (a.distance_m || 0), 0) / 1000;
    kmPlan += tgt; kmDone += km; runsPlan += plan.length; runsDone += Math.min(plan.length, runs.length);
    otherPlan += schedOther.length; otherDone += Math.min(schedOther.length, others.length);
    const future = iso > todayIso;
    let esito;
    if (!plan.length && !schedOther.length) esito = acts.length ? '<span class="vs-diff">extra</span>' : away.length ? '<span class="vs-na">spostata</span>' : '<span class="vs-na">riposo</span>';
    else if (plan.length && !runs.length) esito = future || iso === todayIso ? '<span class="vs-na">da fare</span>' : '<span class="vs-miss">✗ saltata</span>';
    else if (plan.length && tgt) { const r = km / tgt; esito = r < 0.85 ? `<span class="vs-diff">↓ ${Math.round(r * 100)}%</span>` : r > 1.15 ? `<span class="vs-diff">↑ ${Math.round(r * 100)}%</span>` : '<span class="vs-ok">✓ in linea</span>'; }
    else if (plan.length) esito = '<span class="vs-ok">✓ fatta</span>';
    else esito = others.length ? '<span class="vs-ok">✓ fatto</span>' : future || iso === todayIso ? '<span class="vs-na">da fare</span>' : '<span class="vs-miss">✗ saltato</span>';
    rows.push(`<tr class="${iso === todayIso ? "today" : ""}"><td>${d.toLocaleDateString("it-IT", { weekday: "short", day: "numeric" })}</td><td data-l="Previsto">${prev}</td><td data-l="Fatto">${done}</td><td class="esito">${esito}</td></tr>`);
  }
  $("#week-vs").innerHTML = `<tr class="vs-head"><th>Giorno</th><th>Previsto</th><th>Fatto</th><th>Esito</th></tr>${rows.join("")}`;
  $("#week-summary").innerHTML = [
    ["Km di corsa", `${kmDone.toFixed(1)} / ${kmPlan.toFixed(1)}`],
    ["Corse", `${runsDone} / ${runsPlan}`],
    ["Altri sport", `${otherDone} / ${otherPlan}`],
  ].map(([l, v]) => `<div>${l}<br><strong>${v}</strong></div>`).join("") + '<div class="muted" style="align-self:end">fatto / previsto</div>';
}
$("#week-prev").addEventListener("click", () => { vsWeekOffset--; renderPlanVsDone(); });
$("#week-next").addEventListener("click", () => { vsWeekOffset++; renderPlanVsDone(); });
$("#week-today").addEventListener("click", () => { vsWeekOffset = 0; renderPlanVsDone(); });

// ---------- spostare una seduta ----------
// Una seduta non fatta si può spostare di 1 o 2 giorni rispetto al giorno scritto dal coach
// (o riportare indietro). Gli avvisi non bloccano: segnalano i conflitti con la settimana tipo.
const HARD = ["intervals", "tempo", "long", "race"];
const addDays = (iso, n) => { const d = new Date(`${iso}T12:00:00`); d.setDate(d.getDate() + n); return localIso(d); };
const shortDay = (iso) => new Date(`${iso}T12:00:00`).toLocaleDateString("it-IT", { weekday: "short", day: "numeric", month: "short" });
const movedNote = (w) => w.original_day && w.original_day !== w.day ? ` <span class="moved">↪ spostata da ${shortDay(w.original_day)}</span>` : "";
function dayHasCrossfit(iso) {
  const sched = state.settings?.weekly_schedule || {};
  const key = WEEK_DAYS[(new Date(`${iso}T12:00:00`).getDay() + 6) % 7][0];
  if ((sched[key]?.acts || []).includes("crossfit")) return true;
  return state.planned.some((p) => p.day === iso && p.workout_type === "rest" && /\b(cf|crossfit)\b/i.test(p.title || ""));
}
function moveTargets(w) {
  const orig = w.original_day || w.day, today = localIso(new Date());
  return [orig, addDays(orig, 1), addDays(orig, 2)].filter((d) => d !== w.day && d >= today);
}
function moveWarnings(w, iso) {
  const out = [], hard = HARD.includes(w.workout_type), quality = ["intervals", "tempo"].includes(w.workout_type);
  const runsOn = (d) => state.planned.filter((p) => p.id !== w.id && p.day === d && p.workout_type !== "rest");
  for (const p of runsOn(iso)) out.push(["easy", "recovery"].includes(p.workout_type) && w.workout_type !== "easy"
    ? `C'è già "${p.title}": fai solo la seduta spostata e salta la facile.`
    : `C'è già "${p.title}" quel giorno: diventerebbero due corse, meglio farne una sola.`);
  if (hard && dayHasCrossfit(iso)) out.push("Stesso giorno del CrossFit: meglio una corsa facile o una qualità breve.");
  if (quality && dayHasCrossfit(addDays(iso, -1))) out.push("Il giorno dopo un CrossFit: niente ripetute dure, rischi di farla stanco.");
  if (hard) for (const d of [addDays(iso, -1), addDays(iso, 1)]) {
    for (const p of runsOn(d)) if (HARD.includes(p.workout_type)) out.push(`Attaccata a "${p.title}" (${shortDay(d)}): due sedute impegnative di fila.`);
  }
  return out;
}
function moveControls(w) {
  if (w.workout_type === "rest" || !moveTargets(w).length) return "";
  return `<div class="move"><button type="button" class="ghost small move-btn" data-move="${w.id}">Sposta ▾</button><div class="move-panel hidden" data-panel="${w.id}"></div></div>`;
}
document.addEventListener("click", async (e) => {
  const open = e.target.closest("[data-move]");
  if (open) {
    const w = state.planned.find((p) => p.id === open.dataset.move);
    const panel = open.nextElementSibling;
    if (!panel.classList.contains("hidden")) { panel.classList.add("hidden"); return; }
    panel.innerHTML = moveTargets(w).map((d) => {
      const warn = moveWarnings(w, d);
      const back = d === (w.original_day || w.day);
      return `<div class="move-opt"><button type="button" class="btn move-to ${warn.length ? "warn" : ""}" data-move-to="${d}" data-id="${w.id}">${back ? "↩ Riporta a" : "→"} ${shortDay(d)}</button>${warn.length ? `<ul class="move-warn">${warn.map((t) => `<li>⚠ ${esc(t)}</li>`).join("")}</ul>` : '<span class="move-ok">✓ nessun conflitto</span>'}</div>`;
    }).join("") + '<p class="muted move-hint">Il coach terrà la seduta nel giorno nuovo alla revisione di domenica.</p>';
    panel.classList.remove("hidden");
    return;
  }
  const go = e.target.closest("[data-move-to]");
  if (go) {
    go.disabled = true;
    const { data, error } = await sb.rpc("move_planned_workout", { p_id: go.dataset.id, p_day: go.dataset.moveTo });
    if (error) { go.disabled = false; return alert(`Non spostata: ${error.message}`); }
    const row = Array.isArray(data) ? data[0] : data;
    state.planned = state.planned.map((p) => (p.id === row.id ? row : p)).sort((a, b) => a.day.localeCompare(b.day));
    renderAgenda(); renderPlan(); renderPlanVsDone();
  }
});

// ---------- impostazioni ----------
function renderSettings() {
  const s = state.settings || {}; const f = $("#settings-form");
  // Parametri FC in sola lettura: li scrive il sync da Garmin (athlete_settings.garmin_hr).
  const g = s.garmin_hr || {};
  const val = (k) => g[k] ?? s[k];
  const items = [["FC massima", val("hr_max"), "bpm"], ["FC a riposo", val("hr_rest"), "bpm, media 7 giorni"], ["FC di soglia", val("lthr"), "bpm"], ["Passo di soglia", val("threshold_pace_s_per_km") ? fmtPace(val("threshold_pace_s_per_km")).replace("/km", "") : null, "min/km"]];
  $("#garmin-params").innerHTML = items.map(([l, v, u]) => `<div class="gp"><div class="label">${l}</div><div class="value">${v ?? "–"}</div><div class="sub">${v != null ? u : "stimato dai tuoi dati"}</div></div>`).join("")
    + `<p class="muted gp-note">${g.updated ? `Da Garmin, aggiornati il ${fmtDate(g.updated, { day: "numeric", month: "long" })}.` : "Arriveranno da Garmin alla prossima sincronizzazione."}</p>`;
  f.utmb_index.value = s.utmb_index ?? ""; f.itra_score.value = s.itra_score ?? "";
}
$("#settings-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target; const n = (v) => (v === "" ? null : +v);
  const row = { id: 1, utmb_index: n(f.utmb_index.value), itra_score: n(f.itra_score.value), updated_at: new Date().toISOString() };
  const { error } = await sb.from("athlete_settings").upsert(row);
  $("#settings-msg").textContent = error ? `Errore: ${error.message}` : "Salvato. Le analisi si aggiornano alla prossima sincronizzazione.";
});

// ---------- settimana tipo ----------
const WEEK_DAYS = [["mon", "Lunedì"], ["tue", "Martedì"], ["wed", "Mercoledì"], ["thu", "Giovedì"], ["fri", "Venerdì"], ["sat", "Sabato"], ["sun", "Domenica"]];
const SPORTS = [["road", "Corsa su strada"], ["trail", "Trail"], ["long", "Lungo corsa"], ["crossfit", "CrossFit"], ["swim", "Nuoto"]];
const sportSelect = (d, value = "") => `<span class="sport-pick"><select name="${d}_sport"><option value="">Riposo</option>${SPORTS.map(([v, l]) => `<option value="${v}" ${v === value ? "selected" : ""}>${l}</option>`).join("")}</select><button type="button" class="ghost small" data-remove title="Togli">×</button></span>`;
function renderWeek() {
  const w = state.settings?.weekly_schedule || {};
  $("#week-grid").innerHTML = WEEK_DAYS.map(([d, label]) => {
    const acts = (w[d]?.acts || []).filter((a) => SPORTS.some(([v]) => v === a));
    return `<div class="week-row"><div class="day-name">${label}</div>
      <div class="sports" data-day="${d}">${(acts.length ? acts : [""]).map((a) => sportSelect(d, a)).join("")}<button type="button" class="ghost small" data-add="${d}">+ sport</button></div>
      <input class="note" name="${d}_note" placeholder="Note: es. running club, orario, terreno del lungo" value="${esc(w[d]?.note || "")}">
    </div>`;
  }).join("");
}
$("#week-grid").addEventListener("click", (e) => {
  const add = e.target.closest("[data-add]");
  if (add) { add.insertAdjacentHTML("beforebegin", sportSelect(add.dataset.add)); return; }
  const rm = e.target.closest("[data-remove]");
  if (rm) {
    const box = rm.closest(".sports");
    if (box.querySelectorAll(".sport-pick").length > 1) rm.parentElement.remove(); else box.querySelector("select").value = "";
  }
});
$("#week-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target; const sched = {};
  for (const [d] of WEEK_DAYS) {
    const acts = [...new Set([...f.querySelectorAll(`select[name=${d}_sport]`)].map((s) => s.value).filter(Boolean))];
    sched[d] = { acts, note: f.elements[`${d}_note`].value.trim() };
  }
  const { error } = await sb.from("athlete_settings").upsert({ id: 1, weekly_schedule: sched, updated_at: new Date().toISOString() });
  if (!error) state.settings = { ...(state.settings || {}), weekly_schedule: sched };
  $("#week-msg").textContent = error ? `Errore: ${error.message}` : "Salvata. Il coach la userà dal prossimo piano.";
});

init();
