"""Diario del bot: anota con qué hizo cada predicción, qué pasó al cerrar cada día y prueba mejoras sin mostrarlas.

Una mejora "en prueba" se calcula y se guarda en cada corrida, pero el panel sigue con la predicción de siempre. Pasa a usarse
sola con DIAS días comparados si baja el error y no empeora con el río alto; si después empeora, vuelve atrás sola, porque la
decisión se toma de nuevo en cada corrida con los últimos VENTANA días. No toca los pesos de lluvia, viento y caudal."""
import hashlib, json, os
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

import aprender

LUGARES, NOMBRE = aprender.LUGARES, {"ciudad": "Ciudad", "boca": "Boca"}
DIAS, VENTANA, DIAS_ALTO, META = 30, 60, 5, .8     # días para aprobar, memoria, días con río alto para usarla cerca del alerta, aciertos del rango
K_PESOS, K_LLUVIA, K_RANGO = 30, 60, 20             # cuánto cuesta alejarse de "no cambiar nada" (casos, mm, días)
VARIANTES = {"pesos": "Dar más peso al pronóstico que viene acertando", "lluvia": "Corregir la lluvia prevista",
             "rango": "Ajustar el ancho del rango"}
BASE = Path(__file__).resolve().parent
tramo = lambda h: "corto" if h <= 3 else "largo"
mas = lambda d, n: (date.fromisoformat(d) + timedelta(days=n)).isoformat()
dif = lambda a, b: (date.fromisoformat(a) - date.fromisoformat(b)).days
prom = lambda s: sum(s) / len(s)


def tablas(con):
    con.executescript("""
      create table if not exists entradas(dia, foto, emitida, base, version, datos, primary key(dia,foto));
      create table if not exists pruebas(base, lugar, fecha, variante, h, central, minimo, maximo, primary key(base,lugar,fecha,variante));
      create table if not exists diario(fecha primary key, actualizado, datos);
      create table if not exists fallas(dia, fuente, estado, veces, primary key(dia,fuente,estado));
      create table if not exists descartadas(lugar, t, v, motivo, primary key(lugar,t));
      create table if not exists viento_medido(t primary key, vel, raf, dir);
      create table if not exists viento_dia(fecha primary key, plata, boca);
      create table if not exists avisos_modelo(id primary key, t, tipo, texto, accion, notificar, enviado);
      create table if not exists memoria(clave primary key, valor);""")
    con.commit()


