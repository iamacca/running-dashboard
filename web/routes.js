// Percorsi consigliati: anelli con distanza e dislivello del lungo del piano.
// Routing e geocoding: openrouteservice (gratuito, dati OpenStreetMap) con la chiave di Andrea,
// salvata nella tabella route_keys (leggibile solo dal proprietario), mai nel codice.
// Mappa: Leaflet + tasselli CARTO (scura) e OpenTopoMap (curve di livello).

const ORS = "https://api.heigit.org";
const LEAFLET = "https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/";
const TILES = {
  dark: ["https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png", '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> · © <a href="https://carto.com/attributions">CARTO</a>', 19],
  topo: ["https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png", '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> · © <a href="https://opentopomap.org">OpenTopoMap</a> (CC-BY-SA)', 17],
};
const TRAIL_WAYTYPES = new Set([4, 5, 7, 8]); // path, track, footway, steps
const CANDIDATES = 6;

const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmtKm = (m) => (m / 1000).toLocaleString("it-IT", { maximumFractionDigits: 1, minimumFractionDigits: 1 });
const fmtInt = (n) => Math.round(n).toLocaleString("it-IT");

let ctx; // { sb, state }
const rs = { key: null, keyLoaded: false, start: null, startLabel: "", results: [], sel: 0, round: 0, map: null, layers: {}, line: null, marker: null, base: "dark" };

export function initRoutes(sb, state) {
  ctx = { sb, state };
  $("#route-form").addEventListener("submit", onSearch);
  $("#route-long").addEventListener("change", updateTarget);
  $("#route-here").addEventListener("click", useMyPosition);
  $("#route-start").addEventListener("input", () => { rs.start = null; });
  document.querySelectorAll("#route-terrain button").forEach((b) => b.addEventListener("click", () => setTerrain(b.dataset.v)));
  $("#route-alts").addEventListener("click", (e) => { const b = e.target.closest("[data-i]"); if (b) select(+b.dataset.i); });
  $("#route-more").addEventListener("click", () => search(true));
  $("#route-gpx").addEventListener("click", downloadGpx);
  $("#route-key-form").addEventListener("submit", saveKey);
  $("#route-key-change").addEventListener("click", () => showKeyForm(true));
  document.querySelectorAll("#route-base button").forEach((b) => b.addEventListener("click", () => setBase(b.dataset.v)));
  document.querySelector('nav button[data-tab="routes"]').addEventListener("click", onOpen);
}

// ---------- apertura sezione ----------
async function onOpen() {
  renderLongs();
  if (!rs.keyLoaded) {
    const { data, error } = await ctx.sb.from("route_keys").select("ors_api_key").eq("id", 1).maybeSingle();
    if (error) console.error(error);
    rs.key = data?.ors_api_key || null; rs.keyLoaded = true;
  }
  showKeyForm(!rs.key);
}

function showKeyForm(show) {
  $("#route-key-card").classList.toggle("hidden", !show);
  $("#route-key-change").classList.toggle("hidden", show || !rs.key);
}

async function saveKey(e) {
  e.preventDefault();
  const key = e.target.ors_key.value.trim();
  if (!key) return;
  const { error } = await ctx.sb.from("route_keys").upsert({ id: 1, ors_api_key: key, updated_at: new Date().toISOString() });
  $("#route-key-msg").textContent = error ? `Errore: ${error.message}` : "Chiave salvata.";
  if (!error) { rs.key = key; e.target.reset(); showKeyForm(false); }
}

// ---------- lunghi del piano ----------
const todayIso = () => { const d = new Date(); return new Date(d.getTime() - d.getTimezoneOffset() * 6e4).toISOString().slice(0, 10); };
export function parseTarget(w) {
  const text = `${w.title || ""} ${w.description || ""}`;
  const up = text.match(/(\d{2,4})\s*(?:m\s*)?D\+/i);
  const km = w.target_distance_km || +(text.match(/(\d+(?:[.,]\d+)?)\s*km/i)?.[1] || "0").replace(",", ".") || null;
  return { km, up: up ? +up[1] : 0 };
}
function longs() {
  const t = todayIso();
  return ctx.state.planned.filter((w) => w.workout_type === "long" && w.day >= t).slice(0, 12);
}
function renderLongs() {
  const sel = $("#route-long"); const cur = sel.value;
  const items = longs();
  sel.innerHTML = items.map((w) => {
    const { km, up } = parseTarget(w);
    const label = `${new Date(w.day).toLocaleDateString("it-IT", { weekday: "short", day: "numeric", month: "short" })} · ${w.title.replace(/^[^\p{L}\d]+/u, "")}`;
    return `<option value="${w.id}" data-km="${km || ""}" data-up="${up}">${esc(label)}</option>`;
  }).join("") + `<option value="custom">Altro: scelgo io km e D+</option>`;
  if ([...sel.options].some((o) => o.value === cur)) sel.value = cur;
  updateTarget();
}

