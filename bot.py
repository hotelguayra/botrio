"""Bot de vigilancia de crecidas: Gualeguaychú y Boca del Gualeguaychú.
Uso:  python bot.py                actualiza datos, predicción, panel.html y avisos
      python bot.py --sin-avisos   igual, sin mandar Telegram
Solo usa la biblioteca estándar de Python."""
import html, json, math, os, re, shutil, sqlite3, subprocess, sys, tempfile, time
import unicodedata, urllib.parse, urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone, date
from pathlib import Path

BASE = Path(__file__).resolve().parent
DATOS = BASE / "datos"
CACHE = DATOS / "cache"
import aprender
import control
import diario
from modelo import tiempos

TZ = timezone(timedelta(hours=-3))
CFG = json.loads((BASE / "config.json").read_text(encoding="utf8"))
NIVELES = ["verde", "amarillo", "naranja", "rojo"]
EMOJI = {"verde": "🟢", "amarillo": "🟡", "naranja": "🟠", "rojo": "🔴", "sin datos": "⚪"}
PUERTOS = {"CONCORDIA": ("concordia", 700), "CONCEPCION DEL URUGUAY": ("concepcion", 720),
           "GUALEGUAYCHU": ("ciudad", 740), "BOCA GUALEGUAYCHU": ("boca", 750)}
MODELOS = {"gfs_seamless": "GFS", "ecmwf_ifs025": "ECMWF", "icon_seamless": "ICON"}
# Mismos puntos con los que se entrenó el modelo
PUNTOS_LLUVIA = [(-32.05, -58.5), (-32.4, -58.75), (-32.75, -58.8), (-33.0, -58.6)]
PUNTOS_VIENTO = [(-33.07, -58.42), (-34.7, -57.75)]         # Boca, Río de la Plata
# El segundo va sobre el agua (celda "nearest"), como el viento del entrenamiento: en -57.9 los pronósticos caen en tierra y dan la mitad
ESTACIONES = [  # nombre en la red de Hidráulica, nombre a mostrar, lat, lon
 ("Arroyo Barú", "Arroyo Barú", -31.867, -58.444), ("Pueblo Cazes - Destacamento", "Pueblo Cazes", -32.005, -58.491),
 ("Santa Anita - Comisaría", "Santa Anita", -32.183, -58.783), ("Villa Mantero - Comisaría", "Villa Mantero", -32.267, -58.750),
 ("Villa Elisa - Comisaría", "Villa Elisa", -32.163, -58.402), ("1° de Mayo - Comisaría", "Primero de Mayo", -32.261, -58.421),
 ("Pronunciamiento - Comisaría", "Pronunciamiento", -32.350, -58.433), ("Estación Herrera - Comisaría", "Herrera", -32.467, -58.633),
 ("Basavilbaso - Comisaría", "Basavilbaso", -32.367, -58.867), ("Escriña - Destacamento", "Escriña", -32.583, -58.900),
 ("Aldea San Antonio (Scheffer)", "Aldea San Antonio", -32.633, -58.700), ("Pastor Britos", "Pastor Britos", -32.756, -58.894),
 ("Faustino M. Parera - Destacamento", "Parera", -32.800, -58.883), ("Gral. Almada - Comisaría", "General Almada", -32.837, -58.805),
 ("Rincón del Gato - Comisaría", "Rincón del Gato", -32.867, -58.567), ("Irazusta - Subcomisaría", "Irazusta", -32.933, -58.950),
 ("Pehuajó Sur - Subcomisaría", "Pehuajó Sur", -33.067, -58.867), ("Gchú - Ciudad - Municipalidad", "Gualeguaychú", -33.008, -58.511)]
URL_PNA = "https://contenidosweb.prefecturanaval.gob.ar/alturas/"
URL_MUNI = "https://gualeguaychu.gov.ar/alturadelrio"
URL_DGH = "https://www.hidraulica.gob.ar/redPluviometrica.php"
URL_METAR = "https://aviationweather.gov/api/data/metar?ids={}&format=json&hours=30"
URL_SG = "https://www.saltogrande.org/datos_horarios.php"
URL_COM = "https://www.saltogrande.org/docs/hidrologia/Comunicado.pdf"
URL_SMN = "https://ssl.smn.gob.ar/CAP/AR.php"
URL_INA = "https://alerta.ina.gob.ar/a5/diario/pdf/reporte_diario_{}.pdf"


# ---------------------------------------------------------------- utilidades
def ahora():
    return datetime.now(TZ).replace(tzinfo=None)


def bajar(url, post=None, binario=False, intentos=3, espera=60):
    cuerpo = urllib.parse.urlencode(post).encode() if post else None
    for n in range(intentos):
        try:
            r = urllib.request.Request(url, data=cuerpo, headers={"User-Agent": "Mozilla/5.0 (panel-rio)"})
            with urllib.request.urlopen(r, timeout=espera) as f:
                b = f.read()
            return b if binario else b.decode("utf8", "replace")
        except Exception:
            if n == intentos - 1:
                raise
            time.sleep(4 * (n + 1))


def texto(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]*>", " ", s))).strip()


def numero(s):
    return float(s.replace(".", "").replace(",", "."))


def coma(s):
    return re.sub(r"(\d)\.(\d)", r"\1,\2", s)


def dia(d):
    return d.isoformat()


# ---------------------------------------------------------------- fuentes
def leer_prefectura():
    """Alturas actuales (portada) + historial reciente de cada puerto."""
    pag = bajar(URL_PNA, intentos=2, espera=20)
    meses = dict(ENE=1, JAN=1, FEB=2, MAR=3, ABR=4, APR=4, MAY=5, JUN=6, JUL=7, AGO=8, AUG=8,
                 SEP=9, SET=9, OCT=10, NOV=11, DIC=12, DEC=12)
    sal = {}
    for fila in re.findall(r"<tr[^>]*>(.*?)</tr>", pag, re.S):
        m = re.search(r'data-label="Puerto:">(.*?)</th>', fila, re.S)
        if not m or texto(m.group(1)) not in PUERTOS:
            continue
        clave, num = PUERTOS[texto(m.group(1))]
        c = {texto(k).rstrip(":"): texto(v) for k, v in re.findall(r'<td data-label="([^"]+)"[^>]*>(.*?)</td>', fila, re.S)}
        f = re.match(r"(\d\d)/(\w{3})/(\d\d) - (\d\d)(\d\d)", c["Fecha Hora"])
        t = datetime(2000 + int(f[3]), meses[f[2].upper()], int(f[1]), int(f[4]), int(f[5]))
        h = texto(bajar(f"{URL_PNA}?page=historico&tiempo=7&id={num}"))
        obs = {a + "T" + b: float(v) for a, b, v in re.findall(r"(\d{4}-\d\d-\d\d) (\d\d:\d\d) (-?[\d.]+) Mts", h)}
        obs[t.strftime("%Y-%m-%dT%H:%M")] = float(c["Ultimo Registro"])
        sal[clave] = {"alerta": float(c["Alerta"]), "evacuacion": float(c["Evacuación"]),
                      "obs": sorted(obs.items())}
    if set(sal) != {v[0] for v in PUERTOS.values()}:
        raise ValueError("Prefectura: faltan puertos en la tabla")
    return sal


# Niveles de alerta y evacuación de Prefectura al 22/12/2026, para cuando no se la puede consultar
NIVELES_PNA = {"concordia": (11.0, 12.5), "concepcion": (5.3, 6.3), "ciudad": (3.5, 3.8), "boca": (2.9, 3.1)}
SERIES_INA = {"concordia": 79, "concepcion": 81, "boca": 84}


URL_NIV = "https://www.saltogrande.org/docs/hidrologia/CaudalesNiveles.pdf"
SERIE_AUTO = 32926                                   # medidor automático de Concepción (INA): a 12 cm o menos de Prefectura


def niveles_salto_grande():
    """Alturas de las 7 h de los últimos 4 días en el reporte diario de Salto Grande, que sale también los feriados."""
    t = texto_pdf(bajar(URL_NIV, binario=True), "-raw")
    m = re.search(r"Niveles Hora 07:00 \(m\)\s+((?:\d\d/\d\d/\d{4}\s+){4})(.*)", t, re.S)
    if not m:
        raise ValueError("Salto Grande: reporte de niveles con otro formato")
    fechas, sal = [datetime.strptime(f, "%d/%m/%Y").strftime("%Y-%m-%dT07:00") for f in m[1].split()], {}
    for k, nombre in (("concordia", "Concordia"), ("stome", r"Santo Tom\S+"), ("libres", "Paso de los Libres")):
        v = re.search(rf"^{nombre}((?: -?\d+\.\d+){{4}})\s*$", m[2], re.M)
        if v:                                        # con menos de 4 valores no se sabe de qué día es cada uno
            sal[k] = {f: float(x) for f, x in zip(fechas, v[1].split()) if -1 < float(x) < 30}
    return sal


def concepcion_automatica():
    hoy = ahora().date()
    q = urllib.parse.urlencode(dict(timestart=dia(hoy - timedelta(days=7)), timeend=dia(hoy + timedelta(days=1))))
    filas = json.loads(bajar(f"https://alerta.ina.gob.ar/a5/obs/puntual/series/{SERIE_AUTO}/observaciones?{q}"))
    return {"concepcion": {datetime.fromisoformat(f["timestart"].replace("Z", "+00:00")).astimezone(TZ).strftime("%Y-%m-%dT%H:%M"):
                           float(f["valor"]) for f in filas if f.get("valor") is not None and -1 < float(f["valor"]) < 20}}


def leer_concepcion_hora():
    """Medidor automático de Concepción, hora por hora. Para el gráfico, sin mezclarlo con Prefectura. No cambia lo que
    usa la predicción: Prefectura (vía INA) y, después de su última lectura, este medidor (sumar_nuevas)."""
    obs = filtrar_saltos("concepcion", sorted(concepcion_automatica()["concepcion"].items()))[0]
    if not obs:
        raise ValueError("INA: medidor automático de Concepción sin lecturas")
    return obs


def sumar_nuevas(sal):
    """El INA copia a Prefectura una vez por día y se frena en los feriados: agrega las lecturas posteriores a la última suya."""
    extra, propias = {}, {}
    for nombre, f in (("INA, medidor automático", concepcion_automatica), ("Salto Grande", niveles_salto_grande),
                      ("Prefectura Naval", lambda: json.loads((BASE / "lecturas_prefectura.json").read_text(encoding="utf8")))):
        try:
            for k, obs in f().items():
                extra.setdefault(k, {}).update({t: (v, nombre) for t, v in obs.items()})
                propias[k, nombre] = sorted(obs.items())
        except Exception as e:                       # que falte una no tapa a las otras
            print(f"[alturas: {nombre}] {type(e).__name__}: {e}", file=sys.stderr)
    for k in sal.keys() & extra.keys():
        ult = max((t for t, _ in sal[k]["obs"]), default="")
        for t, (v, nombre) in sorted(extra[k].items()):
            if ult < t <= ahora().isoformat():
                sal[k]["obs"].append((t, v))
                sal[k]["fuente"] = nombre
        if sal[k].get("fuente"):                     # para el cambio en 24 y 48 h del panel: todo del mismo medidor. No entra en la predicción
            sal[k]["mismo_medidor"] = propias[k, sal[k]["fuente"]]