def version():
    """Huella de los archivos del modelo, para saber con cuál se hizo cada predicción."""
    h = hashlib.sha1()
    for f in ("modelo", "medidores", "libres", "suelo", "arranque"):
        h.update((BASE / "modelo" / f"{f}.json").read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()[:8] + ("+" + os.environ["GITHUB_SHA"][:7] if os.environ.get("GITHUB_SHA") else "")


# ---------------------------------------------------------------- anotar
def lluvia_por_pronostico(pron, t, modelos, estaciones):
    """Lluvia prevista por cada pronóstico y estación, en días de 9 a 9 h. A la mañana incluye el que recién empieza."""
    idx, sal = {x: i for i, x in enumerate(pron["horas_est"])}, {m: {} for m in modelos}
    for h in range(1, 8):
        ini = datetime.combine(t.date() + timedelta(days=h - 1), datetime.min.time()) + timedelta(hours=9)
        i = idx.get((ini + timedelta(hours=1)).strftime("%Y-%m-%dT%H:00"))
        if i is None or t - ini > timedelta(hours=2):
            continue
        for m in modelos:
            x = {}
            for red, nom, *_ in estaciones:
                v = pron["estaciones"][nom][m][i:i + 24]
                if len(v) == 24 and None not in v:
                    x[red] = round(sum(max(0, y) for y in v), 1)
            if x:
                sal[m][mas(t.date().isoformat(), h)] = x
    return sal


def anotar(con, t, entradas, pruebas, base, datos, estado, modelos, estaciones, umbrales):
    """Lo de cada corrida. Dos fotos por día: la primera desde las 9 h (siempre a la misma hora) y la última."""
    hoy = t.date().isoformat()
    con.executemany("insert into fallas values(?,?,?,1) on conflict do update set veces=veces+1",
                    [(hoy, k, e["estado"]) for k, e in estado.items() if e["estado"] != "ok" and not e["estado"].startswith("reemplazo")])
    con.executemany("insert or ignore into descartadas values(?,?,?,?)", [(x["lugar"], x["t"], x["v"], x["motivo"]) for x in datos["apartadas"]])
    con.executemany("insert or replace into viento_medido values(?,?,?,?)", [(x["t"], x["vel"], x["raf"], x["dir"]) for x in datos["viento_obs"] or []])
    pron = datos["pronostico"]
    if pron:                                         # horas de sudestada de los días ya pasados: valor del medio de los pronósticos
        horas = {}
        for lugar, (punto, umbral) in umbrales.items():
            for m in modelos:
                s, g = pron["viento"][m][punto], defaultdict(list)
                for x, v, a in zip(pron["horas_viento"], s["vel"], s["dir"]):
                    g[x[:10]].append(None if v is None or a is None else 90 <= a <= 180 and v >= umbral)
                for d, x in g.items():
                    if d < hoy and len(x) == 24 and None not in x:
                        horas.setdefault(d, {}).setdefault(lugar, []).append(sum(x))
        medio = lambda x: sorted(x)[len(x) // 2] if x else None
        con.executemany("insert or replace into viento_dia values(?,?,?)", [(d, medio(x.get("plata")), medio(x.get("boca"))) for d, x in horas.items()])
    if entradas:
        entradas = {**entradas, "salto": datos["salto"], "fuentes": {k: e["estado"] for k, e in estado.items() if e["estado"] != "ok"},
                    "lluvia_est": lluvia_por_pronostico(pron, t, modelos, estaciones)}
        fila = (t.isoformat(timespec="minutes"), base, version(), json.dumps(entradas, ensure_ascii=False, separators=(",", ":")))
        con.execute("insert or replace into entradas values(?,'ultima',?,?,?,?)", (hoy, *fila))
        if t.hour >= 9:
            con.execute("insert or ignore into entradas values(?,'manana',?,?,?,?)", (hoy, *fila))
        con.executemany("insert or replace into pruebas values(?,?,?,?,?,?,?,?)", [(base, *p) for p in pruebas])
    con.commit()


# ---------------------------------------------------------------- mejoras en prueba
def reales(con, hoy):
    """Máximo medido de cada día terminado, con 12 lecturas o más."""
    return {l: dict(con.execute("""select substr(t,1,10) d, max(v) from alturas where lugar=? and substr(t,1,10)<? group by d
        having count(*)>=12""", (l, hoy))) for l in LUGARES}


def fotos(con, desde):
    """Última foto de cada día de emisión (base): base -> datos."""
    return {b: json.loads(x) for b, x in con.execute("select base, datos from entradas where foto='ultima' and base>=? order by emitida", (desde,))}


def evaluar(con, hoy, niveles, real=None, apagadas=()):
    """Cada mejora contra la predicción de siempre, en los mismos casos de los últimos VENTANA días."""
    real, c = real or reales(con, hoy), defaultdict(dict)
    for b, l, f, var, ce, mi, ma in con.execute("select base,lugar,fecha,variante,central,minimo,maximo from pruebas where fecha>=? and fecha<?",
                                                (mas(hoy, -VENTANA), hoy)):
        if f in real[l]:
            c[l, b, f][var] = (ce, mi, ma)
    sal = {}
    for l in LUGARES:
        sal[l] = {}
        for var in VARIANTES:
            x = [(f, real[l][f], v["base"], v[var]) for (l2, _, f), v in c.items() if l2 == l and "base" in v and var in v]
            alto = [y for y in x if y[1] >= niveles[l] - 1]
            r = {"dias": len({y[0] for y in x}), "casos": len(x), "dias_alto": len({y[0] for y in alto}), "activa": False, "cerca_alerta": False}
            if x:
                err = lambda z, i: prom([abs(y[1] - y[i][0]) for y in z])
                den = lambda z, i: prom([y[i][1] <= y[1] <= y[i][2] for y in z])
                if var == "rango":
                    a, n = den(x, 2), den(x, 3)
                    ok = abs(n - META) <= abs(a - META) - .03
                    ok_alto = not alto or den(alto, 3) >= den(alto, 2)
                else:
                    a, n = err(x, 2), err(x, 3)
                    ok = n < a * .98                 # menos de 2% es ruido
                    ok_alto = not alto or err(alto, 3) <= err(alto, 2)
                r.update(antes=round(a, 3), con=round(n, 3), activa=r["dias"] >= DIAS and ok and ok_alto)
                r["cerca_alerta"] = r["activa"] and r["dias_alto"] >= DIAS_ALTO
            if var in apagadas:                      # apagada desde el panel de control: se sigue probando, pero no se usa
                r.update(activa=False, cerca_alerta=False, apagada=True)
            sal[l][var] = r
        a, b = sal[l]["pesos"], sal[l]["lluvia"]     # las dos mueven el valor central y se probaron por separado: queda la mejor
        if a["activa"] and b["activa"]:
            (a if a["con"] > b["con"] else b).update(activa=False, cerca_alerta=False)
    return sal


def preparar(con, hoy, niveles, modelos, apagadas=()):
    """Lo aprendido hasta hoy con días terminados. Sin casos, todo queda en "no cambiar nada"."""
    real, desde = reales(con, hoy), mas(hoy, -VENTANA)
    est = {"pesos": {}, "lluvia": {}, "rango": {}, "niveles": niveles, "evaluacion": evaluar(con, hoy, niveles, real, apagadas)}
    e, F = defaultdict(list), fotos(con, desde)
    for b, x in F.items():
        for l in LUGARES:
            for f, d in x["detalle"][l].items():
                if f in real[l]:
                    for m in modelos:
                        e[l, tramo(d["h"]), m].append(abs(real[l][f] - d["pronosticos"][m]))
    for l in LUGARES:
        for t in ("corto", "largo"):
            todos = [y for m in modelos for y in e[l, t, m]]
            if not todos:
                est["pesos"][l, t] = {m: 1 / len(modelos) for m in modelos}
                continue
            g = max(prom(todos), .01)
            w = {m: ((sum(e[l, t, m]) + K_PESOS * g) / (len(e[l, t, m]) + K_PESOS)) ** -2 for m in modelos}
            est["pesos"][l, t] = {m: v / sum(w.values()) for m, v in w.items()}
    ll = defaultdict(lambda: defaultdict(list))      # tramo -> día -> (previsto, medido); cada día pesa una vez
    for b, f, p, r in con.execute("""select p.base, p.fecha, avg(p.mm), avg(l.mm) from lluvia_prevista p join lluvias l on l.estacion=p.estacion
            and l.fecha=p.fecha and l.mm is not null where p.fecha<=? and p.fecha>=? group by p.base, p.fecha having count(*)>=6""", (hoy, desde)):
        ll[tramo(dif(f, b))][f].append((p, r))
    for t in ("corto", "largo"):
        p, r = (sum(prom([y[i] for y in x]) for x in ll[t].values()) for i in (0, 1))
        est["lluvia"][t] = max(.6, min(1.5, (r + K_LLUVIA) / (p + K_LLUVIA)))
    z = defaultdict(list)
    for l, f, h, ce, mi, ma in con.execute("select lugar,fecha,h,central,minimo,maximo from pruebas where variante='base' and fecha>=? and fecha<?", (desde, hoy)):
        if f in real[l]:
            d = real[l][f] - ce
            z[l, tramo(h)].append((f, abs(d) / max(ma - ce if d > 0 else ce - mi, .02)))
    for l in LUGARES:
        for t in ("corto", "largo"):
            x = sorted(y for _, y in z[l, t])
            n = len({f for f, _ in z[l, t]})
            q = x[min(len(x) - 1, int(META * len(x)))] if x else 1
            est["rango"][l, t] = max(.7, min(1.6, (n * q + K_RANGO) / (n + K_RANGO)))
    return est


def variantes(est, lugar, h, central, lo, hi, pronosticos, lluvia):
    """La predicción de siempre y cada mejora. pronosticos: altura según GFS, ECMWF e ICON. lluvia: metros que aporta la
    lluvia prevista a 1-3 y a 4-7 días. Cerca del alerta ninguna baja la predicción ni achica el rango."""
    t, cerca = tramo(h), central >= est["niveles"][lugar] - 1
    d = {"pesos": sum(est["pesos"][lugar, t][m] * v for m, v in pronosticos.items()) - prom(pronosticos.values()),
         "lluvia": sum((est["lluvia"][k] - 1) * v for k, v in lluvia.items())}
    if cerca:
        d = {k: max(0., v) for k, v in d.items()}
    k = est["rango"][lugar, t]
    k = max(1., k) if cerca else k
    sal = {"base": (central, lo, hi), **{n: (central + v, lo + v, hi + v) for n, v in d.items()}}
    sal["rango"] = (central, central - k * (central - lo), central + k * (hi - central))
    # qué se usa de verdad: las aprobadas; cerca del alerta, solo si además se probaron con río alto
    usa = lambda n: est["evaluacion"][lugar][n]["cerca_alerta" if cerca else "activa"]
    corre = next((d[n] for n in ("pesos", "lluvia") if usa(n)), 0.)
    return sal, corre, k if usa("rango") else 1.


# ---------------------------------------------------------------- cierre de cada día
def _mejor(errores, minimo):
    """El pronóstico con menor error, solo si le saca una diferencia clara al segundo."""
    o = sorted((prom(v), m) for m, v in errores.items() if v)
    return o[0][1] if len(o) > 1 and o[1][0] - o[0][0] >= minimo else None


def cerrar(con, hoy, modelo, niveles, evac, umbral_suelo, horas_sud, concepcion_alto, modelos):
    """Anota cada día terminado. Los últimos 4 se rehacen (la lluvia medida llega tarde); después no se tocan más."""
    real, ver = reales(con, hoy), aprender.verificadas(con, hoy)
    hechos, F = {f for f, in con.execute("select fecha from diario")}, fotos(con, mas(hoy, -45))
    man = {b: json.loads(x) for b, x in con.execute("select dia, datos from entradas where foto='manana' and dia>=?", (mas(hoy, -45),))}
    uno = lambda q, *a: (con.execute(q, a).fetchone() or [None])[0]
    for f in sorted(set(real["ciudad"]) | set(real["boca"])):
        if f < mas(hoy, -35) or (f in hechos and f < mas(hoy, -4)):
            continue
        d = {"lugares": {}, "eventos": []}
        for l in LUGARES:
            if f not in real[l]:
                continue
            c = sorted((x for x in ver if x["lugar"] == l and x["fecha"] == f), key=lambda x: x["h"])
            t = uno("select t from alturas where lugar=? and substr(t,1,10)=? order by v desc, t limit 1", l, f)
            e = {m: [] for m in modelos}
            for x in F.values():
                q = x["detalle"][l].get(f)
                for m in modelos if q else ():
                    e[m].append(abs(real[l][f] - q["pronosticos"][m]))
            ref = min(c, key=lambda x: (abs(x["h"] - 3), x["h"])) if c else None
            d["lugares"][l] = {"max": real[l][f], "hora": t[11:16],
                "errores": {x["h"]: {"dijo": x["central"], "error": round(x["real"] - x["central"], 2), "dentro": x["dentro"]} for x in c},
                "ref": ref and ref["h"], "causas": ref and aprender.explicar(con, modelo, ref), "salto": ref and aprender.cambio_salto(con, ref),
                "pronosticos": {modelos[m]: round(prom(v), 3) for m, v in e.items() if v},
                "mejor": (lambda m: modelos[m] if m else None)(_mejor(e, .03))}
        mm = {e: v for e, v in con.execute("select estacion, mm from lluvias where fecha=? and mm is not null", (f,))}
        d["lluvia"] = {"medida": round(prom(mm.values()), 1) if len(mm) >= 6 else None, "estaciones": len(mm)}
        if len(mm) >= 6:                             # quién acertó la lluvia: el pronóstico de la mañana más cercana
            for b in sorted((b for b in man if b < f), reverse=True):
                e = {}
                for m in modelos:
                    p = man[b]["lluvia_est"][m].get(f) or {}
                    com = [k for k in p if k in mm]
                    if len(com) >= 6:
                        e[m] = [abs(prom([p[k] for k in com]) - prom([mm[k] for k in com]))]
                if e:
                    q = _mejor(e, 3)
                    d["lluvia"].update(h=dif(f, b), errores={modelos[m]: round(v[0], 1) for m, v in e.items()}, mejor=modelos[q] if q else None)
                    break
        for l in d["lugares"]:
            v = d["lugares"][l]["max"]
            for ok, n in ((v >= evac[l], "sobre evacuación"), (v >= niveles[l], "sobre el alerta"), (v >= niveles[l] - 1, "río alto")):
                if ok:
                    d["eventos"].append(f"{NOMBRE[l]}: {n}")
                    break
        cdu = uno("select max(v) from alturas where lugar='concepcion' and substr(t,1,10)=?", f)
        if (cdu or 0) >= concepcion_alto or real["boca"].get(f, 0) >= niveles["boca"] - .5:
            d["eventos"].append("Uruguay alto")
        v = con.execute("select plata, boca from viento_dia where fecha=?", (f,)).fetchone()
        if v and max(x or 0 for x in v) >= horas_sud:
            d["eventos"].append("sudestada (según los modelos de viento)")
        s = uno("select propia from suelo where fecha=? order by base desc limit 1", f)
        if s is not None and s >= umbral_suelo:
            d["eventos"].append("suelo mojado")
        if (d["lluvia"]["medida"] or 0) >= 40:
            d["eventos"].append("lluvia fuerte en la cuenca")
        n = uno("select count(*) from corridas where substr(t,1,10)=?", f)
        d["corridas"] = n
        d["fallas"] = {a: b for a, b in con.execute("select fuente, sum(veces) from fallas where dia=? group by fuente", (f,))}
        d["descartadas"] = uno("select count(*) from descartadas where substr(t,1,10)=?", f)
        con.execute("insert or replace into diario values(?,?,?)", (f, hoy, json.dumps(d, ensure_ascii=False)))
    con.commit()


def frase(d):
    """Lo aprendido ese día, en palabras."""
    m = lambda x: f"{x:.2f}".replace(".", ",")
    s = []
    for l, x in d["lugares"].items():
        if not x["errores"]:
            continue
        h = x["ref"]
        r = x["errores"][str(h)]
        cm = round(abs(r["error"]) * 100)
        cola = "casi justo" if cm <= 5 else f"{cm} cm {'más' if r['error'] > 0 else 'menos'} de lo que dijo"
        t = f"{NOMBRE[l]}: {h} {'día' if h == 1 else 'días'} antes dijo {m(r['dijo'])} m y fue {m(x['max'])} m, {cola}."
        c = x["causas"]
        if c and cm > 5:
            k, v = max(c.items(), key=lambda y: y[1] if r["error"] > 0 else -y[1])
            if abs(v) >= .03:
                t += " Lo que más influyó: " + {"lluvia": "la lluvia", "viento": "el viento", "caudal": "el caudal previsto"}.get(k, "algo que el bot todavía no explica") + "."
        if x["mejor"]:
            t += f" Con {x['mejor']} se acercó más."
        s.append(t)
    if d["lluvia"].get("mejor"):
        s.append(f"Lluvia: el que más se acercó fue {d['lluvia']['mejor']}.")
    return s


def avisar(con, t, est, informe, ac, fuentes):
    """Avisos para quien maneja el bot. Cada uno sale una sola vez: `memoria` guarda cómo estaba todo la última vez."""
    viejo, nuevo, sal = dict(con.execute("select clave, valor from memoria")), {}, []
    def cambio(clave, valor, inicial):
        nuevo[clave] = str(valor)
        return viejo.get(clave, str(inicial)) != str(valor)
    for v, nom in VARIANTES.items() if est else ():
        for l in LUGARES:
            x = est["evaluacion"][l][v]
            if cambio(f"mejora {v} {l}", x["activa"], False) and not x.get("apagada"):
                sal.append(("mejora", f"{NOMBRE[l]}: {'empezó a usar' if x['activa'] else 'dejó de usar'} la mejora \"{nom.lower()}\", "
                            + ("porque viene acertando más." if x["activa"] else "porque ya no acierta más."), 0, 1))
    if informe and cambio("informe", informe["id"], ""):
        sal.append({"aplicar": ("modelo", "Ya está en uso el modelo nuevo.", 0, 1), "volver": ("modelo", "Volvió a usarse el modelo anterior.", 0, 1)}.get(
            informe["accion"], ("informe", "Hay un modelo mejor para aprobar.", 1, 1) if informe["recomienda"] else
            ("informe", "Salió el informe del modelo: no hay que hacer nada.", 0, 0)))
    if ac:
        dias = ac["dias"]
        if cambio("confianza", dias >= 21, False) and dias >= 21:
            sal.append(("confianza", "Ya hay 21 días comparados: se puede ver si el bot es confiable.", 0, 1))
    ayer = con.execute("select fecha, datos from diario order by fecha desc limit 1").fetchone()
    if ayer:
        d = json.loads(ayer[1])
        for k in fuentes:
            mal = (d["corridas"] or 0) >= 10 and d["fallas"].get(k, 0) >= .9 * d["corridas"]
            if cambio(f"fuente {k}", mal, False) and mal:
                sal.append(("fuente", f"El {ayer[0][8:]}/{ayer[0][5:7]} no respondió en todo el día: {fuentes[k]['nombre'].split(':')[0]}.", 0, 0))
    con.executemany("insert or ignore into avisos_modelo values(?,?,?,?,?,?,null)", [(f"{t} {i}", t, *x) for i, x in enumerate(sal)])
    con.executemany("insert or replace into memoria values(?,?)", nuevo.items())
    con.commit()


def ultimos_avisos(con, n=20):
    return [dict(zip(("t", "tipo", "texto", "accion"), x)) for x in con.execute("select t,tipo,texto,accion from avisos_modelo order by t desc, id desc limit ?", (n,))]


def resumen(con, hoy, est, fuentes, dias=14):
    """Lo que muestra el panel."""
    filas = []
    for f, x in con.execute("select fecha, datos from diario order by fecha desc limit ?", (dias,)):
        d = json.loads(x)
        filas.append({"fecha": f, "medido": {l: [v["max"], v["hora"]] for l, v in d["lugares"].items()}, "lluvia": d["lluvia"]["medida"],
                      "frases": frase(d), "eventos": d["eventos"], "descartadas": d["descartadas"],
                      "fallas": [fuentes[k]["nombre"].split(":")[0] for k, n in d["fallas"].items() if k in fuentes and n * 4 >= (d["corridas"] or 1)]})
    return {"filas": filas, "meta": DIAS, "pruebas": [{"nombre": n, "clave": v, "lugares": {l: est["evaluacion"][l][v] for l in LUGARES}}
                                                      for v, n in VARIANTES.items()] if est else []}
