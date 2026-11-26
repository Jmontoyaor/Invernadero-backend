"use strict";
/* Panel del invernadero: carga inicial por REST y actualizaciones en vivo por WebSocket (/ws/live).
   Sin dependencias externas ni paso de compilación. */

const SENSORES = {
  temp:  { nombre: "Temperatura", unidad: "°C",    dec: 1 },
  hum:   { nombre: "Humedad aire", unidad: "%",    dec: 1 },
  ph:    { nombre: "pH",           unidad: "",     dec: 2 },
  ec:    { nombre: "Conductividad", unidad: "mS/cm", dec: 2 },
  luz:   { nombre: "Luz",          unidad: "lx",   dec: 0 },
  co2:   { nombre: "CO₂",          unidad: "ppm",  dec: 0 },
  suelo: { nombre: "Humedad suelo", unidad: "%",   dec: 1 },
};
const VENTANA_MS = 30 * 60 * 1000;
const OFFLINE_MS = 90 * 1000;
const MAX_COMANDOS = 60;

const estado = {
  dispositivos: new Map(),   // id -> dispositivo (con .latest)
  umbrales: [],
  comandos: [],              // más recientes primero
  series: new Map(),         // "NODO|sensor" -> [{t, v}]
  nodoSel: null,
  sensorSel: "ph",
};

/* ---------- utilidades ---------- */
const $ = (id) => document.getElementById(id);

function el(etiqueta, props = {}, ...hijos) {
  const nodo = document.createElement(etiqueta);
  for (const [k, v] of Object.entries(props)) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") nodo.className = v;
    else if (k === "text") nodo.textContent = v;
    else if (k.startsWith("on")) nodo.addEventListener(k.slice(2), v);
    else nodo.setAttribute(k, v === true ? "" : v);
  }
  for (const h of hijos.flat()) if (h !== null && h !== undefined) nodo.append(h);
  return nodo;
}

const SVG_NS = "http://www.w3.org/2000/svg";
function svg(etiqueta, atributos = {}, texto) {
  const nodo = document.createElementNS(SVG_NS, etiqueta);
  for (const [k, v] of Object.entries(atributos)) nodo.setAttribute(k, v);
  if (texto !== undefined) nodo.textContent = texto;
  return nodo;
}

async function api(ruta, opciones = {}) {
  const resp = await fetch(ruta, {
    headers: { "Content-Type": "application/json" },
    ...opciones,
  });
  if (!resp.ok) {
    let detalle = resp.statusText;
    try {
      const cuerpo = await resp.json();
      detalle = typeof cuerpo.detail === "string" ? cuerpo.detail
        : Array.isArray(cuerpo.detail) ? cuerpo.detail.map((d) => d.msg).join("; ") : detalle;
    } catch (_) { /* sin cuerpo JSON */ }
    throw new Error(detalle);
  }
  return resp.status === 204 ? null : resp.json();
}

function fmt(valor, dec = 1) {
  return valor === null || valor === undefined || Number.isNaN(valor) ? "—" : Number(valor).toFixed(dec);
}
function hora(iso) {
  return iso ? new Date(iso).toLocaleTimeString("es", { hour12: false }) : "—";
}
function enLinea(d) {
  return d.last_seen ? Date.now() - Date.parse(d.last_seen) < OFFLINE_MS : false;
}
function aLocalInput(fecha) {
  const p = (n) => String(n).padStart(2, "0");
  return `${fecha.getFullYear()}-${p(fecha.getMonth() + 1)}-${p(fecha.getDate())}T${p(fecha.getHours())}:${p(fecha.getMinutes())}`;
}

/* Umbral aplicable: los del nodo reemplazan a los globales del mismo sensor. */
function umbralDe(dispositivo, sensor) {
  const activos = estado.umbrales.filter((u) => u.active && u.sensor === sensor);
  return activos.find((u) => u.device_id === dispositivo) || activos.find((u) => u.device_id === null) || null;
}
function fueraDeUmbral(dispositivo, sensor, valor) {
  const u = umbralDe(dispositivo, sensor);
  if (!u) return false;
  return (u.min_value !== null && valor < u.min_value) || (u.max_value !== null && valor > u.max_value);
}

