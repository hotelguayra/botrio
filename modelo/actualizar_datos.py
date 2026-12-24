"""Junta los días posteriores al entrenamiento original (12/12/2026) en datos_entrenamiento/nuevos.json, que entrenar.py suma solo.
Alturas: del historial del bot, llevadas a la escala de Prefectura con la que se entrenó. Lluvia, viento, caudal y suelo: las
mismas fuentes de siempre (al empalmar, los días en común dieron idénticos). Vuelve a pedir los últimos 45 días, que se revisan.
Uso: python modelo/actualizar_datos.py datos/historial.sqlite"""
import json, math, sqlite3, sys, time, urllib.parse, urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE.parent))
import aprender
DATOS, INICIO = BASE / "datos_entrenamiento", date(2026, 12, 13)
ARCH = DATOS / "nuevos.json"
P_LLUVIA = [(-32.05, -58.5), (-32.4, -58.75), (-32.75, -58.8), (-33.0, -58.6)]
dia = lambda d: d.isoformat()


def bajar(sitio, puntos, **q):
    q = dict(q, latitude=",".join(str(p[0]) for p in puntos), longitude=",".join(str(p[1]) for p in puntos), timezone="America/Argentina/Buenos_Aires")
    for n in range(4):
        try:
            with urllib.request.urlopen(sitio + "?" + urllib.parse.urlencode(q, safe=",/"), timeout=60) as f:
                r = json.loads(f.read())
            return r if isinstance(r, list) else [r]
        except OSError as e:
            if n == 3:
                raise
            time.sleep(61 if getattr(e, "code", 0) == 429 else 5)


def clima(a, b):
    ar, ab = "https://archive-api.open-meteo.com/v1/archive", dict(start_date=dia(a), end_date=dia(b))
    ps = [(x["lat"], x["lon"]) for x in json.loads((DATOS / "suelo.json").read_text(encoding="utf8"))]
    with ThreadPoolExecutor(4) as p:
        ll = p.submit(bajar, ar, P_LLUVIA, daily="precipitation_sum", **ab)
        vi = p.submit(bajar, ar, [(-34.7, -57.9), (-33.07, -58.42)], hourly="wind_speed_10m,wind_direction_10m", **ab)
        qq = p.submit(bajar, "https://flood-api.open-meteo.com/v1/flood", [(-33.01, -58.52)], daily="river_discharge", **ab)
        su = p.submit(bajar, ar, ps, daily="soil_moisture_0_to_100cm_mean", **ab)
        ll, vi, qq, su = (x.result() for x in (ll, vi, qq, su))
    d = lambda x, v: {t: y for t, y in zip(x["daily"]["time"], x["daily"][v]) if y is not None}
    sal = {"caudal": d(qq[0], "river_discharge"), "suelo": [d(x, "soil_moisture_0_to_100cm_mean") for x in su]}
    ll = [d(x, "precipitation_sum") for x in ll]
    sal["lluvia"] = {f: sum(x[f] for x in ll) / len(ll) for f in ll[0] if all(f in x for x in ll)}
    for (claves, x) in ((("WP", "SP"), vi[0]), (("WB", "SB"), vi[1])):
        g = defaultdict(list)
        for t, v, a_ in zip(x["hourly"]["time"], x["hourly"]["wind_speed_10m"], x["hourly"]["wind_direction_10m"]):
            if v is not None and a_ is not None:
                g[t[:10]].append((v, a_))
        for k, rumbo in zip(claves, (135, 180)):
            c = {f: [v * math.cos(math.radians(q - rumbo)) for v, q in y] for f, y in g.items() if len(y) == 24}
            sal[k] = {f: sum(z * abs(z) / 100 for z in y) / 24 for f, y in c.items()}
    return sal


def alturas(con, a, hoy):
    """Ciudad y Boca: [máximo, última] de cada día en la escala del entrenamiento. Los demás puertos: última lectura."""
    sal = {}
    for l in aprender.LUGARES:
        e, sal[l] = aprender.escala(con, l, hoy), {}
        for fuente, minimo in (("ref", 1), ("muni", 12)):        # manda la Municipalidad, si el día está completo
            for f, mx, n, ult in con.execute("""select substr(t,1,10) f, max(v), count(*), (select v from lecturas b where b.fuente=a.fuente
                    and b.lugar=a.lugar and substr(b.t,1,10)=substr(a.t,1,10) order by t desc limit 1) from lecturas a
                    where fuente=? and lugar=? and t>=? and t<? group by f""", (fuente, l, dia(a), hoy)):
                if n >= minimo:
                    sal[l][f] = [mx, ult] if fuente == "ref" else [round(mx - e["dif"] - e["extra"], 3), round(ult - e["dif"], 3)]
    for l in ("concordia", "concepcion", "libres", "rp39", "rn130"):
        sal[l] = {t[:10]: v for t, v in con.execute("select t, v from alturas where lugar=? and t>=? and t<? order by t", (l, dia(a), hoy))}
    return sal


def main(historial, hoy=None):
    hoy = hoy or date.today()
    viejo = json.loads(ARCH.read_text(encoding="utf8")) if ARCH.exists() else {}
    a = max(INICIO, min(hoy - timedelta(days=45), date.fromisoformat(viejo["hasta"]))) if viejo else INICIO      # sin dejar huecos
    if not Path(historial).is_file():
        sys.exit(f"No existe {historial}")
    con = sqlite3.connect(historial)
    nuevo = {**clima(a, hoy - timedelta(days=1)), **alturas(con, a, dia(hoy))}
    con.close()
    for k, v in nuevo.items():
        if k == "suelo":
            viejo[k] = [{**x, **y} for x, y in zip(viejo.get(k) or [{}] * len(v), v)]
        else:
            viejo[k] = {**viejo.get(k, {}), **v}
    # Hasta el último día con todo el clima, sin huecos
    f = INICIO
    while all(dia(f) in viejo[k] for k in ("lluvia", "caudal", "WP", "SP", "WB", "SB")) and all(dia(f) in x for x in viejo["suelo"]):
        f += timedelta(days=1)
    viejo["hasta"] = dia(f - timedelta(days=1))
    ARCH.write_text(json.dumps(viejo, separators=(",", ":"), sort_keys=True), encoding="utf8")
    print(f"Datos nuevos hasta {viejo['hasta']}: {len(viejo['ciudad'])} días de la ciudad, {len(viejo['boca'])} de la Boca")


if __name__ == "__main__":
    main(sys.argv[1])
