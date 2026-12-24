"""Aprendizaje diario: compara lo previsto con lo que pasó, corrige lo que sigue y busca a qué se debió el error.

La corrección es el error medio reciente de cada lugar y anticipación, con más peso para los últimos días (TAU) y
achicado cuando hay pocos casos (K). Cerca del alerta nunca baja la predicción. Los valores salieron de simular 26 años
día por día (modelo/validar_aprendizaje.py). Dejar que se reajusten solos los pesos de lluvia, viento, etc. empeoraba
las crecidas; por eso los factores se usan para explicar el error, no para corregir."""
import json, math
from datetime import date, timedelta
from pathlib import Path

TAU, K, TOPE = 20, 15, .5
LUGARES = ("ciudad", "boca")
ARRANQUE = Path(__file__).resolve().parent / "modelo" / "arranque.json"


def tablas(con):
    con.executescript("""
      create table if not exists factores(base, fecha, lluvia, wp, sp, wb, caudal, primary key(base,fecha));
      create table if not exists salto(t primary key, total, turbinado, vertido, cota);
      create table if not exists suelo(base, fecha, propia, uruguay, primary key(base,fecha));
      create table if not exists traslados(desde, hasta, fecha, altura, dias, primary key(desde,hasta,fecha));
      create table if not exists lluvia_prevista(base, fecha, estacion, mm, minimo, maximo, primary key(base,fecha,estacion));""")
    if "modelo" not in [c[1] for c in con.execute("pragma table_info(predicciones)")]:
        con.execute("alter table predicciones add column modelo")      # predicción antes de corregir
    if "suma" not in [c[1] for c in con.execute("pragma table_info(predicciones)")]:
        con.execute("alter table predicciones add column suma")        # lo sumado por la escala de los medidores
    con.commit()