function nextARaceTrail() {
  const t = todayIso();
  const r = ctx.state.races.filter((x) => x.race_date >= t).sort((a, b) => (a.priority === "A" ? -1 : 0) - (b.priority === "A" ? -1 : 0) || a.race_date.localeCompare(b.race_date))[0];
  return r ? { trail: r.terrain === "trail", name: r.name } : null;
}

let terrain = "trail";
function setTerrain(v) {
  terrain = v;
  document.querySelectorAll("#route-terrain button").forEach((b) => b.classList.toggle("on", b.dataset.v === v));
}

function target() {
  const o = $("#route-long").selectedOptions[0];
  if (!o || o.value === "custom") return { km: +$("#route-km").value || 0, up: +$("#route-up").value || 0, workout: null };
  return { km: +o.dataset.km || 0, up: +o.dataset.up || 0, workout: ctx.state.planned.find((w) => w.id === o.value) };
}

function updateTarget() {
  const custom = $("#route-long").value === "custom";
  $("#route-custom").classList.toggle("hidden", !custom);
  const t = target();
  const race = nextARaceTrail();
  const text = `${t.workout?.title || ""} ${t.workout?.description || ""}`.toLowerCase();
  const trail = /montagna|trail|sentier|collin/.test(text) || (t.km && t.up / t.km >= 15) || race?.trail;
  setTerrain(trail ? "trail" : "road");
  $("#route-target").innerHTML = t.km ? `<div><div class="label">Obiettivo</div><div class="v">${fmtInt(t.km)}<small>km</small></div></div>${t.up ? `<div><div class="label">&nbsp;</div><div class="v">${fmtInt(t.up)}<small>m D+</small></div></div>` : ""}
    <p class="muted">Fondo proposto: <strong>${trail ? "sentiero" : "strada"}</strong>${race ? `, in base al piano e alla gara obiettivo (${esc(race.name)})` : " in base al piano"}. Puoi cambiarlo.</p>` : `<p class="muted">Questo lungo non ha una distanza nel piano: scegli "Altro" e scrivi km e D+.</p>`;
}

// ---------- partenza ----------
function useMyPosition() {
  if (!navigator.geolocation) return msg("Il browser non dà la posizione: scrivi un indirizzo.");
  msg("Cerco la tua posizione…");
  navigator.geolocation.getCurrentPosition((p) => {
    rs.start = [p.coords.longitude, p.coords.latitude]; rs.startLabel = "La mia posizione";
    $("#route-start").value = "La mia posizione"; msg("");
  }, () => msg("Posizione non disponibile: scrivi città o indirizzo."), { enableHighAccuracy: true, timeout: 10000 });
}

async function geocode(text) {
  const u = new URL(`${ORS}/pelias/v1/search`);
  u.search = new URLSearchParams({ api_key: rs.key, text, size: "1", "focus.point.lat": "45.07", "focus.point.lon": "7.69" });
  const r = await fetch(u);
  if (!r.ok) throw new Error(r.status === 403 || r.status === 401 ? "chiave openrouteservice non valida" : `ricerca luogo non riuscita (${r.status})`);
  const f = (await r.json()).features?.[0];
  if (!f) throw new Error("luogo non trovato: prova ad aggiungere la città");
  return { coords: f.geometry.coordinates, label: f.properties.label };
}

// ---------- ricerca percorsi ----------
function msg(t, warn = false) { const m = $("#route-msg"); m.textContent = t; m.classList.toggle("warn", warn); }

async function onSearch(e) { e.preventDefault(); rs.round = 0; await search(false); }