/* ---------- tarjetas de nodos ---------- */
function renderTarjetas() {
  const cont = $("tarjetas");
  cont.replaceChildren();
  if (estado.dispositivos.size === 0) {
    cont.append(el("p", { class: "nota", text: "No hay nodos registrados." }));
    return;
  }
  for (const d of estado.dispositivos.values()) {
    const online = enLinea(d);
    const sensores = Object.keys(SENSORES).map((s) => {
      const ult = d.latest && d.latest[s];
      const fuera = ult && fueraDeUmbral(d.id, s, ult.value);
      return el("div", { class: `sensor${ult ? "" : " vacio"}${fuera ? " fuera" : ""}`, title: fuera ? "Fuera de umbral" : null },
        el("div", { class: "nombre", text: SENSORES[s].nombre }),
        el("div", { class: "valor" }, ult ? fmt(ult.value, SENSORES[s].dec) : "—",
          ult && SENSORES[s].unidad ? el("small", { text: SENSORES[s].unidad }) : null));
    });
    cont.append(el("article", { class: `tarjeta${online ? "" : " offline"}${d.active ? "" : " inactivo"}` },
      el("div", { class: "tarjeta-cab" },
        el("div", {}, el("strong", { text: `${d.name || d.id}` }), el("span", { class: "zona", text: `${d.id} · ${d.zone || "sin zona"}` })),
        el("span", { class: `insignia ${online ? "online" : "offline"}`, text: !d.active ? "INACTIVO" : online ? "ONLINE" : "OFFLINE" })),
      el("div", { class: "meta" },
        el("span", { text: `Batería: ${d.battery_mv !== null && d.battery_mv !== undefined ? (d.battery_mv / 1000).toFixed(2) + " V" : "—"}` }),
        el("span", { text: `RSSI: ${d.rssi !== null && d.rssi !== undefined ? d.rssi + " dBm" : "—"}` }),
        el("span", { text: `Visto: ${hora(d.last_seen)}` })),
      el("div", { class: "sensores" }, sensores)));
  }
}

/* ---------- selectores de nodo ---------- */
function renderSelectores() {
  const ids = [...estado.dispositivos.keys()];
  if (!estado.nodoSel || !estado.dispositivos.has(estado.nodoSel)) estado.nodoSel = ids[0] || null;
  for (const [id, conTodos] of [["sel-nodo", false], ["cmd-nodo", false], ["rep-nodo", true]]) {
    const sel = $(id);
    const previo = sel.value;
    sel.replaceChildren();
    if (conTodos) sel.append(el("option", { value: "", text: "Todos" }));
    for (const dId of ids) sel.append(el("option", { value: dId, text: `${dId} - ${estado.dispositivos.get(dId).name}` }));
    sel.value = id === "sel-nodo" ? estado.nodoSel : (ids.includes(previo) || (conTodos && previo === "") ? previo : (conTodos ? "" : ids[0]));
  }
  renderPestanas();
}

function renderPestanas() {
  const cont = $("pestanas-sensor");
  cont.replaceChildren(...Object.keys(SENSORES).map((s) =>
    el("button", {
      type: "button", role: "tab", "aria-selected": String(s === estado.sensorSel), text: SENSORES[s].nombre,
      onclick: () => { estado.sensorSel = s; renderPestanas(); renderGrafico(); },
    })));
}

