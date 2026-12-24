"use strict";
// Panel de control del bot. Lee estado.json (público) y da órdenes a GitHub con la clave guardada solo en este dispositivo.
const REPO = "hotelguayra/botrio", API = `https://api.github.com/repos/${REPO}/`, LN = {ciudad: "Ciudad", boca: "Boca"};
const CREAR = "https://github.com/settings/personal-access-tokens/new?name=Control+del+bot&description=Panel+de+control+del+rio&expires_in=366&actions=write";
const $ = s => String(s ?? "").replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`), id = x => document.getElementById(x);
const n = (v, d = 1) => v == null ? "s/d" : v.toLocaleString("es-AR", {minimumFractionDigits: d, maximumFractionDigits: d});
const cm = v => v == null ? "s/d" : n(v * 100) + " cm", fd = s => s ? `${s.slice(8, 10)}/${s.slice(5, 7)}` : "", fh = s => `${fd(s)} ${s.slice(11, 16)}`;
const guardado = {get: k => { try { return localStorage[k] || null; } catch { return null; } }, set: (k, v) => { try { v == null ? delete localStorage[k] : localStorage[k] = v; return true; } catch { return false; } }};
const VAR = {pesos: "Le da más peso al pronóstico (GFS, ECMWF o ICON) que más acierta acá.", lluvia: "Compensa si los pronósticos exageran la lluvia o se quedan cortos.", rango: "Hace el rango más ancho o más angosto para que 8 de cada 10 alturas caigan adentro."};
let E = null, corridas = [], ocupado = null, subId = null;
const clave = () => guardado.get("control.clave");

function msj(t, seg = 6) { const m = id("msj"); m.textContent = t; m.hidden = false; clearTimeout(msj.t); if (seg) msj.t = setTimeout(() => m.hidden = true, seg * 1000); }
function preguntar(titulo, texto, si) {
  id("dt").textContent = titulo; id("dx").textContent = texto; id("dsi").textContent = si;
  const d = id("dlg"); d.returnValue = ""; d.showModal(); id("dno").focus();
  return new Promise(r => { d.onclose = () => r(d.returnValue == "si"); id("dsi").onclick = () => d.close("si"); id("dno").onclick = () => d.close(""); });
}
async function api(ruta, cuerpo) {
  const c = clave(), h = {Accept: "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"};
  if (c) h.Authorization = "Bearer " + c;
  const r = await fetch(API + ruta, {method: cuerpo ? "POST" : "GET", headers: h, body: cuerpo && JSON.stringify(cuerpo), cache: "no-store"});
  if (r.status == 401) throw Error("La clave venció o no es válida. Conectá de nuevo este dispositivo.");
  if (r.status == 403 || r.status == 404) throw Error(r.headers.get("x-ratelimit-remaining") == "0" ? "GitHub pide esperar un rato antes de seguir." : "La clave no tiene permiso. Al crearla, elegí el repositorio botrio y el permiso Actions: Read and write.");
  if (!r.ok) throw Error("GitHub respondió con un error (" + r.status + ").");
  return r.status == 204 ? null : r.json().catch(() => null);
}
const pausa = s => new Promise(r => setTimeout(r, s * 1000));

// Pide una corrida y la sigue hasta que termina
async function ordenar(flujo, inputs, espera, listo) {
  if (!clave()) { msj("Primero conectá este dispositivo."); id("dispositivo").scrollIntoView(); return false; }
  if (ocupado) { msj("Esperá a que termine lo anterior: " + ocupado); return false; }
  ocupado = espera; pintar(); msj(espera + "…", 0);
  const pedido = Array.from(crypto.getRandomValues(new Uint8Array(6)), x => x.toString(16).padStart(2, "0")).join("");
  try {
    await api(`actions/workflows/${flujo}/dispatches`, {ref: "main", inputs: {...inputs, pedido}});
    let r = null;
    for (let i = 0; i < 90; i++) {
      await pausa(i < 3 ? 5 : 8);
      r = (await api(`actions/workflows/${flujo}/runs?per_page=15`)).workflow_runs.find(x => (x.display_title || "").includes(`[${pedido}]`)) || r;
      if (r?.status == "completed") break;
    }
    if (r?.status != "completed") throw Error("Está tardando más de lo normal. Mirá el resultado más tarde.");
    if (r.conclusion == "cancelled") throw Error("Se cruzó con otra actualización y no se hizo. Probá de nuevo.");
    if (r.conclusion != "success") throw Error("No se pudo completar. El bot sigue funcionando como antes.");
    msj(listo, 10);
    return true;
  } catch (e) { msj(e instanceof TypeError ? "No hay conexión con GitHub." : e.message, 12); return false; }
  finally { ocupado = null; await cargar(); }
}
// Después de un cambio de modelo, el panel tarda una corrida más en mostrarlo
async function esperarInforme(antes) { for (let i = 0; i < 24 && E?.informe?.id == antes; i++) { await pausa(10); await cargar(); } }

const ACC = {
  actualizar: () => ordenar("panel.yml", {}, "Actualizando el panel, tarda unos 2 minutos", "Panel actualizado."),
  informe: async () => { const a = E.informe?.id; if (await ordenar("reentrenar.yml", {accion: "informar"}, "Comparando modelos, tarda unos 3 minutos", "Informe listo. Aparece acá en un par de minutos.")) await esperarInforme(a); },
  aplicar: async () => { const a = E.informe?.id;
    if (await preguntar("¿Usar el modelo nuevo?", "El bot repite la comparación con los datos de hoy y lo cambia solo si sigue conviniendo. El modelo actual queda guardado para poder volver atrás.", "Sí, usarlo")
      && await ordenar("reentrenar.yml", {accion: "aplicar"}, "Cambiando el modelo, tarda unos 3 minutos", "Listo. El resultado aparece acá en un par de minutos.")) await esperarInforme(a); },
  volver: async () => { const a = E.informe?.id;
    if (await preguntar("¿Volver al modelo anterior?", "Las predicciones siguientes se hacen con el modelo que se usaba antes. Se puede deshacer.", "Sí, volver")
      && await ordenar("reentrenar.yml", {accion: "volver"}, "Volviendo al modelo anterior", "Listo. Se ve acá en un par de minutos.")) await esperarInforme(a); },
  mejora: async b => { const k = b.dataset.k, apagar = b.getAttribute("aria-checked") == "true";
    if (apagar && !await preguntar("¿Apagar esta mejora?", "El bot la sigue probando y anotando, pero no la va a usar hasta que la vuelvas a prender.", "Apagar")) return;
    await ordenar("panel.yml", {orden: JSON.stringify({tipo: "mejora", clave: k, apagada: apagar})}, "Guardando el cambio, tarda unos 2 minutos", apagar ? "Mejora apagada." : "Mejora en automático."); },
  conectar: async () => { const v = id("clave").value.trim();
    if (!/^github_pat_\w{30,}$/.test(v)) return msj("Esa clave no es del tipo correcto. Tiene que empezar con github_pat_.");
    const vieja = clave();
    if (!guardado.set("control.clave", v)) return msj("Este navegador no deja guardar la clave. Probá sin modo incógnito.");
    try { await api("actions/workflows"); msj("Dispositivo conectado."); await cargar(); } catch (e) { guardado.set("control.clave", vieja); msj(e.message, 12); } },
  desconectar: async () => { if (await preguntar("¿Desconectar este dispositivo?", "Se borra la clave guardada acá. Para anularla del todo, borrala también en GitHub.", "Desconectar")) { guardado.set("control.clave", null); msj("Dispositivo desconectado."); pintar(); } },
  avisos: activarAvisos,
  probar: () => ordenar("panel.yml", {orden: JSON.stringify({tipo: "probar", id: subId})}, "Mandando una prueba, tarda unos 2 minutos", "Prueba enviada."),
  baja: async () => { if (await ordenar("panel.yml", {orden: JSON.stringify({tipo: "baja", id: subId})}, "Desactivando los avisos", "Avisos desactivados en este dispositivo.")) { const s = await suscripcion(); await s?.unsubscribe(); subId = null; pintar(); } },
};

// ---------------------------------------------------------------- notificaciones
const puedePush = () => "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
const suscripcion = async () => puedePush() ? (await navigator.serviceWorker.getRegistration("./"))?.pushManager.getSubscription() : null;
const huella = async u => Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(u))).slice(0, 8), x => x.toString(16).padStart(2, "0")).join("");
async function activarAvisos() {
  if (!clave()) return msj("Primero conectá este dispositivo.");
  let nueva = null;
  try {
    if (await Notification.requestPermission() != "granted") return msj("El navegador tiene bloqueadas las notificaciones de este sitio. Permitilas en su configuración.", 12);
    await navigator.serviceWorker.register("sw.js"); const reg = await navigator.serviceWorker.ready;
    const b = atob(E.clave_avisos.replace(/-/g, "+").replace(/_/g, "/")), k = Uint8Array.from(b, c => c.charCodeAt(0));
    nueva = await reg.pushManager.subscribe({userVisibleOnly: true, applicationServerKey: k});
  } catch (e) { return msj("Este navegador no pudo activar las notificaciones.", 10); }
  const s = nueva.toJSON(), ok = await ordenar("panel.yml", {orden: JSON.stringify({tipo: "suscribir", sub: {endpoint: s.endpoint, keys: s.keys}})}, "Activando los avisos, tarda unos 2 minutos", "Avisos activados. Tiene que llegarte una notificación.");
  if (ok) { guardado.set("control.avisos", "1"); subId = await huella(s.endpoint); } else await nueva.unsubscribe();
  pintar();
}

// ---------------------------------------------------------------- pantalla
const boton = (a, t, x = "") => `<button data-a="${a}" ${x} ${ocupado ? "disabled" : ""}>${t}</button>`;
function verEstado() {
  const i = E.informe, viejo = (Date.now() - new Date(E.generado + ":00-03:00")) / 6e4;
  const [c, t, x] = i?.recomienda ? ["--e2", "Hay un modelo mejor para aprobar", "Con los datos nuevos, este modelo acierta más que el que está en uso."]
    : viejo > 150 ? ["--e3", "El bot no se está actualizando", `La última vez fue el ${fh(E.generado)}. Probá con "Actualizar ahora".`]
    : ["--e0", "No tenés que hacer nada", "El bot aprende solo. Acá te avisa cuando necesite tu aprobación."];
  return `<div class="card estado" style="--c:var(${c})"><h1>${t}</h1><p>${x}</p><p class="sub">Actualizado el ${fh(E.generado)}</p><div class="acc">${i?.recomienda ? boton("aplicar", "Aprobar el modelo nuevo", 'class="pri"') : ""}${boton("actualizar", "Actualizar ahora")}</div></div>`;
}
function verModelo() {
  const i = E.informe, f = [["todos", "Todos los días"], ["altos", "Río alto"], ["archivo_alto", "Río alto, con pronósticos reales"]];
  const prox = new Date(E.generado + ":00"); if (prox.getDate() >= 3) prox.setMonth(prox.getMonth() + 1, 3); else prox.setDate(3);
  const cand = i?.candidato && i.recomienda;
  return `<div class="card"><h2>Modelo</h2><p>En uso: aprendió con datos hasta el <b>${fd(E.modelo.hasta)}/${E.modelo.hasta.slice(0, 4)}</b>.</p>
  ${i ? `<p class="sub">${{aplicar: "Modelo cambiado", volver: "Se volvió al modelo anterior"}[i.accion] || "Último informe"}: ${fh(i.fecha)}. Próximo informe: ${prox.getDate()}/${prox.getMonth() + 1}.</p>
  ${i.en_uso ? `<table><thead><tr><th>Error medio</th><th>Ciudad</th><th>Boca</th></tr></thead><tbody>${f.map(([k, t]) => `<tr><td>${t}</td>${["ciudad", "boca"].map(l => `<td>${cm(i.en_uso[l][k])}${cand ? `<br><b>${cm(i.candidato[l][k])}</b>` : ""}</td>`).join("")}</tr>`).join("")}</tbody></table>
  <p class="sub">${cand ? "En negrita, el modelo nuevo. " : ""}Promedio de 1 a 7 días antes, probado en años que el modelo no vio.</p>` : ""}` : `<p class="sub">Todavía no hay un informe para mostrar.</p>`}
  <div class="acc">${boton("informe", "Pedir un informe ahora")}${E.anterior ? boton("volver", "Volver al modelo anterior") : ""}</div><p class="sub">Conviene pedir uno cuando termina una crecida. Pedirlo no cambia nada.</p></div>`;
}
function verMejoras() {
  const P = E.diario?.pruebas || [], meta = E.diario?.meta || 30;
  return `<div class="card"><h2>Mejoras que está probando</h2><p class="sub">En automático, cada una se empieza a usar sola con ${meta} días comparados, si acierta más. Si deja de acertar, se apaga sola.</p>
  <ul class="lista">${P.map(p => { const off = E.apagadas.includes(p.clave), v = q => p.clave == "rango" ? n(q * 100, 0) + "% adentro" : cm(q);
    return `<li><div class="fila"><div><b>${$(p.nombre)}</b><div class="sub">${VAR[p.clave] || ""}</div></div><button class="sw" role="switch" aria-checked="${!off}" aria-label="${$(p.nombre)}: automático" data-a="mejora" data-k="${$(p.clave)}" ${ocupado ? "disabled" : ""}></button></div>
    ${Object.entries(p.lugares).map(([l, q]) => `<div class="bar" role="img" aria-label="${LN[l]}: ${q.dias} de ${meta} días"><i style="width:${Math.min(100, q.dias / meta * 100)}%"></i></div><div class="fila sub"><span>${LN[l]}: ${q.dias} de ${meta} días</span><span class="pill ${q.activa && !off ? "" : "gris"}" style="--c:var(--e0)">${off ? "Apagada" : q.activa ? "En uso" : "En prueba"}</span></div>${q.dias ? `<div class="sub">${v(q.antes)} sin la mejora, ${v(q.con)} con ella</div>` : ""}`).join("")}</li>`; }).join("") || "<li>Sin datos por ahora.</li>"}</ul></div>`;
}
function verAciertos() {
  const A = E.aciertos; if (!A) return "";
  const cel = l => { const c = A.lugares[l].corto, g = A.lugares[l].largo, N = (c?.n || 0) + (g?.n || 0), D = (c?.dentro || 0) + (g?.dentro || 0);
    return `<div><span class="sub">${LN[l]}</span><br><strong>${c ? n(c.error * 100, 0) + " cm" : "s/d"}</strong><div class="sub">error medio, 1 a 3 días antes</div><div class="sub">${N ? `${D} de ${N} dentro del rango` : "sin casos"}</div></div>`; };
  return `<div class="card"><h2>¿Se puede confiar?</h2><p>${A.dias < 21 ? `Todavía no se sabe: lleva <b>${A.dias} de 21</b> días comparados.` : `Lleva <b>${A.dias}</b> días comparados.`}</p><div class="bar"><i style="width:${Math.min(100, A.dias / 21 * 100)}%"></i></div><div class="nums">${cel("ciudad")}${cel("boca")}</div><p style="margin-top:10px"><a href="./#aciertos">Ver los aciertos en detalle</a></p></div>`;
}
function verDiario() {
  const F = E.diario?.filas || [], li = x => `<li><b>${fd(x.fecha)}</b> <span class="sub">medido: ${Object.entries(x.medido).map(([l, v]) => `${LN[l]} ${n(v[0], 2)} m`).join(", ")}</span>${x.frases.map(t => `<div>${$(t)}</div>`).join("")}</li>`;
  return `<div class="card"><h2>Qué aprendió</h2><ul class="lista">${F.slice(0, 2).map(li).join("") || "<li>Todavía no hay días terminados.</li>"}</ul>${F.length > 2 ? `<details><summary>Días anteriores</summary><ul class="lista">${F.slice(2).map(li).join("")}</ul></details>` : ""}</div>`;
}
function verAvisos() {
  const A = E.avisos || [], li = a => `<li><span class="sub">${fh(a.t)}</span><div>${$(a.texto)}</div></li>`;
  return `<div class="card"><h2>Avisos</h2><ul class="lista">${A.slice(0, 4).map(li).join("") || "<li>Sin avisos por ahora.</li>"}</ul>${A.length > 4 ? `<details><summary>Anteriores</summary><ul class="lista">${A.slice(4).map(li).join("")}</ul></details>` : ""}</div>`;
}
function verDispositivo() {
  const c = clave(), ios = /iPhone|iPad/.test(navigator.userAgent), app = matchMedia("(display-mode: standalone)").matches || navigator.standalone;
  const av = !E.avisos_listos ? `<p class="sub">Falta un paso en GitHub para poder mandar notificaciones.</p>`
    : ios && !app ? `<p>En iPhone, primero agregá el panel a la pantalla de inicio (Compartir > Agregar a inicio), abrilo desde ese ícono y conectalo ahí.</p>`
    : !puedePush() ? `<p class="sub">Este navegador no admite notificaciones.</p>`
    : subId ? `<p>Activadas en este dispositivo.</p><div class="acc">${boton("probar", "Mandar una prueba")}${boton("baja", "Desactivar")}</div>`
    : c ? `<div class="acc">${boton("avisos", "Activar notificaciones", 'class="pri"')}</div>` : `<p class="sub">Se activan después de conectar el dispositivo.</p>`;
  return `<div class="card" id="dispositivo"><h2>Este dispositivo</h2>${c ? `<p><span class="pill" style="--c:var(--e0)">Conectado</span></p><p class="sub">Los botones funcionan solo donde cargaste la clave.</p>`
    : `<p>Cualquiera puede ver esta página, pero solo vos podés manejar el bot. Se conecta una vez por dispositivo:</p><ol><li><a href="${CREAR}" target="_blank" rel="noopener">Crear la clave en GitHub</a> con la cuenta hotelguayra.</li><li>En "Repository access" elegí <b>Only select repositories</b> y marcá <b>botrio</b>.</li><li>Tocá <b>Generate token</b>, copiala y pegala acá. No la compartas con nadie, tampoco por chat.</li></ol><label for="clave">Clave</label><input id="clave" type="password" autocomplete="off" spellcheck="false" placeholder="github_pat_…"><div class="acc">${boton("conectar", "Conectar", 'class="pri"')}</div><p class="sub">Queda guardada solo en este dispositivo y sirve un año. Solo permite pedirle tareas a este bot.</p>`}
  <h2 style="margin-top:18px">Notificaciones</h2><p class="sub">Avisan cuando hay un modelo para aprobar o el bot empieza a usar una mejora. No son alertas de crecida.</p>${av}${c ? `<details><summary>Desconectar este dispositivo</summary><div class="acc">${boton("desconectar", "Desconectar")}</div></details>` : ""}</div>`;
}
function verBot() {
  const mal = Object.values(E.fuentes).filter(f => f.estado != "ok" && !f.estado.startsWith("reemplazo"));
  const est = r => r.status != "completed" ? "En curso" : {success: "Bien", cancelled: "Cancelada"}[r.conclusion] || "Falló";
  return `<div class="card"><h2>Funcionamiento</h2><p>${mal.length ? `Fuentes con problemas: ${mal.map(f => $(f.nombre.split(":")[0])).join(", ")}.` : "Todas las fuentes responden."}</p>${corridas.length ? `<details><summary>Últimas corridas</summary><ul class="lista">${corridas.map(r => `<li class="fila"><span>${r.path?.includes("reentrenar") ? "Informe del modelo" : "Panel"}<span class="sub"> ${new Date(r.created_at).toLocaleString("es-AR", {day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit"})}</span></span><span class="sub">${est(r)}</span></li>`).join("")}</ul></details>` : ""}</div>`;
}
function pintar() {
  if (!E) return;
  const v = id("clave")?.value, ab = [...document.querySelectorAll("details[open]>summary")].map(x => x.textContent);
  id("m").innerHTML = verEstado() + `<div class="cols${clave() ? "" : " nc"}"><div class="col">${verMejoras()}${verModelo()}${verDiario()}</div><div class="col">${clave() ? verAvisos() + verAciertos() + verDispositivo() : verDispositivo() + verAvisos() + verAciertos()}${verBot()}</div></div>`;
  if (v && id("clave")) id("clave").value = v;
  document.querySelectorAll("details>summary").forEach(x => { if (ab.includes(x.textContent)) x.parentNode.open = true; });
}
async function cargar() {
  try {
    const r = await fetch("estado.json?t=" + Date.now(), {cache: "no-store"}); if (!r.ok) throw 0;
    E = await r.json();
  } catch { if (!E) id("m").innerHTML = '<div class="card"><h1>No se pudo cargar</h1><p>Revisá la conexión y volvé a abrir esta página.</p></div>'; return; }
  try { corridas = (await api("actions/runs?per_page=6")).workflow_runs; } catch {}
  pintar();
}
document.addEventListener("click", e => { const b = e.target.closest("button[data-a]"); if (b && !b.disabled) ACC[b.dataset.a](b); });
document.addEventListener("keydown", e => { if (e.key == "Enter" && e.target.id == "clave") ACC.conectar(); });
if (top !== self) document.body.textContent = "";      // no se puede usar metido dentro de otra página
else {
  (async () => { try { const s = await suscripcion(); if (s && guardado.get("control.avisos")) subId = await huella(s.endpoint); } catch {} await cargar(); })();
  setInterval(() => { if (!ocupado && !document.hidden && !id("dlg").open && document.activeElement?.id != "clave") cargar(); }, 3e5);
}