async function roundTrip(lengthM, seed, points) {
  const r = await fetch(`${ORS}/openrouteservice/v2/directions/${terrain === "trail" ? "foot-hiking" : "foot-walking"}/geojson`, {
    method: "POST",
    headers: { authorization: rs.key, "content-type": "application/json" },
    body: JSON.stringify({ coordinates: [rs.start], elevation: true, instructions: false, extra_info: ["waytype"], options: { round_trip: { length: Math.round(lengthM), points, seed } } }),
  });
  if (r.status === 429) throw new Error("limite giornaliero di openrouteservice raggiunto: riprova più tardi");
  if (r.status === 401 || r.status === 403) throw new Error("chiave openrouteservice non valida");
  if (!r.ok) return null; // un seme può fallire (es. zona senza strade): si ignora
  const f = (await r.json()).features?.[0];
  if (!f) return null;
  const coords = f.geometry.coordinates;
  const dist = f.properties.summary?.distance || 0;
  const wt = f.properties.extras?.waytypes?.summary || [];
  const trailPct = Math.round(wt.filter((x) => TRAIL_WAYTYPES.has(x.value)).reduce((s, x) => s + x.amount, 0));
  const eles = coords.map((c) => c[2]).filter((v) => v != null);
  return { coords, dist, up: f.properties.ascent || 0, down: f.properties.descent || 0, trailPct, maxEle: Math.max(...eles), minEle: Math.min(...eles), startEle: eles[0] };
}

function score(c, t) {
  const dErr = Math.abs(c.dist / 1000 - t.km) / t.km;
  const uErr = t.up ? Math.abs(c.up - t.up) / Math.max(t.up, 100) : c.up / Math.max(t.km * 30, 100) * 0.3;
  return dErr + 0.8 * uErr;
}

async function search(more) {
  const t = target();
  if (!rs.key) { showKeyForm(true); return msg("Prima salva la chiave gratuita di openrouteservice.", true); }
  if (!t.km) return msg("Manca la distanza: scegli un lungo o scrivi i km.", true);
  if (t.km > 90) return msg("Per gli anelli il limite del servizio è 100 km.", true);
  const btn = $("#route-go"); btn.disabled = true; $("#route-more").disabled = true;
  try {
    const text = $("#route-start").value.trim();
    if (!rs.start) {
      if (!text) throw new Error("scrivi da dove parti o usa la tua posizione");
      msg("Cerco il luogo…");
      const g = await geocode(text); rs.start = g.coords; rs.startLabel = g.label;
    }
    msg(`Calcolo ${CANDIDATES} anelli da ${rs.startLabel}…`);
    if (more) rs.round++;
    const base = rs.round * CANDIDATES;
    // ORS tende ad allungare gli anelli: si chiede un po' meno della distanza obiettivo
    let factor = 0.9;
    const run = (f) => Promise.all(Array.from({ length: CANDIDATES }, (_, i) => roundTrip(t.km * 1000 * f, base + i + 1, 3 + (i % 3))));
    let cands = (await run(factor)).filter(Boolean);
    if (cands.length) {
      const ratio = cands.reduce((s, c) => s + c.dist, 0) / cands.length / (t.km * 1000);
      if (Math.abs(ratio - 1) > 0.15) { factor = factor / ratio; cands = cands.concat((await run(factor)).filter(Boolean)); }
    }
    if (!cands.length) throw new Error("nessun anello trovato da qui: prova un punto di partenza vicino a strade o sentieri");
    cands.forEach((c) => { c.score = score(c, t); });
    cands.sort((a, b) => a.score - b.score);
    rs.results = cands.slice(0, 3); rs.target = t;
    msg("");
    renderResults(); select(0);
  } catch (err) {
    msg(`Non riesco: ${err.message}.`, true);
  } finally { btn.disabled = false; $("#route-more").disabled = false; }
}