/* ---------- gráfico SVG ---------- */
function renderGrafico() {
  const g = $("grafico");
  g.replaceChildren();
  const W = 720, H = 260, ML = 52, MR = 14, MT = 12, MB = 28;
  const ahora = Date.now(), t0 = ahora - VENTANA_MS;
  const info = SENSORES[estado.sensorSel];
  const puntos = (estado.series.get(`${estado.nodoSel}|${estado.sensorSel}`) || []).filter((p) => p.t >= t0);
  const u = estado.nodoSel ? umbralDe(estado.nodoSel, estado.sensorSel) : null;

  const resumen = $("resumen-serie");
  resumen.replaceChildren();
  if (puntos.length) {
    const vs = puntos.map((p) => p.v);
    const ult = puntos[puntos.length - 1].v;
    resumen.append(
      el("span", {}, "Último: ", el("b", { text: `${fmt(ult, info.dec)} ${info.unidad}` })),
      el("span", {}, "Mín: ", el("b", { text: fmt(Math.min(...vs), info.dec) })),
      el("span", {}, "Máx: ", el("b", { text: fmt(Math.max(...vs), info.dec) })),
      el("span", {}, "Lecturas: ", el("b", { text: String(puntos.length) })));
  }

  const candidatos = puntos.map((p) => p.v);
  if (u && u.min_value !== null) candidatos.push(u.min_value);
  if (u && u.max_value !== null) candidatos.push(u.max_value);
  if (candidatos.length === 0) {
    g.append(svg("text", { x: W / 2, y: H / 2, class: "sin-datos" }, "Sin datos en los últimos 30 minutos"));
    return;
  }
  let ymin = Math.min(...candidatos), ymax = Math.max(...candidatos);
  if (ymax - ymin < 1e-6) { ymin -= 1; ymax += 1; }
  const pad = (ymax - ymin) * 0.1;
  ymin -= pad; ymax += pad;

  const X = (t) => ML + ((t - t0) / VENTANA_MS) * (W - ML - MR);
  const Y = (v) => MT + (1 - (v - ymin) / (ymax - ymin)) * (H - MT - MB);

  // banda del umbral (recortada al área de dibujo)
  if (u && (u.min_value !== null || u.max_value !== null)) {
    const yTop = u.max_value !== null ? Math.max(MT, Y(u.max_value)) : MT;
    const yBot = u.min_value !== null ? Math.min(H - MB, Y(u.min_value)) : H - MB;
    if (yBot > yTop) g.append(svg("rect", { class: "banda", x: ML, y: yTop, width: W - ML - MR, height: yBot - yTop }));
    for (const lim of [u.min_value, u.max_value]) {
      if (lim !== null && Y(lim) >= MT && Y(lim) <= H - MB) {
        g.append(svg("line", { class: "banda-borde", x1: ML, x2: W - MR, y1: Y(lim), y2: Y(lim) }));
      }
    }
  }
  // rejilla y ejes
  for (let i = 0; i <= 4; i++) {
    const v = ymin + ((ymax - ymin) * i) / 4, y = Y(v);
    g.append(svg("line", { class: "rejilla", x1: ML, x2: W - MR, y1: y, y2: y }));
    g.append(svg("text", { class: "texto-eje", x: ML - 6, y: y + 4, "text-anchor": "end" }, fmt(v, info.dec)));
  }
  g.append(svg("line", { class: "eje", x1: ML, x2: ML, y1: MT, y2: H - MB }));
  g.append(svg("line", { class: "eje", x1: ML, x2: W - MR, y1: H - MB, y2: H - MB }));
  for (const min of [30, 20, 10, 0]) {
    g.append(svg("text", { class: "texto-eje", x: X(ahora - min * 60000), y: H - 8, "text-anchor": min === 30 ? "start" : min === 0 ? "end" : "middle" },
      min === 0 ? "ahora" : `-${min} min`));
  }
  // serie
  const d = puntos.map((p, i) => `${i ? "L" : "M"}${X(p.t).toFixed(1)} ${Y(p.v).toFixed(1)}`).join(" ");
  g.append(svg("path", { class: "serie-linea", d }));
  const ult = puntos[puntos.length - 1];
  if (ult) {
    const c = svg("circle", { class: "serie-punto", cx: X(ult.t), cy: Y(ult.v), r: 4 });
    c.append(svg("title", {}, `${fmt(ult.v, info.dec)} ${info.unidad} - ${hora(new Date(ult.t).toISOString())}`));
    g.append(c);
  }
}