def leer_alturas_ina():
    """Reemplazo de Prefectura, que no responde fuera de Argentina (p. ej. desde GitHub): una lectura por día del INA.
    El INA no tiene la ciudad al día: esa altura la aporta la Municipalidad en recolectar()."""
    hoy = ahora().date()
    sal = {k: {"alerta": a, "evacuacion": e, "obs": []} for k, (a, e) in NIVELES_PNA.items()}
    for k, n in SERIES_INA.items():
        q = urllib.parse.urlencode(dict(timestart=dia(hoy - timedelta(days=35)), timeend=dia(hoy + timedelta(days=1))))
        filas = json.loads(bajar(f"https://alerta.ina.gob.ar/a5/obs/puntual/series/{n}/observaciones?{q}"))
        obs = {}
        for f in filas:
            if f.get("valor") is not None and -1 < float(f["valor"]) < 20:
                t = datetime.fromisoformat(f["timestart"].replace("Z", "+00:00")).astimezone(TZ)
                obs[t.strftime("%Y-%m-%dT%H:%M")] = float(f["valor"])
        sal[k]["obs"] = sorted(obs.items())
    sumar_nuevas(sal)
    for k in ("concordia", "concepcion"):            # la Boca la cubre la Municipalidad
        if not sal[k]["obs"] or ahora() - datetime.fromisoformat(sal[k]["obs"][-1][0]) > timedelta(hours=72):
            raise ValueError(f"INA: sin alturas recientes de {k}")
    return sal


PUERTOS_ARRIBA = {"stome": ("Santo Tomé", 68, 11.5), "libres": ("Paso de los Libres", 72, 7.5), "caseros": ("Monte Caseros", 74, 7.5)}


def leer_rio_arriba():
    """Puertos del Uruguay aguas arriba de Salto Grande (INA, una lectura por día): muestran el agua que viene."""
    hoy, sal = ahora().date(), {}
    q = urllib.parse.urlencode(dict(timestart=dia(hoy - timedelta(days=15)), timeend=dia(hoy + timedelta(days=1))))
    for k, (nombre, n, alerta) in PUERTOS_ARRIBA.items():
        filas = json.loads(bajar(f"https://alerta.ina.gob.ar/a5/obs/puntual/series/{n}/observaciones?{q}"))
        obs = {datetime.fromisoformat(f["timestart"].replace("Z", "+00:00")).astimezone(TZ).strftime("%Y-%m-%dT%H:%M"):
               float(f["valor"]) for f in filas if f.get("valor") is not None and -1 < float(f["valor"]) < 30}
        if obs:
            sal[k] = {"nombre": nombre, "alerta": alerta, "obs": sorted(obs.items())}
    if "libres" not in sal:
        raise ValueError("INA: sin alturas de Paso de los Libres")
    sumar_nuevas(sal)
    return sal


# El propio Gualeguaychú aguas arriba, de norte a sur. La Ruta 14 solo se muestra: tiene poca historia y con errores.
MEDIDORES = {"rn130": ("Ruta 130", 36959), "rp39": ("Ruta 39", 36960), "rn14": ("Ruta 14", 43102)}


def leer_medidores():
    """Altura medida del río Gualeguaychú antes de la ciudad (INA, estaciones automáticas)."""
    hoy, sal = ahora().date(), {}
    q = urllib.parse.urlencode(dict(timestart=dia(hoy - timedelta(days=15)), timeend=dia(hoy + timedelta(days=1))))
    for k, (nombre, n) in MEDIDORES.items():
        try:
            filas = json.loads(bajar(f"https://alerta.ina.gob.ar/a5/obs/puntual/series/{n}/observaciones?{q}"))
        except Exception as e:                       # que falte uno no tapa a los otros
            print(f"[medidores {k}] {type(e).__name__}: {e}", file=sys.stderr)
            continue
        obs = {datetime.fromisoformat(f["timestart"].replace("Z", "+00:00")).astimezone(TZ).strftime("%Y-%m-%dT%H:%M"):
               float(f["valor"]) for f in filas if f.get("valor") is not None and -1 < float(f["valor"]) < 12}
        if obs:
            sal[k] = {"nombre": nombre, "obs": sorted(obs.items())}
    if not sal:
        raise ValueError("INA: sin medidores del Gualeguaychú")
    return sal


def alturas_guardadas():
    """Último recurso si no responden ni Prefectura ni el INA: las lecturas del historial, si tienen menos de 48 h."""
    con = sqlite3.connect(DATOS / "historial.sqlite")
    try:
        desde = dia(ahora().date() - timedelta(days=35))
        sal = {k: {"alerta": a, "evacuacion": e, "obs": con.execute(
            "select t, v from alturas where lugar=? and t>=? order by t", (k, desde)).fetchall()}
            for k, (a, e) in NIVELES_PNA.items()}
    finally:
        con.close()
    for k in SERIES_INA:
        if not sal[k]["obs"] or ahora() - datetime.fromisoformat(sal[k]["obs"][-1][0]) > timedelta(hours=48):
            raise ValueError(f"historial: sin alturas recientes de {k}")
    return sal


def leer_municipio():
    """Alturas horarias de los últimos 3 días en Puerto Local (ciudad) y Puerto Boca, de la Municipalidad."""
    pag = bajar(URL_MUNI)
    sal = {}
    for clave, n in (("ciudad", "Local"), ("boca", "Boca")):
        g = lambda v: json.loads(re.search(rf"var {v}{n}\s*=\s*(\[.*?\]);", pag, re.S).group(1))
        ts, vs = g("timestampsPuerto"), g("dataPuerto")
        if not ts or len(ts) != len(vs):
            raise ValueError(f"Municipalidad: serie de {clave} incompleta")
        sal[clave] = [(datetime.fromtimestamp(t, TZ).strftime("%Y-%m-%dT%H:%M"), float(v))
                      for t, v in zip(ts, vs) if v is not None and -1 < float(v) < 15]
    return sal


def lluvia_dia(f, **kw):
    """Lluvia de las 24 h hasta las 9 del día f en cada estación. None = S/D."""
    p = bajar(URL_DGH, {"selectedFecha": f}, **kw)
    if not re.search(r'value="%s"\s+selected' % f, p):
        raise ValueError(f"Hidráulica: no devolvió el día {f}")
    d = {}
    for fila in re.findall(r"<tr[^>]*>(.*?)</tr>", p, re.S):
        c = [texto(x) for x in re.findall(r"<td[^>]*>(.*?)</td>", fila, re.S)]
        if len(c) >= 2:
            m = re.match(r"([\d.,]+) ?mm", c[1])
            d[c[0]] = float(m[1].replace(",", ".")) if m else None
    return {e[0]: d.get(e[0]) for e in ESTACIONES}


def leer_lluvia_obs():
    """Lluvia diaria medida (9 a 9 h). None = S/D, distinto de 0."""
    pag = bajar(URL_DGH)
    fechas = re.findall(r'<option value="(\d{4}-\d\d-\d\d)"', pag)[:7]
    if not fechas:
        raise ValueError("Hidráulica: no se encontraron fechas")
    sal = {f: lluvia_dia(f) for f in fechas}
    if all(v is None for d in sal.values() for v in d.values()):
        raise ValueError("Hidráulica: ninguna estación con datos")
    return sal