def escala(con, lugar, hoy, minimo=3):
    """Cuánto más marca la Municipalidad que la referencia (Prefectura/INA) a la misma hora, y cuánto supera el máximo de
    las lecturas horarias a una lectura cualquiera del día (el modelo se entrenó casi siempre con una por día).
    Últimos 30 días; con menos de `minimo` casos no se corrige."""
    d0 = (date.fromisoformat(hoy) - timedelta(days=30)).isoformat()
    d = sorted(x for x, in con.execute("""select m.v-r.v from lecturas m join lecturas r on r.lugar=m.lugar and r.t=m.t and
        r.fuente='ref' where m.fuente='muni' and m.lugar=? and m.t>=?""", (lugar, d0)))
    e = [x for x, in con.execute("""select max(v)-avg(v) from lecturas where fuente='muni' and lugar=? and t>=? and t<?
        group by substr(t,1,10) having count(*)>=20""", (lugar, d0, hoy))]
    med = (d[len(d) // 2] + d[(len(d) - 1) // 2]) / 2 if len(d) >= minimo else 0
    return {"dif": round(max(-.3, min(.3, med)), 3), "pares": len(d),
            "extra": round(min(.2, sum(e) / len(e)), 3) if len(e) >= minimo else 0, "dias": len(e)}


def verificadas(con, hoy):
    """Última predicción de cada día de emisión contra el máximo medido, solo para días ya terminados."""
    sal = []
    for l in LUGARES:
        for b, f, cen, mod, mi, ma, v, su in con.execute("""
                select p.base, p.fecha, p.central, coalesce(p.modelo, p.central), p.minimo, p.maximo, a.v, p.suma
                from predicciones p
                join (select base b, max(emitida) e from predicciones group by base) u on u.b=p.base and u.e=p.emitida
                join (select substr(t,1,10) d, max(v) v from alturas where lugar=? group by d having count(*)>=12) a on a.d=p.fecha
                where p.lugar=? and p.fecha<? order by p.fecha, p.base""", (l, l, hoy)):
            sal.append({"lugar": l, "base": b, "fecha": f, "h": (date.fromisoformat(f) - date.fromisoformat(b)).days,
                        "central": cen, "modelo": mod, "real": v, "min": mi, "max": ma, "dentro": mi <= v <= ma, "suma": su})
    return sal


def previstas(con, hoy, dias=35):
    """Lo que el bot mostró, completo: la última predicción de cada día de emisión, con sus 7 días. No se borra al pasar el
    tiempo, para compararla con lo que pasó. h: días de anticipación."""
    d0, sal = (date.fromisoformat(hoy) - timedelta(days=dias)).isoformat(), {l: [] for l in LUGARES}
    for l, b, t, f, cen, mi, ma in con.execute("""select p.lugar, p.base, p.emitida, p.fecha, p.central, p.minimo, p.maximo from predicciones p
            join (select base b, max(emitida) e from predicciones group by base) u on u.b=p.base and u.e=p.emitida
            where p.base>=? order by p.fecha, p.base""", (d0,)):
        sal[l].append({"base": b, "emitida": t, "fecha": f, "h": (date.fromisoformat(f) - date.fromisoformat(b)).days,
                       "central": cen, "min": mi, "max": ma})
    return sal


TRAMOS = {"corto": (1, 3), "largo": (4, 7)}           # días de anticipación


def _cuenta(c):
    """Resumen de una lista de casos con real, previsto y dentro."""
    e = [x["real"] - x["previsto"] for x in c]
    return {"n": len(c), "dias": len({x["fecha"] for x in c}), "error": sum(map(abs, e)) / len(e), "sesgo": sum(e) / len(e),
            "sube": sum(x > 0 for x in e), "baja": sum(x < 0 for x in e), "dentro": sum(x["dentro"] for x in c)} if c else None


def aciertos(con, hoy, niveles):
    """Resultado real del bot: lo que mostró cada día (con corrección) contra el máximo medido. niveles: lugar -> alerta."""
    ver = [{**x, "previsto": x["central"]} for x in verificadas(con, hoy)]
    dias = sorted({x["fecha"] for x in ver}, reverse=True)
    sal = {"dias": len(dias), "desde": dias[-1] if dias else None, "lugares": {},
           "casos": [{k: x[k] for k in ("lugar", "fecha", "h", "previsto", "min", "max", "real", "dentro")}
                     for x in ver if x["fecha"] in dias[:7]]}
    for l in LUGARES:
        c = [x for x in ver if x["lugar"] == l]
        sal["lugares"][l] = {"alto_desde": round(niveles[l] - 1, 2), "alto": _cuenta([x for x in c if x["real"] >= niveles[l] - 1]),
                             **{t: _cuenta([x for x in c if a <= x["h"] <= z]) for t, (a, z) in TRAMOS.items()}}
    sal["lluvia"] = aciertos_lluvia(con, hoy)
    return sal


def aciertos_lluvia(con, hoy):
    """Lluvia prevista contra medida: promedio de las mismas estaciones, de 9 a 9 h. Pide 6 estaciones con dato."""
    c = [{"base": b, "fecha": f, "h": (date.fromisoformat(f) - date.fromisoformat(b)).days, "previsto": p, "min": mi, "max": ma,
          "real": r, "dentro": mi <= r <= ma, "estaciones": k} for b, f, p, mi, ma, r, k in con.execute("""
            select p.base, p.fecha, avg(p.mm), avg(p.minimo), avg(p.maximo), avg(l.mm), count(*) from lluvia_prevista p
            join lluvias l on l.estacion=p.estacion and l.fecha=p.fecha and l.mm is not null
            where p.fecha<=? group by p.base, p.fecha having count(*)>=6 order by p.fecha desc, p.base desc""", (hoy,))]
    dias = sorted({x["fecha"] for x in c}, reverse=True)[:7]
    return {"desde": con.execute("select min(base) from lluvia_prevista").fetchone()[0],
            **{t: _cuenta([x for x in c if a <= x["h"] <= z]) for t, (a, z) in TRAMOS.items()},
            "casos": [x for x in c if x["fecha"] in dias]}


def ajustes(con, hoy, extra={}):
    """Corrección en metros por lugar y días de anticipación. extra: lo que les faltaba a las predicciones hechas antes de
    compensar las lecturas horarias, para no corregirlo dos veces."""
    ver, ini = verificadas(con, hoy), json.loads(ARRANQUE.read_text(encoding="utf8"))
    hd, sal = date.fromisoformat(hoy), {}
    for l in LUGARES:
        sal[l] = {}
        for h in range(1, 8):
            e = [(x["fecha"], x["real"] - x["modelo"] - (extra.get(l, 0) if x["suma"] is None else 0)) for x in ver if x["lugar"] == l and x["h"] == h]
            corte = min((f for f, _ in e), default="9999")
            e += [(f, x) for f, x in ini[l][str(h)] if f < min(corte, hoy)]
            w = [math.exp(-(hd - date.fromisoformat(f)).days / TAU) for f, _ in e]
            c = sum(a * x for a, (_, x) in zip(w, e)) / (sum(w) + K)
            sal[l][h] = max(-TOPE, min(TOPE, c))
    return sal


def corregir(c, central, alerta):
    return max(c, 0.) if central >= alerta - 1 else c


def guardar_factores(con, base, filas, salto, t):
    con.executemany("insert or replace into factores values(?,?,?,?,?,?,?)", [(base, *f) for f in filas])
    if salto:
        con.execute("insert or replace into salto values(?,?,?,?,?)",
                    (t, salto["total"], salto["turbinado"], salto["vertido"], salto["cota"]))
    con.commit()


def explicar(con, modelo, x):
    """Cuántos metros del error vienen de que la lluvia, el viento o el caudal fueron distintos a lo pronosticado."""
    b0 = date.fromisoformat(x["base"])
    col = ("lluvia", "wp", "sp", "wb", "caudal")
    prev = {f: dict(zip(col, r)) for f, *r in con.execute("select fecha,lluvia,wp,sp,wb,caudal from factores where base=?", (x["base"],))}
    real = {}
    for n in range(-3, x["h"] + 1):
        d = b0 + timedelta(days=n)
        r = con.execute("select lluvia,wp,sp,wb,caudal from factores where fecha=? and base>? and base<=? order by base limit 1",
                        (d.isoformat(), d.isoformat(), (d + timedelta(days=3)).isoformat())).fetchone()
        real[d.isoformat()] = dict(zip(col, r)) if r else None
    boca = con.execute("select v from alturas where lugar='boca' and substr(t,1,10)<=? order by t desc limit 1", (x["base"],)).fetchone()
    M, h = modelo[f"{x['lugar']}_{x['h']}"], x["h"]
    F = lambda n: (b0 + timedelta(days=n)).isoformat()

    def vec(s):
        q = lambda n: s[F(n)]["caudal"]
        ll = lambda a, z: sum(s[F(n)]["lluvia"] for n in range(a, z + 1)) / 50
        v = {11: math.log1p(q(h)), 12: math.log1p(q(h - 1)), 13: math.log1p(q(h - 2)), 15: q(h) / 500, 16: q(h - 2) / 500,
             17: q(h) / 500 * max(0, boca[0] - 1.5), 18: ll(h - 1, h), 19: ll(h - 4, h - 2),
             21: s[F(h)]["wp"], 22: s[F(h - 1)]["wp"], 23: s[F(h)]["sp"], 24: s[F(h)]["wb"]}
        return v
    try:
        p, r = vec(prev), vec(real)
        aporte = lambda js: round(sum((r[j] - p[j]) * M["coef"][j] / M["desvio"][j] for j in js), 2)
        s = {"lluvia": aporte((18, 19)), "viento": aporte((21, 22, 23, 24)), "caudal": aporte((11, 12, 13, 15, 16, 17))}
    except (KeyError, TypeError):                    # falta algún día guardado
        return None
    s["resto"] = round(x["real"] - x["modelo"] - sum(s.values()), 2)
    return s


def cambio_salto(con, x):
    """Descarga de Salto Grande (m³/s) al emitir y el día previsto."""
    g = lambda d: con.execute("select avg(total) from salto where substr(t,1,10)=?", (d,)).fetchone()[0]
    a, b = g(x["base"]), g(x["fecha"])
    return [round(a), round(b)] if a and b else None


def suelo_al_emitir(con, x):
    """Humedad del suelo de la cuenca propia el día de la predicción (el valor más nuevo guardado para ese día)."""
    r = con.execute("select propia from suelo where fecha=? order by base desc limit 1", (x["base"],)).fetchone()
    return r[0] if r else None


def resumen(con, modelo, hoy, aj):
    """Lo que muestra el panel."""
    ver = verificadas(con, hoy)
    dias = sorted({x["fecha"] for x in ver}, reverse=True)[:7]
    filas = []
    for d in dias:
        for l in LUGARES:
            c = [x for x in ver if x["fecha"] == d and x["lugar"] == l]
            for x in ([min(c, key=lambda x: x["h"])] if c else []) + [y for y in c if y["h"] == 3 and min(z["h"] for z in c) != 3]:
                filas.append({**x, "error": round(x["real"] - x["central"], 2), "causas": explicar(con, modelo, x),
                              "salto": cambio_salto(con, x), "suelo": suelo_al_emitir(con, x)})
    m = lambda s: round(sum(s) / len(s), 2) if s else None
    return {"filas": filas, "casos": len(ver),
            "ajuste": {l: [round(aj[l][h], 2) for h in range(1, 8)] for l in LUGARES},
            "error": {l: {"con": m([abs(x["real"] - x["central"]) for x in ver if x["lugar"] == l]),
                          "sin": m([abs(x["real"] - x["modelo"]) for x in ver if x["lugar"] == l])} for l in LUGARES}}