/* ---------- umbrales ---------- */
function renderUmbrales() {
  const cuerpo = document.querySelector("#tabla-umbrales tbody");
  cuerpo.replaceChildren();
  const orden = [...estado.umbrales].sort((a, b) => a.sensor.localeCompare(b.sensor) || (a.device_id || "").localeCompare(b.device_id || ""));
  for (const u of orden) {
    const num = (valor) => el("input", { type: "number", step: "any", value: valor === null ? "" : valor });
    const txt = (valor) => el("input", { type: "text", class: "ancho", value: valor || "", placeholder: "actuador:valor" });
    const iMin = num(u.min_value), iMax = num(u.max_value), iHist = num(u.hysteresis), iEnf = num(u.cooldown_s);
    const iBaja = txt(u.action_low), iAlta = txt(u.action_high);
    const iAct = el("input", { type: "checkbox" });
    iAct.checked = u.active;
    const msg = el("span", { class: "mensaje" });
    const guardar = el("button", { type: "button", class: "boton boton-chico", text: "Guardar" });
    const nulo = (i) => (i.value.trim() === "" ? null : Number(i.value));
    guardar.addEventListener("click", async () => {
      const cuerpoPut = {
        device_id: u.device_id, sensor: u.sensor, min_value: nulo(iMin), max_value: nulo(iMax),
        hysteresis: nulo(iHist) ?? 0, action_low: iBaja.value.trim() || null, action_high: iAlta.value.trim() || null,
        cooldown_s: nulo(iEnf) ?? 0, active: iAct.checked,
      };
      guardar.disabled = true;
      msg.className = "mensaje"; msg.textContent = "Guardando…";
      try {
        const nuevo = await api(`/api/thresholds/${u.id}`, { method: "PUT", body: JSON.stringify(cuerpoPut) });
        Object.assign(u, nuevo);
        msg.className = "mensaje ok"; msg.textContent = "Guardado";
        renderTarjetas(); renderGrafico();
      } catch (e) {
        msg.className = "mensaje error"; msg.textContent = e.message;
      } finally {
        guardar.disabled = false;
      }
    });
    const borrar = el("button", {
      type: "button", class: "boton boton-peligro boton-chico", text: "Eliminar",
      onclick: async () => {
        if (!confirm(`¿Eliminar el umbral de ${u.sensor} (${u.device_id || "global"})?`)) return;
        try {
          await api(`/api/thresholds/${u.id}`, { method: "DELETE" });
          estado.umbrales = estado.umbrales.filter((x) => x.id !== u.id);
          renderUmbrales(); renderTarjetas(); renderGrafico();
        } catch (e) { msg.className = "mensaje error"; msg.textContent = e.message; }
      },
    });
    cuerpo.append(el("tr", {},
      el("td", { text: u.device_id || "Global" }), el("td", { text: SENSORES[u.sensor] ? SENSORES[u.sensor].nombre : u.sensor }),
      el("td", {}, iMin), el("td", {}, iMax), el("td", {}, iHist), el("td", {}, iBaja), el("td", {}, iAlta),
      el("td", {}, iEnf), el("td", {}, iAct), el("td", {}, guardar, " ", borrar, " ", msg)));
  }
}

/* ---------- comandos ---------- */
const nuevos = new Set();
function renderComandos() {
  const cuerpo = document.querySelector("#tabla-comandos tbody");
  cuerpo.replaceChildren(...estado.comandos.slice(0, MAX_COMANDOS).map((c) =>
    el("tr", { class: nuevos.has(c.id) ? "nuevo" : null },
      el("td", { text: hora(c.sent_at || c.created_at) }), el("td", { text: c.device_id }), el("td", { text: String(c.cmd_id) }),
      el("td", { text: c.actuator }), el("td", { text: c.value }),
      el("td", { text: c.origin === "RULE" ? "Regla" : "Manual" }), el("td", { text: String(c.attempts) }),
      el("td", {}, el("span", { class: `estado ${c.status}`, text: c.status, title: c.detail || null })))));
  nuevos.clear();
}
function upsertComando(c) {
  const i = estado.comandos.findIndex((x) => x.id === c.id);
  if (i >= 0) estado.comandos[i] = c;
  else { estado.comandos.unshift(c); nuevos.add(c.id); }
  renderComandos();
}