def open_meteo(puntos, variables, pasados, celda="land"):
    q = dict(latitude=",".join(str(p[0]) for p in puntos), longitude=",".join(str(p[1]) for p in puntos),
             hourly=",".join(variables), models=",".join(MODELOS), forecast_days=10, past_days=pasados, cell_selection=celda,
             timezone="America/Argentina/Buenos_Aires")
    r = json.loads(bajar("https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode(q, safe=",/")))
    return [x["hourly"] for x in (r if isinstance(r, list) else [r])]


def por_dia(h, var, modelo, f):
    """Agrupa una serie horaria por día; None si el día está incompleto."""
    g = defaultdict(list)
    for t, v in zip(h["time"], h[f"{var}_{modelo}"]):
        g[t[:10]].append(v)
    return {d: f(v) if len(v) == 24 and None not in v else None for d, v in g.items()}


def leer_pronostico():
    suma = lambda v: round(sum(max(0, x) for x in v), 1)
    ll = open_meteo(PUNTOS_LLUVIA, ["precipitation"], 10)
    vi = [open_meteo([p], ["wind_speed_10m", "wind_direction_10m", "wind_gusts_10m", "pressure_msl"], 3, c)[0]
          for p, c in zip(PUNTOS_VIENTO, ("land", "nearest"))]
    es = open_meteo([e[2:] for e in ESTACIONES], ["precipitation"], 0)
    sal = {"cuenca": {}, "viento": {}, "estaciones": {}}
    for m in MODELOS:
        ds = [por_dia(h, "precipitation", m, suma) for h in ll]
        sal["cuenca"][m] = {d: None if any(x.get(d) is None for x in ds) else round(sum(x[d] for x in ds) / len(ds), 1)
                            for d in ds[0]}
        sal["viento"][m] = [{k: h[f"{v}_{m}"] for k, v in (("vel", "wind_speed_10m"), ("dir", "wind_direction_10m"),
                                                          ("raf", "wind_gusts_10m"), ("pres", "pressure_msl"))} for h in vi]
        for e, h in zip(ESTACIONES, es):
            sal["estaciones"].setdefault(e[1], {})[m] = h[f"precipitation_{m}"]
    sal["horas_viento"] = vi[0]["time"]
    sal["horas_est"] = es[0]["time"]
    return sal


def leer_viento_obs(aeropuerto="SAAG"):
    """Viento medido en un aeropuerto (SAAG: Gualeguaychú), en km/h. De noche no siempre informa."""
    sal = {}
    for x in json.loads(bajar(URL_METAR.format(aeropuerto))):
        v, d, r = x.get("wspd"), x.get("wdir"), x.get("wgst")
        if not isinstance(v, (int, float)) or not 0 <= v < 120:
            continue
        t = datetime.fromisoformat(x["reportTime"].replace("Z", "+00:00")).astimezone(TZ).strftime("%Y-%m-%dT%H:%M")
        sal[t] = {"t": t, "vel": round(v * 1.852, 1), "raf": round(r * 1.852, 1) if isinstance(r, (int, float)) else None,
                  "dir": d if isinstance(d, (int, float)) else None}       # "VRB": dirección variable
    if not sal:
        raise ValueError("sin viento medido")
    return [sal[t] for t in sorted(sal)]


def leer_viento_plata():
    """Viento medido en Montevideo (Carrasco), sobre el Río de la Plata. Solo se muestra: no entra en la predicción."""
    return leer_viento_obs("SUMU")


def leer_glofas():
    v = ["river_discharge", "river_discharge_median", "river_discharge_p25", "river_discharge_p75"]
    d = json.loads(bajar("https://flood-api.open-meteo.com/v1/flood?latitude=-33.01&longitude=-58.52&daily="
                         + ",".join(v) + "&past_days=10&forecast_days=12"))["daily"]
    sal = {n: dict(zip(d["time"], d[k])) for n, k in zip(("control", "mediana", "p25", "p75"), v)}
    if sum(x is not None for x in sal["mediana"].values()) < 15:
        raise ValueError("GloFAS incompleto")
    return sal


def leer_salto_grande():
    t = texto(bajar(URL_SG))
    f = re.search(r"Fecha: (\d\d/\d\d/\d{4}) Hora: (\d\d:\d\d)", t)
    g = lambda p: numero(re.search(p, t)[1])
    r = {"fecha": f"{f[1]} {f[2]}", "turbinado": g(r"Caudal Turbinado ([\d.,]+)"),
         "vertido": g(r"Caudal Vertido ([\d.,]+)"), "cota": g(r"Cota del Embalse \(Promedio\) ([\d.,]+)")}
    r["total"] = r["turbinado"] + r["vertido"]
    return r


def texto_pdf(b, modo="-layout"):
    exe = shutil.which("pdftotext") or r"C:\Program Files\Git\mingw64\bin\pdftotext.exe"
    if not os.path.exists(exe):
        return ""
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "r.pdf"
        p.write_bytes(b)
        return subprocess.run([exe, modo, "-enc", "UTF-8", str(p), "-"], capture_output=True,
                              timeout=60).stdout.decode("utf8", "replace").replace("\r", "")


def leer_comunicado():
    """Comunicado diario de Salto Grande: cuánta agua piensan largar y hasta dónde puede llegar Concordia."""
    t = re.sub(r"\s+", " ", texto_pdf(bajar(URL_COM, binario=True)))
    f = re.search(r"COMUNICADO FECHA: (\d\d)/(\d\d)/(\d{4})", t)
    par = re.search(r"(Hasta la hora .*?)(?: Vertedero| ESTE COMUNICADO)", t)
    if not f or not par:
        raise ValueError("Salto Grande: comunicado con otro formato")
    fecha = date(int(f[3]), int(f[2]), int(f[1]))
    if (ahora().date() - fecha).days > 2:
        raise ValueError(f"Salto Grande: comunicado viejo ({fecha})")
    par, g = par[1], lambda p: (lambda m: numero(m[1]) if m else None)(re.search(p, t))
    q = re.search(r"evacuado (.*?) ?m³/s", par)
    q = sorted(numero(x) for x in re.findall(r"\d[\d.]*\d", q[1])) if q else []
    c = re.search(r"Concordia y Salto no superar\S+ los valores de (\d+,\d+) y (\d+,\d+)", par)
    h = re.search(r"Hasta la hora (\d\d:\d\d) de (mañana|hoy)", par)
    hasta = f"{fecha + timedelta(days=h[2] == 'mañana')}T{h[1]}" if h else None
    return {"fecha": dia(fecha), "hasta": hasta, "texto": par, "caudal": [q[0], q[-1]] if q else None,
            "concordia": numero(c[1]) if c else None, "aporte": g(r"Aporte \S+ 24hs \(m³/s\) ([\d.,]+)"),
            "embalse": g(r"embalse tender\S+ a (\d+,\d+)")}


def comunicado_vigente(datos):
    c = datos.get("comunicado")
    return c if c and c["hasta"] and c["hasta"] >= ahora().isoformat() else None


def en_poligono(la, lo, pol):
    d = False
    for (a, b), (c, e) in zip(pol, pol[1:] + pol[:1]):
        if (a > la) != (c > la) and lo < (e - b) * (la - a) / (c - a) + b:
            d = not d
    return d


# Departamentos de la cuenca, como los nombra el SMN en los avisos a muy corto plazo (sin tildes ni mayúsculas)
DEPTOS = {"ciudad": r"\bgualeguaychu\b", "cuenca": r"\b(colon|concepcion del ur\w*|villaguay|tala|san salvador)\b"}
COLOR_SMN = {"Moderate": "amarillo", "Severe": "naranja", "Extreme": "rojo"}


def leer_smn():
    """Alertas del SMN que alcanzan a la ciudad o a la cuenca. No cambian la predicción: se muestran como aviso oficial."""
    items = [{k: (lambda m: html.unescape(m[1]).strip() if m else "")(re.search(rf"<{k}>(.*?)</{k}>", x, re.S))
              for k in ("title", "link", "description")} for x in re.findall(r"<item>(.*?)</item>", pag_smn(), re.S)]
    lugares = {"ciudad": [(-33.01, -58.51)], "cuenca": PUNTOS_LLUVIA}
    sal = {}
    for x in items:                                  # avisos a muy corto plazo: por departamento
        if "/avisocortoplazo/" in x["link"]:
            d = "".join(c for c in unicodedata.normalize("NFD", x["description"].lower()) if unicodedata.category(c) != "Mn")
            m = re.search(r"entre rios:([^:]*)", d)
            a = [k for k, p in DEPTOS.items() if m and re.search(p, m[1])]
            if a:
                sal["corto", x["title"]] = {"tipo": "aviso", "evento": x["title"].capitalize(), "nivel": "naranja", "desde": None,
                                            "hasta": None, "alcanza": sorted(set(a) | set(sal.get(("corto", x["title"]), {}).get("alcanza", [])))}
    urls = [x["link"] for x in items if "/xml_generados/" in x["link"] and x["link"].startswith("https://ssl.smn.gob.ar/")]
    with ThreadPoolExecutor(6) as ex:                # alertas: cada una trae su zona en un archivo aparte
        docs = list(ex.map(lambda u: bajar(u, intentos=2, espera=20), urls))
    for t in docs:
        g = lambda k: (lambda m: html.unescape(m[1]).strip() if m else "")(re.search(rf"<{k}>(.*?)</{k}>", t, re.S))
        pols = [[tuple(map(float, q.split(","))) for q in p.split()] for p in re.findall(r"<polygon>(.*?)</polygon>", t, re.S)]
        a = [k for k, ps in lugares.items() if any(en_poligono(*p, z) for p in ps for z in pols)]
        if not a or g("severity") not in COLOR_SMN or not g("onset") or not g("expires"):
            continue
        ini, fin = (datetime.fromisoformat(g(k)).replace(tzinfo=None) for k in ("onset", "expires"))
        # Los períodos del SMN terminan a las 6, 12, 18 o 24 h. El archivo a veces trae hora UTC rotulada como argentina.
        if (fin.hour + 1) % 6 and (fin.hour - 2) % 6 == 0:
            ini, fin = ini - timedelta(hours=3), fin - timedelta(hours=3)
        if fin < ahora():
            continue
        k = (g("event"), ini.isoformat(), g("severity"))
        sal[k] = {"tipo": "alerta", "evento": g("event"), "nivel": COLOR_SMN[g("severity")], "desde": ini.isoformat(timespec="minutes"),
                  "hasta": fin.isoformat(timespec="minutes"), "texto": g("description"), "alcanza": a}
    return sorted(sal.values(), key=lambda x: (x["desde"] or "", x["evento"]))


def pag_smn():
    p = bajar(URL_SMN)
    if "<channel>" not in p:
        raise ValueError("SMN: respuesta con otro formato")
    return p


def leer_ina():
    """Párrafo del reporte diario del INA sobre el tramo inferior del Uruguay."""
    for n in range(5):
        d = dia(ahora().date() - timedelta(days=n))
        try:
            b = bajar(URL_INA.format(d), binario=True, intentos=1)
        except Exception:
            continue
        if not b.startswith(b"%PDF"):
            continue
        m = re.search(r"- (Sobre el tramo inferior.*?Gualeguaych.*?)(?:\n\s*\n|\n- )", texto_pdf(b), re.S)
        par = re.sub(r"\s+", " ", m[1]).strip() if m else ""
        return {"fecha": d, "url": URL_INA.format(d), "texto": par}
    raise ValueError("INA: sin reporte en los últimos 5 días")


GEO_URUGUAY = json.loads((BASE / "modelo" / "cuenca_uruguay.json").read_text(encoding="utf8"))

LIBRES = json.loads((BASE / "modelo" / "libres.json").read_text(encoding="utf8"))


# Modelo de la ciudad a 4-7 días con los medidores de aguas arriba (modelo/entrenar_medidores.py)
MED = json.loads((BASE / "modelo" / "medidores.json").read_text(encoding="utf8"))


def leer_lluvia_uruguay():
    """Lluvia media por subcuenca del río Uruguay (INA): medida (estaciones interpoladas) y prevista (GFS).
    Cada valor es la lluvia de 24 h hasta las 9 del día que lleva."""
    ids = [s for a in GEO_URUGUAY["areas"] for s in (a["obs"], a["pron"]) if s]
    hoy = ahora().date()
    q = dict(series_id=",".join(map(str, ids)), timestart=dia(hoy - timedelta(days=15)),
             timeend=dia(hoy + timedelta(days=9)), format="json")
    filas = json.loads(bajar("https://alerta.ina.gob.ar/a5/obs/areal/observaciones?" + urllib.parse.urlencode(q, safe=",")))
    por_serie = defaultdict(dict)
    for f in filas:
        if f.get("valor") is not None:
            por_serie[f["series_id"]][f["timeend"][:10]] = round(max(0, f["valor"]), 1)
    sal = {str(a["id"]): {"obs": por_serie.get(a["obs"], {}), "pron": por_serie.get(a["pron"], {})}
           for a in GEO_URUGUAY["areas"]}
    if sum(bool(v["obs"]) for v in sal.values()) < len(sal) / 2:
        raise ValueError("INA: faltan series de lluvia")
    return sal


def leer_viento_region():
    """Viento diario en una grilla sobre la cuenca del Uruguay y el Río de la Plata (mejor modelo de Open-Meteo)."""
    pts = [(la, lo) for la in (-34.6, -33.3, -32.0, -30.7, -29.4, -28.1, -26.8)
           for lo in (-58.6, -57.1, -55.6, -54.1, -52.6, -51.1, -49.6)]
    q = dict(latitude=",".join(str(p[0]) for p in pts), longitude=",".join(str(p[1]) for p in pts),
             daily="wind_speed_10m_max,wind_gusts_10m_max,wind_direction_10m_dominant",
             forecast_days=8, past_days=1, timezone="America/Argentina/Buenos_Aires")
    r = json.loads(bajar("https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode(q, safe=",")))
    r = r if isinstance(r, list) else [r]
    return {"fechas": r[0]["daily"]["time"],
            "puntos": [{"lat": p[0], "lon": p[1], "vel": x["daily"]["wind_speed_10m_max"],
                        "raf": x["daily"]["wind_gusts_10m_max"], "dir": x["daily"]["wind_direction_10m_dominant"]}
                       for p, x in zip(pts, r)]}


SUELO = json.loads((BASE / "modelo" / "suelo.json").read_text(encoding="utf8"))
# Mismos puntos que modelo/datos_entrenamiento/suelo.json
PUNTOS_SUELO = {"propia": [(-32.2, -58.5), (-32.5, -58.7), (-32.8, -58.6), (-32.6, -58.9)],
                "uruguay": [(-27.3, -52.5), (-28.2, -54.5), (-29.0, -56.0), (-29.9, -56.8)]}


def leer_suelo():
    """Humedad del suelo (m³/m³, 0 a 100 cm) por cuenca: estimada hasta ayer y prevista (ECMWF) desde hoy.
    Lo previsto se corre para empalmar con lo estimado, que es la serie con la que se midieron los umbrales."""
    pts, hoy = PUNTOS_SUELO["propia"] + PUNTOS_SUELO["uruguay"], ahora().date()
    q = dict(latitude=",".join(str(p[0]) for p in pts), longitude=",".join(str(p[1]) for p in pts),
             timezone="America/Argentina/Buenos_Aires")
    est = json.loads(bajar("https://archive-api.open-meteo.com/v1/archive?" + urllib.parse.urlencode(dict(
        q, start_date=dia(hoy - timedelta(days=15)), end_date=dia(hoy - timedelta(days=1)),
        daily="soil_moisture_0_to_100cm_mean"), safe=",/")))
    capas = {"soil_moisture_0_to_7cm": .07, "soil_moisture_7_to_28cm": .21, "soil_moisture_28_to_100cm": .72}
    pro = json.loads(bajar("https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode(dict(
        q, hourly=",".join(capas), models="ecmwf_ifs025", past_days=5, forecast_days=8), safe=",/")))
    series = []
    for a, b in zip(est, pro):
        s = {d: v for d, v in zip(a["daily"]["time"], a["daily"]["soil_moisture_0_to_100cm_mean"]) if v is not None}
        g = defaultdict(list)
        for i, t in enumerate(b["hourly"]["time"]):
            v = [b["hourly"][c][i] for c in capas]
            if None not in v:
                g[t[:10]].append(sum(x * p for x, p in zip(v, capas.values())))
        p = {d: sum(v) / len(v) for d, v in g.items() if len(v) >= 12}
        u = max(d for d in s if d in p)              # último día en las dos series
        s.update({d: s[u] + v - p[u] for d, v in p.items() if d > u})
        series.append(s)
    sal = {"hasta": dia(hoy - timedelta(days=1))}
    for n, k in enumerate(PUNTOS_SUELO):
        z = series[4 * n:4 * n + 4]
        sal[k] = {d: round(sum(x[d] for x in z) / 4, 4) for d in sorted(z[0]) if all(d in x for x in z)}
        if dia(hoy) not in sal[k]:
            raise ValueError(f"suelo: sin dato de hoy ({k})")
    return sal


def puesto_suelo(zona, v):
    """Porcentaje de los días desde 2000 con el suelo más seco que v."""
    q = SUELO["percentiles"][zona]
    if v <= q[0]:
        return 0
    for i in range(20):
        if v <= q[i + 1]:
            return round(5 * (i + (v - q[i]) / ((q[i + 1] - q[i]) or 1)))
    return 100


FUENTES = {"municipio": ("Municipalidad de Gualeguaychú: altura del río (ciudad y Boca)", leer_municipio, 18, URL_MUNI),
           "prefectura": ("Prefectura Naval: alturas, historial y niveles de alerta", leer_prefectura, 18, URL_PNA),
           "lluvia": ("Hidráulica de Entre Ríos: lluvia medida", leer_lluvia_obs, 48, URL_DGH),
           "pronostico": ("Open-Meteo: GFS, ECMWF e ICON", leer_pronostico, 18, "https://open-meteo.com/"),
           "glofas": ("GloFAS: caudal previsto", leer_glofas, 36, "https://open-meteo.com/en/docs/flood-api"),
           "salto": ("Salto Grande: datos horarios", leer_salto_grande, 24, URL_SG),
           "comunicado": ("Salto Grande: comunicado diario", leer_comunicado, 30, URL_COM),
           "smn": ("Servicio Meteorológico Nacional: alertas", leer_smn, 3, "https://www.smn.gob.ar/alertas"),
           "ina": ("INA: reporte diario", leer_ina, 96, "https://alerta.ina.gob.ar/a5/reportes/reporte_diario"),
           "lluvia_uruguay": ("INA: lluvia por subcuenca del río Uruguay", leer_lluvia_uruguay, 48,
                              "https://alerta.ina.gob.ar/pub/mapa"),
           "arriba": ("INA: puertos del Uruguay aguas arriba", leer_rio_arriba, 48, "https://alerta.ina.gob.ar/pub/mapa"),
           "medidores": ("INA: río Gualeguaychú aguas arriba (rutas 130, 39 y 14)", leer_medidores, 24,
                         "https://alerta.ina.gob.ar/pub/mapa"),
           "viento_region": ("Open-Meteo: viento en la región", leer_viento_region, 18, "https://open-meteo.com/"),
           "viento_obs": ("Aeropuerto de Gualeguaychú: viento medido", leer_viento_obs, 12,
                          "https://aviationweather.gov/data/metar/?ids=SAAG"),
           "viento_plata": ("Aeropuerto de Montevideo: viento medido", leer_viento_plata, 12,
                            "https://aviationweather.gov/data/metar/?ids=SUMU"),
           "concepcion_hora": ("INA: medidor automático de Concepción", leer_concepcion_hora, 24, "https://alerta.ina.gob.ar/pub/mapa"),
           "suelo": ("Open-Meteo: humedad del suelo (ERA5 y ECMWF)", leer_suelo, 48, "https://open-meteo.com/")}
# Open-Meteo admite 10.000 consultas por día y cada punto cuenta como una (unas 90 por corrida). Sus modelos salen cada
# 6 h: con el bot cada 15 minutos, se reusa la copia del mismo día si tiene menos de estos minutos.
REUSAR_MIN = 50
REUSAR = ("pronostico", "glofas", "viento_region", "suelo")


def copia_reciente(k, arch):
    """(valor, hora) de la copia guardada, si todavía sirve; si no, None."""
    if k not in REUSAR or not arch.exists():
        return None
    try:
        c = json.loads(arch.read_text(encoding="utf8"))
        t = datetime.fromisoformat(c["t"])
        return (c["v"], t) if t.date() == ahora().date() and timedelta(0) <= ahora() - t < timedelta(minutes=REUSAR_MIN) else None
    except (ValueError, KeyError, TypeError):
        return None


# Mayor cambio creíble (m) entre lecturas separadas 12 a 24 h, según el historial desde 2000. Concordia y Santo Tomé
# cambian más rápido (Salto Grande y crecidas de aguas arriba).
SALTO_MAX = {"concordia": 4.5, "concepcion": 2., "ciudad": 2., "boca": 2., "stome": 4.5, "libres": 2.5, "caseros": 2.5,
             "rn130": 5.2, "rp39": 5.2, "rn14": 5.2}


def filtrar_saltos(lugar, obs):
    """Separa lecturas imposibles (p. ej. 10,42 -> 1,80 -> 10,90). Un salto grande vale solo si la lectura siguiente lo
    confirma; si es la última, queda en espera. Devuelve (lecturas buenas, apartadas)."""
    def lim(a, b):
        h = (datetime.fromisoformat(b[0]) - datetime.fromisoformat(a[0])).total_seconds() / 3600
        return SALTO_MAX[lugar] * (math.sqrt(h / 24) if h > 24 else min(1, max(.35, math.sqrt(h / 12))))
    salta = lambda a, b: abs(b[1] - a[1]) > lim(a, b)
    obs, ok, mal = [tuple(o) for o in obs], [], []
    if len(obs) > 2 and salta(obs[0], obs[1]) and not salta(obs[1], obs[2]) and salta(obs[0], obs[2]):
        mal.append((*obs.pop(0), "error"))           # la primera es la equivocada
    for i, o in enumerate(obs):
        if ok and salta(ok[-1], o):
            if i == len(obs) - 1:
                mal.append((*o, "a confirmar"))
                continue
            s = obs[i + 1]
            if salta(o, s) or abs(s[1] - ok[-1][1]) < abs(s[1] - o[1]):
                mal.append((*o, "error"))
                continue
        ok.append(o)
    return ok, mal


def unir_alturas(p, m, guardadas):
    """Ciudad y Boca: manda la Municipalidad (lectura horaria); la referencia (Prefectura o INA) solo cubre los días sin ella.
    Los dos medidores no marcan igual y el modelo se entrenó con la referencia. Por eso cada lectura se guarda con su
    fuente, se mide la diferencia y a cada lugar se le agrega "modelo": la misma serie en la escala de la referencia."""
    con, mal = sqlite3.connect(DATOS / "historial.sqlite"), []
    con.execute("create table if not exists lecturas(fuente, lugar, t, v, primary key(fuente,lugar,t))")
    con.execute("create table if not exists alturas(lugar, t, v, primary key(lugar,t))")
    for l in ("ciudad", "boca"):
        ref = {}
        if p and not guardadas:
            ok, x = filtrar_saltos(l, p[l]["obs"])
            ref, mal = dict(ok), mal + [(l, *y) for y in x]
        con.executemany("insert or replace into lecturas values('ref',?,?,?)", [(l, t, v) for t, v in ref.items()])
        if not con.execute("select 1 from lecturas where fuente='muni' and lugar=?", (l,)).fetchone():   # lo guardado antes, sin fuente
            con.execute("""insert into lecturas select 'muni', lugar, t, v from alturas a where lugar=? and t>='2026-12-19T01:00'
                and not exists (select 1 from lecturas r where r.fuente='ref' and r.lugar=a.lugar and r.t=a.t and r.v=a.v)""", (l,))
        desde = dia(ahora().date() - timedelta(days=35))
        mu = dict(con.execute("select t, v from lecturas where fuente='muni' and lugar=? and t>=?", (l, desde)))
        mu.update((m or {}).get(l, []))
        ok, x = filtrar_saltos(l, sorted(mu.items()))
        mu, mal = dict(ok), mal + [(l, *y) for y in x]
        con.executemany("insert or replace into lecturas values('muni',?,?,?)", [(l, t, v) for t, v in mu.items()])
        con.execute("""delete from alturas where lugar=? and substr(t,1,10) in (select substr(t,1,10) from lecturas where
            fuente='muni' and lugar=?) and t not in (select t from lecturas where fuente='muni' and lugar=?)""", (l, l, l))
        if p:
            esc, dias = aprender.escala(con, l, dia(ahora().date())), {t[:10] for t in mu}
            resto = {t: v for t, v in (ref or dict(p[l]["obs"])).items() if t[:10] not in dias}
            p[l].update(obs=sorted({**resto, **mu}.items()), escala=esc, municipal=bool(dias) and max(dias) >= max(resto, default="")[:10],
                        modelo=sorted({**resto, **{t: round(v - esc["dif"], 3) for t, v in mu.items()}}.items()))
    con.commit()
    con.close()
    return mal


def recolectar():
    """Cada fuente falla por separado; si falla usa la última copia, siempre que no sea vieja."""
    CACHE.mkdir(parents=True, exist_ok=True)
    datos, estado = {}, {}
    for k, (nombre, f, max_h, url) in FUENTES.items():
        arch = CACHE / f"{k}.json"
        try:
            if copia := copia_reciente(k, arch):
                datos[k], est, t = copia[0], "ok", copia[1]
            else:
                v = f()
                arch.write_text(json.dumps({"t": ahora().isoformat(), "v": v}), encoding="utf8")
                datos[k], est, t = v, "ok", ahora()
        except Exception as e:
            print(f"[{k}] {type(e).__name__}: {e}", file=sys.stderr)
            datos[k], est, t = None, "sin datos", None
            if k == "prefectura":
                for f2, est2 in ((leer_alturas_ina, "reemplazo: INA"), (alturas_guardadas, "últimas alturas guardadas")):
                    try:
                        datos[k], est, t = f2(), est2, ahora()
                        break
                    except Exception as e2:
                        print(f"[{est2}] {type(e2).__name__}: {e2}", file=sys.stderr)
                if datos[k]:
                    estado[k] = {"nombre": nombre, "estado": est, "hora": t.strftime("%d/%m %H:%M"), "url": url}
                    continue
            if arch.exists():
                c = json.loads(arch.read_text(encoding="utf8"))
                t = datetime.fromisoformat(c["t"])
                if ahora() - t < timedelta(hours=max_h):
                    datos[k], est = c["v"], "copia anterior"
        estado[k] = {"nombre": nombre, "estado": est, "hora": t.strftime("%d/%m %H:%M") if t else "-", "url": url}
    # Una página que responde pero dejó de actualizarse tampoco sirve
    p = datos["prefectura"]
    malas = unir_alturas(p, datos["municipio"], "guardadas" in estado["prefectura"]["estado"])
    if p and not all(p[l]["obs"] for l in ("ciudad", "boca")):      # reemplazo del INA sin la Municipalidad
        estado["prefectura"]["estado"] = "sin datos"
        p = datos["prefectura"] = None
    apartadas, desde = [], (ahora() - timedelta(days=10)).isoformat()
    apartadas += [{"lugar": l, "t": t, "v": v, "motivo": m} for l, t, v, m in malas if t >= desde]
    for grupo in (p, datos["arriba"], datos["medidores"]):
        for l, x in (grupo or {}).items():
            if l in ("ciudad", "boca"):              # ya filtradas, cada fuente por separado
                continue
            x["obs"], mal = filtrar_saltos(l, x["obs"])
            apartadas += [{"lugar": l, "t": t, "v": v, "motivo": m} for t, v, m in mal if t >= desde]
    datos["apartadas"] = apartadas
    if p:
        t = min(datetime.fromisoformat(p[l]["obs"][-1][0]) for l in ("ciudad", "boca"))
        if ahora() - t > timedelta(hours=36):
            estado["prefectura"]["estado"] = "lecturas viejas"
            datos["prefectura"] = None
    return datos, estado


# ---------------------------------------------------------------- predicción
def componente(vel, dire, rumbo):
    s = [v * math.cos(math.radians(a - rumbo)) for v, a in zip(vel, dire)]
    return sum(c * abs(c) / 100 for c in s) / len(s)


def viento_diario(pron, m, punto, rumbo):
    h, s = pron["horas_viento"], pron["viento"][m][punto]
    g = defaultdict(list)
    for t, v, a in zip(h, s["vel"], s["dir"]):
        g[t[:10]].append((v, a))
    return {d: componente(*zip(*x), rumbo) for d, x in g.items() if len(x) == 24 and all(None not in y for y in x)}


def completar(serie_por_modelo, m, d):
    """Valor del modelo; si no llega a ese día (ICON), promedio de los que sí llegan."""
    v = serie_por_modelo[m].get(d)
    if v is None:
        o = [s[d] for s in serie_por_modelo.values() if s.get(d) is not None]
        if not o:
            raise ValueError(f"sin pronóstico para {d}")
        v = sum(o) / len(o)
    return v


def chance(q, falta):
    """Probabilidad de que el error histórico (cuantiles q) alcance lo que falta para el alerta."""
    pr = [.05, .1, .25, .5, .75, .9, .95]
    if falta <= q[0]:
        return .97
    for i in range(6):
        if falta <= q[i + 1]:
            return 1 - (pr[i] + (pr[i + 1] - pr[i]) * (falta - q[i]) / ((q[i + 1] - q[i]) or 1))
    return .03 if falta < q[-1] + .3 else 0


def predecir(datos, modelo, ajustes=None, mejoras=None):
    pna, pron, glo = datos["prefectura"], datos["pronostico"], datos["glofas"]
    ult = {k: {} for k in pna}
    for k, v in pna.items():
        for t, x in v.get("modelo") or v["obs"]:     # en la escala con la que se entrenó
            ult[k][t[:10]] = x                       # última lectura de cada día
    # Huecos de hasta 6 días entre dos lecturas (p. ej. Prefectura sin publicar): interpolación lineal
    interp = {}
    for k, u in ult.items():
        f = sorted(u)
        for a, b in zip(f, f[1:]):
            da, db = date.fromisoformat(a), date.fromisoformat(b)
            if 1 < (db - da).days <= 6:
                for j in range(1, (db - da).days):
                    d = dia(da + timedelta(days=j))
                    u[d] = round(u[a] + (u[b] - u[a]) * j / (db - da).days, 2)
                    interp.setdefault(k, []).append(d)
    base = min(date.fromisoformat(max(ult["ciudad"])), date.fromisoformat(max(ult["boca"])))
    D = lambda n: dia(base + timedelta(days=n))

    def niv(k, n):
        for j in range(3):                           # tolera hasta 2 días sin lectura
            v = ult[k].get(D(n - j))
            if v is not None:
                return v
        raise ValueError(f"faltan lecturas de {k}")
    viento = {n: {m: viento_diario(pron, m, p, r) for m in MODELOS}
              for n, p, r in (("WP", 1, 135), ("SP", 1, 180), ("WB", 0, 135))}

    def variables(h, m, esc):
        # mismo orden que modelo/entrenar.py -> feats()
        q = lambda n: glo[esc if n > 0 else "control"].get(D(n)) or glo["control"][D(n)]
        lq = lambda n: math.log1p(q(n))
        r = lambda a, z: sum(completar(pron["cuenca"], m, D(n)) for n in range(a, z + 1))
        w = lambda n, j: completar(viento[n], m, D(j))
        c, b, k, u = (niv(x, 0) for x in ("ciudad", "boca", "concordia", "concepcion"))
        return [c, b, c - niv("ciudad", -1), b - niv("boca", -1), b - niv("boca", -3),
                k, k - niv("concordia", -1), k - niv("concordia", -3),
                u, u - niv("concepcion", -1), u - niv("concepcion", -3),
                lq(h), lq(h - 1), lq(h - 2), lq(0), q(h) / 500, q(h - 2) / 500, q(h) / 500 * max(0, b - 1.5),
                r(h - 1, h) / 50, r(h - 4, h - 2) / 50, r(-6, 0) / 50,
                w("WP", h), w("WP", h - 1), w("SP", h), w("WB", h), w("WP", 0), w("SP", 0)]

    def medidores():
        """Variables de Ruta 39 y Ruta 130, en el orden de modelo/entrenar_medidores.py. None si falta algún dato."""
        s = {}
        for k in ("rp39", "rn130"):
            u = {t[:10]: x for t, x in ((datos.get("medidores") or {}).get(k) or {"obs": []})["obs"]}
            s[k] = [next((u[D(n - j)] for j in range(3) if D(n - j) in u), None) for n in (0, -1, -3)]
        a, b = s["rp39"], s["rn130"]
        if None in a + b:
            return None
        c = max(0, a[0] - 4)
        return [a[0], a[0] - a[1], a[0] - a[2], c, c * max(0, niv("boca", 0) - 1.5),
                max(b[0], .5), b[0] - b[1], b[0] - b[2], max(0, b[0] - 2)]

    def libres(lugar, h, M):
        """Ajuste por Paso de los Libres (5 a 7 días), con la altura del día anterior. Sin dato, no ajusta."""
        u = {t[:10]: x for t, x in ((datos.get("arriba") or {}).get("libres") or {"obs": []})["obs"]}
        a = [next((u[D(n - j)] for j in range(4) if D(n - j) in u), None) for n in (-1, -2, -4)]
        if not M or None in a:
            return 0.
        x = [min(max(v, lo), hi) for v, lo, hi in zip((a[0], a[0] - a[1], a[0] - a[2]), M["min"], M["max"])]
        return M["ord"] + sum((v - m) / s * c for v, m, s, c in zip(x, M["media"], M["desvio"], M["coef"]))

    def ancho(lugar, h):
        """Con suelo mojado y lluvia fuerte la ciudad falla más: rango más amplio (modelo/medir_suelo.py). Sin dato, 1."""
        s = ((datos.get("suelo") or {}).get("propia") or {}).get(D(0))
        if lugar != "ciudad" or s is None or s < SUELO["umbral_mojado"]:
            return 1.
        ll = sum(sum(completar(pron["cuenca"], m, D(n)) for m in MODELOS) / len(MODELOS) for n in range(1, h + 1))
        return SUELO["factor_ciudad"].get(str(h), 1.) if ll >= SUELO["lluvia_mm"] else 1.

    sal, med_x, con_med = {}, medidores(), []
    detalle, pruebas = {}, []
    for lugar in ("ciudad", "boca"):
        al, fil = pna[lugar]["alerta"], []
        esc_l = pna[lugar].get("escala") or {"dif": 0, "extra": 0}
        suma = esc_l["dif"] + esc_l["extra"]         # vuelve a la escala de la Municipalidad y al máximo de 24 lecturas
        for h in range(1, 8):
            k = f"{lugar}_{h}"
            M, g, ML = modelo[k], [], LIBRES.get(k)
            if med_x and k in MED:                   # con medidores; si faltan, el modelo de siempre
                M, ML = MED[k], MED[k].get("libres")
                g = [min(max(v, lo), hi) for v, lo, hi in zip(med_x, M["min"][-9:], M["max"][-9:])]
                con_med.append(D(h))
            res, extra, ajl = {}, False, libres(lugar, h, ML)
            for m in MODELOS:
                for esc in ("control", "mediana", "p25", "p75"):
                    x = variables(h, m, esc) + g
                    extra |= any(x[j] > M["max"][j] * 1.02 + .01 for j in (11, 15, 18, 19))
                    res[m, esc] = suma + niv(lugar, 0) + ajl + M["ord"] + sum(
                        (a - b) / s * c for a, b, s, c in zip(x, M["media"], M["desvio"], M["coef"]))
            cen = sum(res[m, "mediana"] for m in MODELOS) / len(MODELOS)
            crudo, c = cen, aprender.corregir(ajustes[lugar][h], cen, al) if ajustes else 0
            res, cen = {k: p + c for k, p in res.items()}, cen + c      # lo aprendido de los errores recientes
            err = lambda p: M["err"]["bajo" if p < al - 1 else "medio" if p < al - .4 else "alto"]["q"]
            lo, hi, f = min(res.values()), max(res.values()), ancho(lugar, h)
            lo, hi = lo + f * err(lo)[1], hi + f * err(hi)[5]
            # Para el diario: altura según cada pronóstico y metros que aporta la lluvia que falta caer
            por, agua = {m: res[m, "mediana"] for m in MODELOS}, {"corto": 0., "largo": 0.}
            for j, dias in ((18, range(h - 1, h + 1)), (19, range(h - 4, h - 1))):
                for n in dias:
                    if n >= 1:
                        mm = sum(completar(pron["cuenca"], m, D(n)) for m in MODELOS) / len(MODELOS)
                        agua[diario.tramo(n)] += mm / 50 / M["desvio"][j] * M["coef"][j]
            detalle.setdefault(lugar, {})[D(h)] = {"h": h, "pronosticos": {m: round(v, 3) for m, v in por.items()},
                "lluvia": {k: round(v, 3) for k, v in agua.items()}, "central": round(cen, 3), "min": round(lo, 3), "max": round(hi, 3),
                "crudo": round(crudo, 3), "ajuste": round(c, 3), "ancho": f}
            if mejoras:
                var, corre, k = diario.variantes(mejoras, lugar, h, cen, lo, hi, por, agua)
                pruebas += [(lugar, D(h), n, h, *(round(y, 3) for y in v)) for n, v in var.items()]
                if corre or k != 1:                  # solo con mejoras aprobadas
                    lo, hi = cen + corre - k * (cen - lo), cen + corre + k * (hi - cen)
                    cen, res = cen + corre, {q: p + corre for q, p in res.items()}
            fil.append({"fecha": D(h), "central": round(cen, 2), "min": round(lo, 2),
                        "max": round(hi, 2), "ancho": f, "mae": M["mae"], "extrapola": extra,
                        "modelo": round(crudo, 2), "ajuste": round(c, 2), "suma": round(suma, 3),
                        "chance": round(sum(chance(err(p), al - p) for p in res.values()) / len(res), 2)})
        sal[lugar] = fil
    med = lambda f: sum(f(m) for m in MODELOS) / len(MODELOS)
    fac = []
    for n in range(-3, 8):
        try:
            fac.append((D(n), med(lambda m: completar(pron["cuenca"], m, D(n))),
                        *(med(lambda m: completar(viento[k], m, D(n))) for k in ("WP", "SP", "WB")),
                        glo["mediana" if n > 0 else "control"].get(D(n)) or glo["control"][D(n)]))
        except (KeyError, ValueError):
            continue                                 # el viento guarda pocos días hacia atrás
    red = lambda x: {d: round(v, 3) for d, v in x.items() if v is not None and d >= D(-7)}
    entradas = {"detalle": detalle, "cuenca": {m: red(v) for m, v in pron["cuenca"].items()},
                "viento": {k: {m: red(v) for m, v in x.items()} for k, x in viento.items()}, "caudal": {k: red(v) for k, v in glo.items()},
                "niveles": {k: red(u) for k, u in ult.items()}, "medidores": med_x, "suelo": ((datos.get("suelo") or {}).get("propia") or {}).get(D(0)),
                "libres": red({t[:10]: x for t, x in ((datos.get("arriba") or {}).get("libres") or {"obs": []})["obs"]}),
                "escala": {l: pna[l].get("escala") for l in sal}, "modelos_medidores": con_med}
    return {"base": dia(base), "dias": sal, "interpolados": interp, "factores": fac, "medidores": con_med, "entradas": entradas, "pruebas": pruebas}


# ---------------------------------------------------------------- análisis
def variacion(obs, horas):
    t1, v1 = datetime.fromisoformat(obs[-1][0]), obs[-1][1]
    c = [(abs((t1 - datetime.fromisoformat(t)).total_seconds() / 3600 - horas), v) for t, v in obs[:-1]]
    d, v = min(c, default=(99, 0))
    return round(v1 - v, 2) if d <= 3 else None      # sin lectura cercana: no se inventa


def sudestada(pron):
    """Racha más larga de viento del E al S por encima del umbral, en el Río de la Plata y en la Boca
    (mismo punto que el spot 70821 de Windguru). En la Boca el umbral es menor porque el viento sobre la costa
    es más débil: 17 km/h ahí se da con la misma frecuencia que 30 km/h en el Río de la Plata (ERA5, 2000-2026)."""
    t0 = ahora().isoformat()
    lugares = {"plata": (1, CFG["sudestada_kmh"]), "boca": (0, CFG["sudestada_boca_kmh"])}
    sal = {}
    for lugar, (punto, umbral) in lugares.items():
        sal[lugar] = {}
        for m, nom in MODELOS.items():
            s, mejor, act = pron["viento"][m][punto], [0, None, 0, None], None
            for t, v, a, r, p in zip(pron["horas_viento"], s["vel"], s["dir"], s["raf"], s["pres"]):
                if t < t0 or v is None or a is None:
                    continue
                if 90 <= a <= 180 and v >= umbral:
                    act = act or [0, t, 0, p]
                    act[0] += 1
                    act[2] = max(act[2], r or 0)
                    if act[0] > mejor[0]:
                        mejor = list(act)
                else:
                    act = None
            sal[lugar][nom] = {"horas": mejor[0], "inicio": mejor[1], "rafaga": mejor[2], "presion": mejor[3]}
    est = lambda d: (lambda n: "probable" if n == 3 else "posible" if n else "sin señales")(
        sum(x["horas"] >= CFG["sudestada_horas"] for x in d.values()))
    e = {k: est(v) for k, v in sal.items()}
    orden = ["sin señales", "posible", "probable"]
    return {"modelos": sal["plata"], "boca": sal["boca"], "estado_lugar": e,
            "umbrales": {"plata": CFG["sudestada_kmh"], "boca": CFG["sudestada_boca_kmh"]},
            "horas": CFG["sudestada_horas"], "estado": max(e.values(), key=orden.index)}


def lluvia_estaciones(datos):
    obs, pron = datos["lluvia"], datos["pronostico"]
    t0, filas = ahora().strftime("%Y-%m-%dT%H:00"), []
    fechas = sorted(obs, reverse=True) if obs else []
    for red, nom, la, lo in ESTACIONES:
        f = {"nombre": nom, "lat": la, "lon": lo}
        for c, n in (("o24", 1), ("o48", 2), ("o7d", 7)):
            v = [obs[d][red] for d in fechas[:n]]
            ok = [x for x in v if x is not None]
            f[c], f[c + "_sd"] = (sum(ok) if ok else None), n - len(ok)
        for c, n in (("p24", 24), ("p72", 72), ("p7d", 168)):
            r = []
            for m in MODELOS if pron else ():
                i = pron["horas_est"].index(t0)
                v = pron["estaciones"][nom][m][i:i + n]
                if len(v) == n and None not in v:
                    r.append(sum(max(0, x) for x in v))
            f[c] = [round(min(r)), round(max(r)), round(sum(r) / len(r))] if r else None
        filas.append(f)
    return {"fecha": fechas[0] if fechas else None, "filas": filas}


def evaluar(datos, pred, lluvia, sud):
    """Dos semáforos (cuenca propia y Uruguay/remanso) + alerta general, con sus motivos."""
    U, hoy, fin = CFG["umbrales"], dia(ahora().date()), dia(ahora().date() + timedelta(days=8))
    fmt = lambda d: f"{d[8:10]}/{d[5:7]}"
    cue, uru, gen = ["sin datos", []], ["sin datos", []], ["sin datos", []]
    escala = lambda v, am, na: "naranja" if v >= na else "amarillo" if v >= am else "verde"

    def subir(s, n, motivo=None):
        if s[0] == "sin datos" or NIVELES.index(n) > NIVELES.index(s[0]):
            s[0] = n
        if motivo:
            s[1].append(motivo)
    if datos["glofas"]:
        d, q = max(((d, v) for d, v in datos["glofas"]["mediana"].items() if hoy <= d <= fin and v is not None),
                   key=lambda x: x[1])
        subir(cue, escala(q, U["caudal_amarillo"], U["caudal_naranja"]),
              f"Caudal previsto: pico de {q:.0f} m³/s el {fmt(d)} (mediana de GloFAS)")
    r = [f["p72"][2] for f in lluvia["filas"] if f["p72"]]
    if r:
        o = [f["o24"] for f in lluvia["filas"] if f["o24"] is not None]
        tot = sum(r) / len(r) + (sum(o) / len(o) if o else 0)
        subir(cue, escala(tot, U["lluvia_amarillo"], U["lluvia_naranja"]),
              f"Lluvia media en la cuenca: {tot:.0f} mm, sumando la última medición y las próximas 72 h")
    pna = datos["prefectura"]
    if pna:
        b, k = pna["boca"], pna["concordia"]
        nb, nk, vk = b["obs"][-1][1], k["obs"][-1][1], variacion(k["obs"], 24)
        subir(uru, escala(nb, b["alerta"] - .5, b["alerta"]), f"Boca en {nb:.2f} m (alerta {b['alerta']:.2f})")
        subir(uru, "naranja" if nk >= k["alerta"] else "amarillo" if nk >= k["alerta"] - 1.5 and (vk or 0) > 0 else "verde",
              f"Concordia en {nk:.2f} m" + (f", {vk:+.2f} m en 24 h" if vk is not None else ""))
    com = comunicado_vigente(datos)
    if pna and com and com["concordia"]:
        c, al = com["concordia"], pna["concordia"]["alerta"]
        subir(uru, "naranja" if c >= al else "verde",
              f"Salto Grande anuncia que Concordia no pasará de {c:.2f} m hasta el {fmt(com['hasta'])}")
    if pred:
        p = max(pred["dias"]["boca"], key=lambda x: x["central"])
        al = pna["boca"]["alerta"]
        subir(uru, escala(p["central"], al - .5, al), f"Boca prevista: hasta {p['central']:.2f} m el {fmt(p['fecha'])}")
    if sud and sud["estado"] != "sin señales":
        subir(uru, "amarillo", f"Sudestada {sud['estado']} en " + " y ".join(
            n for k, n in (("plata", "el Río de la Plata"), ("boca", "la Boca")) if sud["estado_lugar"][k] != "sin señales"))
    lugares = (("ciudad", "Gualeguaychú"), ("boca", "Boca"))
    if pna:
        for l, n in lugares:
            v = pna[l]["obs"][-1][1]
            if v >= pna[l]["alerta"]:
                cual = "evacuación" if v >= pna[l]["evacuacion"] else "alerta"
                subir(gen, "rojo", f"{n} está en {v:.2f} m: llegó al nivel de {cual}")
    if pna and pred:
        subir(gen, "verde")
        for l, n in lugares:
            al, dias = pna[l]["alerta"], pred["dias"][l]
            p, x = max(dias, key=lambda x: x["central"]), max(dias, key=lambda x: x["max"])
            if p["central"] >= al:
                subir(gen, "naranja", f"{n}: la predicción supera el nivel de {'evacuación' if p['central'] >= pna[l]['evacuacion'] else 'alerta'}"
                                        f" ({p['central']:.2f} m el {fmt(p['fecha'])})")
            elif x["max"] >= al:
                subir(gen, "amarillo", f"{n}: en el escenario alto superaría el alerta ({x['max']:.2f} m el {fmt(x['fecha'])})")
        if cue[0] == uru[0] == "naranja":
            subir(gen, "naranja", "Coinciden mucha agua de la cuenca y el Uruguay alto")
        elif "naranja" in (cue[0], uru[0]):
            subir(gen, "amarillo", "Cuenca propia en naranja" if cue[0] == "naranja" else "Río Uruguay en naranja")
        elif cue[0] == uru[0] == "amarillo":
            subir(gen, "amarillo", "Cuenca propia y río Uruguay en amarillo")
        # Tapón en la desembocadura: el agua de la cuenca no puede bajar al Uruguay si el Uruguay
        # está alto o si la sudestada lo frena. Con caudal GloFAS >= 400 m³/s (2000-2026), la ciudad
        # pasó el alerta en los 3 días siguientes el 74% de las veces con Uruguay alto y sudestada,
        # el 47% solo con Uruguay alto, el 29% solo con sudestada y el 10% sin ninguna.
        agua = cue[0] in ("amarillo", "naranja")
        ab = pna["boca"]["alerta"] - .5
        tapon_uru = (pna["boca"]["obs"][-1][1] >= ab or max(x["central"] for x in pred["dias"]["boca"]) >= ab
                     or pna["concepcion"]["obs"][-1][1] >= CFG["concepcion_alto"])
        tapon_sud = bool(sud) and sud["estado"] != "sin señales"
        if agua and tapon_uru and tapon_sud:
            subir(gen, "naranja", f"Agua en la cuenca, Uruguay alto y sudestada {sud['estado']}: el agua no puede bajar "
                                  "al Uruguay. Es la combinación de las mayores crecientes")
        elif agua and tapon_uru and not cue[0] == uru[0] == "naranja":
            subir(gen, "amarillo", "Agua en la cuenca con el Uruguay alto: le cuesta bajar al Uruguay")
        elif agua and tapon_sud:
            subir(gen, "amarillo", f"Agua en la cuenca y sudestada {sud['estado']}: frena la bajada al Uruguay")
        if not gen[1]:
            gen[1].append("Sin señales relevantes de crecida")
    else:
        gen[1].append("Faltan datos para evaluar el riesgo. No significa que no haya riesgo.")
    mk = lambda s: {"nivel": s[0], "motivos": [coma(m) for m in s[1]]}
    return {"general": mk(gen), "cuenca": mk(cue), "uruguay": mk(uru)}


# ---------------------------------------------------------------- historial
def guardar_alturas(con, datos):
    con.executescript("""
      create table if not exists alturas(lugar, t, v, primary key(lugar,t));
      create table if not exists lluvias(estacion, fecha, mm, primary key(estacion,fecha));
      create table if not exists predicciones(emitida, base, lugar, fecha, central, minimo, maximo, chance,
                                              primary key(emitida,lugar,fecha));
      create table if not exists corridas(t primary key, alerta, cuenca, uruguay);
      create table if not exists avisos(t, tipo, nivel);""")
    if datos["prefectura"]:
        con.executemany("insert or replace into alturas values(?,?,?)",
                        [(l, t, v) for l, x in datos["prefectura"].items() for t, v in x["obs"]])
    for g in (datos["arriba"], datos["medidores"]):  # aguas arriba: para medir cuánto tarda cada crecida
        con.executemany("insert or replace into alturas values(?,?,?)",
                        [(l, t, v) for l, x in (g or {}).items() for t, v in x["obs"]])
    aprender.tablas(con)
    if datos["suelo"]:
        s, hoy = datos["suelo"], dia(ahora().date())
        con.executemany("insert or replace into suelo values(?,?,?,?)",
                        [(hoy, d, v, s["uruguay"].get(d)) for d, v in s["propia"].items()])
    series = defaultdict(dict)
    for l, d, v in con.execute("select lugar, substr(t,1,10), v from alturas order by t"):
        series[l][d] = v                             # última lectura de cada día
    con.executemany("insert or replace into traslados values(?,?,?,?,?)", tiempos.traslados(series))
    con.commit()


def guardar(con, datos, pred, alerta):
    if datos["lluvia"]:
        con.executemany("insert or replace into lluvias values(?,?,?)",
                        [(e, f, v) for f, x in datos["lluvia"].items() for e, v in x.items()])
    if datos["pronostico"]:                          # queda el primer pronóstico de cada día, hecho antes de que llueva
        try:
            con.executemany("insert or ignore into lluvia_prevista values(?,?,?,?,?,?)", lluvia_prevista(datos["pronostico"], ahora()))
        except Exception as e:                       # es un registro aparte: no frena el panel
            print(f"[lluvia prevista] {type(e).__name__}: {e}", file=sys.stderr)
    t = ahora().isoformat(timespec="minutes")
    if pred:
        con.executemany("insert or replace into predicciones(emitida,base,lugar,fecha,central,minimo,maximo,chance,modelo,suma)"
                        " values(?,?,?,?,?,?,?,?,?,?)",
                        [(t, pred["base"], l, p["fecha"], p["central"], p["min"], p["max"], p["chance"], p["modelo"], p["suma"])
                         for l, x in pred["dias"].items() for p in x])
        aprender.guardar_factores(con, pred["base"], pred.pop("factores"), datos["salto"], t)
    con.execute("insert or replace into corridas values(?,?,?,?)",
                (t, *(alerta[k]["nivel"] for k in ("general", "cuenca", "uruguay"))))
    con.commit()


def lluvia_por_dia(con, completar, dias=30):
    """Lluvia medida de los últimos días por estación, del más nuevo al más viejo. Si completar, pide a Hidráulica
    los días que nunca se guardaron."""
    ult = con.execute("select max(fecha) from lluvias").fetchone()[0]
    if not ult:
        return None
    fechas = [dia(date.fromisoformat(ult) - timedelta(days=i)) for i in range(dias)]
    if completar:
        hay = {f for f, in con.execute("select distinct fecha from lluvias")}

        def pedir(f):
            try:
                return f, lluvia_dia(f, intentos=1, espera=20)
            except Exception as e:                   # se vuelve a pedir en la próxima corrida
                print(f"[lluvia {f}] {type(e).__name__}: {e}", file=sys.stderr)
                return f, {}
        with ThreadPoolExecutor(4) as ex:
            for f, d in ex.map(pedir, [f for f in fechas if f not in hay]):
                con.executemany("insert or ignore into lluvias values(?,?,?)", [(e, f, v) for e, v in d.items()])
        con.commit()
    mm = {(e, f): v for e, f, v in con.execute("select estacion, fecha, mm from lluvias where fecha>=?", (fechas[-1],))}
    return {"fechas": fechas, "mm": [[mm.get((e[0], f)) for f in fechas] for e in ESTACIONES]}


def lluvia_prevista(pron, t):
    """Lluvia prevista por estación en los mismos días de 9 a 9 h que mide Hidráulica. Solo días que todavía no empezaron."""
    sal, idx = [], {x: i for i, x in enumerate(pron["horas_est"])}
    for h in range(1, 8):
        ini = datetime.combine(t.date() + timedelta(days=h - 1), datetime.min.time()) + timedelta(hours=9)
        i = idx.get((ini + timedelta(hours=1)).strftime("%Y-%m-%dT%H:00"))   # cada valor es la lluvia de la hora anterior
        if ini < t or i is None:
            continue
        for red, nom, *_ in ESTACIONES:
            r = [sum(max(0, x) for x in v) for v in (pron["estaciones"][nom][m][i:i + 24] for m in MODELOS)
                 if len(v) == 24 and None not in v]
            if r:
                sal.append((dia(t.date()), dia(t.date() + timedelta(days=h)), red, round(sum(r) / len(r), 1),
                            round(min(r), 1), round(max(r), 1)))
    return sal


# ---------------------------------------------------------------- avisos
def mensaje(datos, pred, alerta, estado):
    g = alerta["general"]
    s = [f"{EMOJI[g['nivel']]} Río Gualeguaychú: {g['nivel'].upper()}"] + ["• " + m for m in g["motivos"]]
    if datos["prefectura"]:
        s.append("")
        for l, n in (("ciudad", "Gualeguaychú"), ("boca", "Boca")):
            x = datos["prefectura"][l]
            v = variacion(x["obs"], 24)
            s.append(f"{n}: {x['obs'][-1][1]:.2f} m" + (f" ({v:+.2f} en 24 h)" if v is not None else "") + f", alerta {x['alerta']:.2f}")
            if pred:
                p = max(pred["dias"][l], key=lambda x: x["central"])
                s.append(f"  Máximo previsto: {p['central']:.2f} m el {p['fecha'][8:]}/{p['fecha'][5:7]}"
                         f" (rango {p['min']:.2f} a {p['max']:.2f})")
    malas = [e["nombre"] for e in estado.values() if e["estado"] != "ok"]
    if malas:
        s += ["", "⚠️ Sin actualizar: " + "; ".join(malas)]
    if datos["apartadas"]:
        s += ["", "⚠️ Lecturas apartadas por salto imposible: " + "; ".join(
            f"{x['lugar']} {x['v']:.2f} m ({x['t'][8:10]}/{x['t'][5:7]} {x['t'][11:]}, {x['motivo']})" for x in datos["apartadas"])]
    s = [coma(x) for x in s]
    return "\n".join(s + ["", "Estimación propia, no es un alerta oficial. Emergencias: Defensa Civil 103."])


def telegram(con, datos, pred, alerta, estado):
    """Avisa si cambia el nivel y una vez por día. Necesita telegram.json (ver LEEME)."""
    arch = BASE / "telegram.json"
    t = {"token": os.environ.get("TELEGRAM_TOKEN"), "chat_id": os.environ.get("TELEGRAM_CHAT_ID")}   # en la nube
    if not all(t.values()):
        if not arch.exists():
            return "sin configurar"
        t = json.loads(arch.read_text(encoding="utf-8-sig"))
    niv, hoy = alerta["general"]["nivel"], dia(ahora().date())
    u = con.execute("select nivel from avisos order by t desc limit 1").fetchone()
    diario = con.execute("select 1 from avisos where tipo='diario' and t>=?", (hoy,)).fetchone()
    cambio = not u or u[0] != niv
    toca = not diario and ahora().hour >= CFG["hora_resumen"]
    if not (cambio or toca):
        return "sin novedades"
    try:
        bajar(f"https://api.telegram.org/bot{t['token']}/sendMessage",
              {"chat_id": t["chat_id"], "text": mensaje(datos, pred, alerta, estado)})
    except Exception as e:
        return f"falló ({type(e).__name__})"         # no se registra: reintenta en la próxima corrida
    con.execute("insert into avisos values(?,?,?)", (ahora().isoformat(), "diario" if toca else "cambio", niv))
    con.commit()
    return "enviado"


# ---------------------------------------------------------------- principal
def viento_horario(pron):
    """Viento horario en la Boca y el Río de la Plata, desde ayer, para el gráfico del panel."""
    if not pron:
        return None
    h = pron["horas_viento"]
    i = next((k for k, t in enumerate(h) if t >= dia(ahora().date() - timedelta(days=1))), 0)
    return {"horas": h[i:], "modelos": {nom: {lug: {k: pron["viento"][m][p][k][i:] for k in ("vel", "dir", "raf")}
                                              for lug, p in (("boca", 0), ("plata", 1))} for m, nom in MODELOS.items()}}


def historia(con):
    """Alturas del último año para los gráficos: todas las lecturas de los últimos 35 días y, antes, el máximo de cada día."""
    hoy = ahora().date()
    a, b = dia(hoy - timedelta(days=366)), dia(hoy - timedelta(days=35))
    sal = {l: con.execute("""select substr(t,1,10)||'T12:00', round(max(v),2) from alturas where lugar=? and t>=? and t<? group by substr(t,1,10)
        union all select t, round(v,2) from alturas where lugar=? and t>=? order by 1""", (l, a, b, l, b)).fetchall()
        for l in ("ciudad", "boca", "concordia", "concepcion")}
    return {"series": sal, "diario_hasta": b,
            "municipal_desde": con.execute("select min(t) from lecturas where fuente='muni'").fetchone()[0]}


def resumen_suelo(datos, pred):
    """Suelo de cada cuenca, con su puesto en el historial, para el panel."""
    s = datos["suelo"]
    if not s:
        return None
    return {"hasta": s["hasta"], "ampliado": [p["fecha"] for p in pred["dias"]["ciudad"] if p["ancho"] > 1] if pred else [],
            **{k: {d: puesto_suelo(k, v) for d, v in s[k].items()} for k in PUNTOS_SUELO}}


def main():
    datos, estado = recolectar()
    modelo = json.loads((BASE / "modelo" / "modelo.json").read_text())
    con = sqlite3.connect(DATOS / "historial.sqlite")
    guardar_alturas(con, datos)
    hoy, aj, pred, mej = dia(ahora().date()), None, None, None
    niveles = {l: NIVELES_PNA[l][0] for l in aprender.LUGARES}
    try:
        diario.tablas(con)
        mej = diario.preparar(con, hoy, niveles, MODELOS, control.ajustes()["apagadas"])
    except Exception as e:                           # el diario nunca frena la predicción
        print(f"[mejoras] {type(e).__name__}: {e}", file=sys.stderr)
    try:
        aj = aprender.ajustes(con, hoy, {l: datos["prefectura"][l]["escala"]["extra"] for l in aprender.LUGARES} if datos["prefectura"] else {})
    except Exception as e:                           # sin corrección, pero con predicción
        print(f"[aprendizaje] {type(e).__name__}: {e}", file=sys.stderr)
    if datos["prefectura"] and datos["pronostico"] and datos["glofas"]:
        try:
            pred = predecir(datos, modelo, aj, mej)
        except Exception as e:
            print(f"[prediccion] {type(e).__name__}: {e}", file=sys.stderr)
    sud = sudestada(datos["pronostico"]) if datos["pronostico"] else None
    lluvia = lluvia_estaciones(datos)
    alerta = evaluar(datos, pred, lluvia, sud)
    entradas, pruebas = (pred.pop("entradas"), pred.pop("pruebas")) if pred else (None, [])
    guardar(con, datos, pred, alerta)
    dia_a_dia = None
    try:
        diario.anotar(con, ahora(), entradas, pruebas, pred and pred["base"], datos, estado, MODELOS, ESTACIONES,
                      {"plata": (1, CFG["sudestada_kmh"]), "boca": (0, CFG["sudestada_boca_kmh"])})
        diario.cerrar(con, hoy, {**modelo, **MED}, niveles, {l: NIVELES_PNA[l][1] for l in niveles}, SUELO["umbral_mojado"],
                      CFG["sudestada_horas"], CFG["concepcion_alto"], MODELOS)
        dia_a_dia = diario.resumen(con, hoy, mej, estado)
    except Exception as e:
        con.rollback()
        print(f"[diario] {type(e).__name__}: {e}", file=sys.stderr)
    try:
        lluvia["dias"] = lluvia_por_dia(con, estado["lluvia"]["estado"] == "ok")
    except Exception as e:
        print(f"[lluvia por día] {type(e).__name__}: {e}", file=sys.stderr)
    ac = apr = pre = None
    try:
        pre = aprender.previstas(con, hoy)
    except Exception as e:
        print(f"[previstas] {type(e).__name__}: {e}", file=sys.stderr)
    try:
        ac = aprender.aciertos(con, hoy, niveles)
    except Exception as e:
        print(f"[aciertos] {type(e).__name__}: {e}", file=sys.stderr)
    if aj:
        try:
            apr = aprender.resumen(con, {**modelo, **MED}, hoy, aj)
            for f in apr["filas"]:
                f["suelo"] = None if f["suelo"] is None else puesto_suelo("propia", f["suelo"])
        except Exception as e:
            print(f"[aprendizaje] {type(e).__name__}: {e}", file=sys.stderr)
    informe, avisos_mod = None, []
    try:
        f = BASE / "modelo" / "informe.json"
        informe = json.loads(f.read_text(encoding="utf8")) if f.exists() else None
        diario.avisar(con, ahora().isoformat(timespec="minutes"), mej, informe, ac, estado)
        avisos_mod = diario.ultimos_avisos(con)
    except Exception as e:
        con.rollback()
        print(f"[avisos del modelo] {type(e).__name__}: {e}", file=sys.stderr)
    aviso = "omitido" if "--sin-avisos" in sys.argv else telegram(con, datos, pred, alerta, estado)
    medidos = con.execute("select desde, hasta, fecha, altura, dias from traslados order by fecha desc limit 8").fetchall()
    his = historia(con)
    con.close()
    txt = mensaje(datos, pred, alerta, estado)
    pna = datos["prefectura"]
    if pna:
        for x in pna.values():
            desde = (ahora() - timedelta(days=10)).strftime("%Y-%m-%dT%H:%M")
            x.pop("modelo", None)
            mismo = x.pop("mismo_medidor", None) or []
            serie = mismo if mismo and tuple(mismo[-1]) == tuple(x["obs"][-1]) else x["obs"]
            x.update(v24=variacion(serie, 24), v48=variacion(serie, 48),
                     obs=[o for o in x["obs"] if o[0] >= desde] or x["obs"][-1:])
    pron = datos["pronostico"]
    panel = {"generado": ahora().isoformat(timespec="minutes"), "alerta": alerta, "alturas": pna, "historia": his, "pred": pred,
             "lluvia": lluvia, "cuenca": {MODELOS[m]: v for m, v in pron["cuenca"].items()} if pron else None,
             "glofas": datos["glofas"], "sud": sud, "salto": datos["salto"], "comunicado": datos["comunicado"], "smn": datos["smn"], "arriba": datos["arriba"], "medidores": datos["medidores"], "esc_med": MED["escala"], "apartadas": datos["apartadas"], "ina": datos["ina"], "fuentes": estado,
             "aciertos": ac, "previstas": pre, "aprendizaje": apr, "diario": dia_a_dia, "por_aprobar": bool(informe and informe["recomienda"]),
             "nuevo_modelo": next((x for x in avisos_mod if x["tipo"] in ("mejora", "modelo") and x["t"] >= (ahora() - timedelta(days=3)).isoformat()), None), "suelo": resumen_suelo(datos, pred),
             "tiempos": {"tramos": SUELO["tiempos"], "medidos": medidos}, "umbrales": CFG["umbrales"],
             "uruguay": {"geo": GEO_URUGUAY, "lluvia": datos["lluvia_uruguay"]},
             "viento_region": datos["viento_region"], "viento_obs": datos["viento_obs"], "viento_plata": datos["viento_plata"],
             "concepcion_hora": datos["concepcion_hora"], "viento_hora": viento_horario(pron),
             "rios": json.loads((BASE / "modelo" / "rios.json").read_text())}
    js = json.dumps(panel, ensure_ascii=False).replace("<", "\\u003c")
    tmp = BASE / "panel.tmp"
    tmp.write_text((BASE / "plantilla.html").read_text(encoding="utf8").replace("/*DATOS*/null", js), encoding="utf8")
    os.replace(tmp, BASE / "panel.html")
    # Lo que lee el panel de control (web/control.html)
    (BASE / "estado.json").write_text(json.dumps({"generado": panel["generado"], "aciertos": ac and {k: ac[k] for k in ("dias", "desde", "lugares")},
        "ajuste": apr and apr["ajuste"], "diario": dia_a_dia, "informe": informe, "avisos": avisos_mod, "apagadas": control.ajustes()["apagadas"],
        "modelo": json.loads((BASE / "modelo" / "version.json").read_text(encoding="utf8")), "anterior": (BASE / "modelo" / "anterior" / "version.json").exists(),
        "fuentes": estado, "clave_avisos": CFG.get("vapid_publica"), "avisos_listos": bool(os.environ.get("VAPID_PRIVADA"))}, ensure_ascii=False), encoding="utf8")
    print(txt)
    print(f"\nTelegram: {aviso}. Panel: {BASE / 'panel.html'}")


if __name__ == "__main__":
    if sys.stdout is None:                           # tarea programada, sin ventana
        DATOS.mkdir(exist_ok=True)
        sys.stdout = sys.stderr = open(DATOS / "ultima_corrida.log", "w", encoding="utf8", buffering=1)
    for s in (sys.stdout, sys.stderr):
        if s:
            s.reconfigure(encoding="utf8", errors="replace")
    main()