// ---------- risultati ----------
function matchLabel(c, t) {
  const dOk = Math.abs(c.dist / 1000 - t.km) / t.km <= 0.1;
  if (!t.up) return dOk ? ["good", "Molto simile"] : ["ok", c.dist / 1000 > t.km ? "Più lungo" : "Più corto"];
  const uRel = (c.up - t.up) / Math.max(t.up, 100);
  if (dOk && Math.abs(uRel) <= 0.2) return ["good", "Molto simile"];
  if (Math.abs(uRel) > 0.2) return ["ok", uRel < 0 ? "Meno salita" : "Più salita"];
  return ["ok", c.dist / 1000 > t.km ? "Più lungo" : "Più corto"];
}

function renderResults() {
  const t = rs.target;
  $("#route-result").classList.remove("hidden");
  $("#route-alts").innerHTML = rs.results.map((c, i) => {
    const [cls, lbl] = matchLabel(c, t);
    return `<button type="button" class="alt" data-i="${i}"><span class="row"><span class="t">Anello ${"ABC"[i]}</span><span class="match ${cls}">${lbl}</span></span>
      <span class="s">${fmtKm(c.dist)} km · ${fmtInt(c.up)} m D+${terrain === "trail" ? ` · ${c.trailPct}% sentiero` : ""}</span></button>`;
  }).join("");
  const best = rs.results[0];
  const snowy = best.startEle > 1500 && [10, 11, 0, 1, 2, 3].includes(new Date((t.workout?.day || todayIso()) + "T12:00").getMonth());
  const far = t.up && Math.abs(best.up - t.up) / Math.max(t.up, 100) > 0.3;
  $("#route-warn").innerHTML = [
    snowy && `<div class="warnbox"><b>❄ Neve possibile.</b> Partenza a ${fmtInt(best.startEle)} m in inverno: sopra i 1.500 m molti sentieri possono essere innevati e la mappa non lo sa. Controlla le condizioni prima di partire.</div>`,
    far && `<div class="warnbox"><b>Dislivello lontano dal piano.</b> Da qui il giro più simile ha ${fmtInt(best.up)} m D+ invece di ${fmtInt(t.up)}. ${best.up < t.up ? "Prova a partire più vicino alle salite o a ripetere un tratto in salita." : "Prova a partire più in basso o scegli strada."}</div>`,
  ].filter(Boolean).join("");
}

function paceFor(t) {
  const m = (t.workout?.target_pace || "").match(/(\d+):(\d{2})/);
  return m ? +m[1] * 60 + +m[2] : 420;
}

function select(i) {
  rs.sel = i; const c = rs.results[i]; const t = rs.target;
  document.querySelectorAll("#route-alts .alt").forEach((b, j) => b.classList.toggle("sel", j === i));
  const effortKm = c.dist / 1000 + c.up / 100;
  const sec = effortKm * paceFor(t);
  const h = Math.floor(sec / 3600), m = Math.round((sec % 3600) / 60 / 5) * 5;
  $("#route-kpis").innerHTML = [
    [fmtKm(c.dist), "km", true], [fmtInt(c.up), "m D+"], [fmtInt(c.maxEle), "quota max (m)"],
    [`~${h ? `${h}h${String(m).padStart(2, "0")}` : `${m} min`}`, "tempo stimato"],
    ...(terrain === "trail" ? [[`${c.trailPct}%`, "sentiero"]] : []),
  ].map(([v, l, hero]) => `<div class="kpi"><div class="v${hero ? " hero-v" : ""}">${v}</div><div class="l">${l}</div></div>`).join("");
  $("#route-profile").innerHTML = profileSvg(c);
  $("#route-profile-label").textContent = `Profilo altimetrico · ${fmtInt(c.minEle)} → ${fmtInt(c.maxEle)} m`;
  drawMap(c);
}

function haversine(a, b) {
  const R = 6371e3, r = Math.PI / 180;
  const dLat = (b[1] - a[1]) * r, dLon = (b[0] - a[0]) * r;
  const x = Math.sin(dLat / 2) ** 2 + Math.cos(a[1] * r) * Math.cos(b[1] * r) * Math.sin(dLon / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(x));
}