$("form-comando").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const msg = $("cmd-mensaje");
  const boton = ev.submitter;
  boton.disabled = true;
  msg.className = "mensaje"; msg.textContent = "Enviando…";
  try {
    const c = await api("/api/commands", {
      method: "POST",
      body: JSON.stringify({ device_id: $("cmd-nodo").value, actuator: $("cmd-actuador").value.trim(), value: $("cmd-valor").value.trim() }),
    });
    upsertComando(c);
    msg.className = "mensaje ok"; msg.textContent = `Comando ${c.cmd_id} creado para ${c.device_id}`;
  } catch (e) {
    msg.className = "mensaje error"; msg.textContent = e.message;
  } finally {
    boton.disabled = false;
  }
});

/* ---------- reporte ---------- */
function parametrosReporte(formato) {
  const p = new URLSearchParams();
  p.set("from", new Date($("rep-desde").value).toISOString());
  p.set("to", new Date($("rep-hasta").value).toISOString());
  if ($("rep-nodo").value) p.set("device_id", $("rep-nodo").value);
  if (formato) p.set("format", formato);
  return p.toString();
}
function actualizarEnlaceCsv() {
  if (!$("rep-desde").value || !$("rep-hasta").value) return;
  $("rep-csv").href = `/api/reports?${parametrosReporte("csv")}`;
}
async function cargarReporte() {
  actualizarEnlaceCsv();
  const cuerpo = document.querySelector("#tabla-reporte tbody");
  try {
    const r = await api(`/api/reports?${parametrosReporte("json")}`);
    cuerpo.replaceChildren(...r.readings.map((f) => {
      const dec = (SENSORES[f.sensor] || { dec: 2 }).dec;
      return el("tr", {},
        el("td", { text: f.device_id }), el("td", { text: SENSORES[f.sensor] ? SENSORES[f.sensor].nombre : f.sensor }),
        el("td", { class: "num", text: String(f.count) }), el("td", { class: "num", text: fmt(f.min, dec) }),
        el("td", { class: "num", text: fmt(f.max, dec) }), el("td", { class: "num", text: fmt(f.avg, dec) }),
        el("td", { class: "num", text: fmt(f.last, dec) }),
        el("td", { class: "num", text: f.pct_out_of_threshold === null ? "—" : `${fmt(f.pct_out_of_threshold, 1)} %` }));
    }));
    if (r.readings.length === 0) cuerpo.append(el("tr", {}, el("td", { colspan: "8", text: "Sin lecturas en el periodo." })));
    const porEstado = Object.entries(r.commands_by_status).map(([k, v]) => `${k}: ${v}`).join(" · ");
    $("rep-comandos").textContent = porEstado ? `Comandos del periodo - ${porEstado}` : "Sin comandos en el periodo.";
  } catch (e) {
    cuerpo.replaceChildren(el("tr", {}, el("td", { colspan: "8", class: "mensaje error", text: e.message })));
  }
}
$("form-reporte").addEventListener("submit", (ev) => { ev.preventDefault(); cargarReporte(); });
for (const id of ["rep-desde", "rep-hasta", "rep-nodo"]) $(id).addEventListener("change", actualizarEnlaceCsv);
$("sel-nodo").addEventListener("change", (ev) => { estado.nodoSel = ev.target.value; renderGrafico(); });

/* ---------- estado del sistema ---------- */
async function cargarSalud() {
  try {
    const h = await api("/api/health");
    $("ind-transporte").textContent = `Transporte: ${h.transport}${h.transport_active ? "" : " (inactivo)"}`;
    $("ind-bd").textContent = `BD: ${h.database}`;
  } catch (_) {
    $("ind-transporte").textContent = "Transporte: sin respuesta";
  }
}
function marcarWs(conectado) {
  const ind = $("ind-ws");
  ind.className = `pastilla ${conectado ? "pastilla-on" : "pastilla-off"}`;
  ind.querySelector("span").textContent = conectado ? "En vivo" : "Sin conexión";
}

/* ---------- datos en vivo ---------- */
function agregarPunto(dev, sensor, tMs, v) {
  const clave = `${dev}|${sensor}`;
  const serie = estado.series.get(clave) || [];
  serie.push({ t: tMs, v });
  serie.sort((a, b) => a.t - b.t);
  const corte = Date.now() - VENTANA_MS - 60000;
  while (serie.length && serie[0].t < corte) serie.shift();
  estado.series.set(clave, serie);
}

function alRecibir(evento) {
  const { type, data } = evento;
  if (type === "reading") {
    const d = estado.dispositivos.get(data.device_id);
    const t = Date.parse(data.ts);
    for (const r of data.readings) {
      agregarPunto(data.device_id, r.sensor, t, r.value);
      if (d && !data.out_of_order) {
        d.latest = d.latest || {};
        d.latest[r.sensor] = { value: r.value, unit: r.unit, ts: data.ts, out_of_order: false };
      }
    }
    renderTarjetas();
    if (data.device_id === estado.nodoSel) renderGrafico();
  } else if (type === "device") {
    const previo = estado.dispositivos.get(data.id);
    if (previo) Object.assign(previo, data); else { estado.dispositivos.set(data.id, { ...data, latest: {} }); renderSelectores(); }
    renderTarjetas();
  } else if (type === "command") {
    upsertComando(data);
  }
}

let reintento = 1000;
function conectarWs() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${proto}://${location.host}/ws/live`);
  ws.onopen = () => { reintento = 1000; marcarWs(true); };
  ws.onmessage = (m) => { try { alRecibir(JSON.parse(m.data)); } catch (e) { console.error(e); } };
  ws.onclose = () => {
    marcarWs(false);
    setTimeout(conectarWs, reintento);
    reintento = Math.min(reintento * 2, 10000);
  };
  ws.onerror = () => ws.close();
}

/* ---------- arranque ---------- */
async function cargaInicial() {
  const ahora = new Date();
  $("rep-hasta").value = aLocalInput(ahora);
  $("rep-desde").value = aLocalInput(new Date(ahora.getTime() - 24 * 3600 * 1000));
  await cargarSalud();
  try {
    const [dispositivos, umbrales, comandos] = await Promise.all([
      api("/api/devices"), api("/api/thresholds"), api("/api/commands?limit=50"),
    ]);
    estado.dispositivos = new Map(dispositivos.map((d) => [d.id, d]));
    estado.umbrales = umbrales;
    estado.comandos = comandos;
    renderSelectores();
    const desde = new Date(Date.now() - VENTANA_MS).toISOString();
    await Promise.all(dispositivos.map(async (d) => {
      const filas = await api(`/api/readings?device_id=${encodeURIComponent(d.id)}&since=${encodeURIComponent(desde)}&limit=3000`);
      for (const f of filas.filter((x) => !x.out_of_order)) agregarPunto(f.device_id, f.sensor, Date.parse(f.ts), f.value);
    }));
  } catch (e) {
    $("tarjetas").replaceChildren(el("p", { class: "mensaje error", text: `No se pudo cargar: ${e.message}` }));
  }
  renderTarjetas(); renderUmbrales(); renderComandos(); renderGrafico();
  cargarReporte();
  conectarWs();
  // El estado ONLINE/OFFLINE y la ventana del gráfico dependen del reloj.
  setInterval(() => { renderTarjetas(); renderGrafico(); }, 5000);
  setInterval(cargarSalud, 30000);
}
cargaInicial();