function profileSvg(c) {
  let d = 0; const pts = c.coords.map((p, i) => { if (i) d += haversine(c.coords[i - 1], p); return [d, p[2] ?? c.minEle]; });
  const W = 600, H = 90, span = Math.max(c.maxEle - c.minEle, 50);
  const xy = pts.map(([x, y]) => `${(x / d * W).toFixed(1)},${(H - 6 - (y - c.minEle) / span * (H - 14)).toFixed(1)}`);
  return `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" aria-hidden="true"><defs><linearGradient id="rg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="var(--accent)" stop-opacity=".45"/><stop offset="1" stop-color="var(--accent)" stop-opacity="0"/></linearGradient></defs>
    <path d="M0,${H} L${xy.join(" L")} L${W},${H}Z" fill="url(#rg)"/><path d="M${xy.join(" L")}" fill="none" stroke="var(--accent)" stroke-width="2" vector-effect="non-scaling-stroke"/></svg>`;
}

// ---------- mappa ----------
function loadLeaflet() {
  if (window.L) return Promise.resolve();
  return new Promise((res, rej) => {
    const l = document.createElement("link"); l.rel = "stylesheet"; l.href = `${LEAFLET}leaflet.css`; document.head.append(l);
    const s = document.createElement("script"); s.src = `${LEAFLET}leaflet.js`; s.onload = res; s.onerror = () => rej(new Error("mappa non caricata")); document.head.append(s);
  });
}

async function drawMap(c) {
  try { await loadLeaflet(); } catch { $("#route-map").textContent = "Mappa non disponibile ora."; return; }
  const L = window.L;
  if (!rs.map) {
    rs.map = L.map("route-map", { zoomControl: true, attributionControl: true });
    for (const [k, [url, attribution, maxZoom]] of Object.entries(TILES)) rs.layers[k] = L.tileLayer(url, { attribution, maxZoom, subdomains: k === "topo" ? "abc" : "abcd" });
    rs.layers[rs.base].addTo(rs.map);
  }
  rs.line?.remove(); rs.glow?.remove(); rs.marker?.remove();
  const ll = c.coords.map((p) => [p[1], p[0]]);
  const accent = getComputedStyle(document.documentElement).getPropertyValue("--accent").trim() || "#d4ff3a";
  rs.glow = L.polyline(ll, { color: accent, weight: 10, opacity: 0.2 }).addTo(rs.map);
  rs.line = L.polyline(ll, { color: rs.base === "topo" ? "#ff3d7f" : accent, weight: 4.5 }).addTo(rs.map);
  rs.marker = L.circleMarker(ll[0], { radius: 8, color: accent, weight: 3, fillColor: "#000", fillOpacity: 1 }).addTo(rs.map);
  rs.map.invalidateSize();
  rs.map.fitBounds(rs.line.getBounds(), { padding: [24, 24] });
}

function setBase(v) {
  rs.base = v;
  document.querySelectorAll("#route-base button").forEach((b) => b.classList.toggle("on", b.dataset.v === v));
  if (!rs.map) return;
  Object.values(rs.layers).forEach((l) => l.remove());
  rs.layers[v].addTo(rs.map);
  rs.line?.setStyle({ color: v === "topo" ? "#ff3d7f" : getComputedStyle(document.documentElement).getPropertyValue("--accent").trim() });
}

// ---------- GPX ----------
export function toGpx(name, coords) {
  const pts = coords.map((p) => `<trkpt lat="${p[1].toFixed(6)}" lon="${p[0].toFixed(6)}">${p[2] != null ? `<ele>${p[2].toFixed(1)}</ele>` : ""}</trkpt>`).join("\n      ");
  return `<?xml version="1.0" encoding="UTF-8"?>
<gpx version="1.1" creator="Running dashboard" xmlns="http://www.topografix.com/GPX/1/1">
  <metadata><name>${esc(name)}</name></metadata>
  <trk><name>${esc(name)}</name><type>running</type>
    <trkseg>
      ${pts}
    </trkseg>
  </trk>
</gpx>
`;
}

function downloadGpx() {
  const c = rs.results[rs.sel]; if (!c) return;
  const t = rs.target;
  const name = `${t.workout ? t.workout.title.replace(/^[^\p{L}\d]+/u, "") : "Lungo"} · Anello ${"ABC"[rs.sel]}`;
  const blob = new Blob([toGpx(name, c.coords)], { type: "application/gpx+xml" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = `${(t.workout?.day || todayIso())}-anello-${"abc"[rs.sel]}-${Math.round(c.dist / 1000)}km-${Math.round(c.up)}dplus.gpx`;
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
