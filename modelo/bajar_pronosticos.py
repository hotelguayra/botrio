"""Pronósticos archivados de Open-Meteo: qué lluvia y viento se preveían 1 a 7 días antes de cada día, desde 2024.
Escribe datos_entrenamiento/pronosticos.json; si ya existe, solo agrega los días que faltan. ICON no llega a 7 días.
  {"lluvia"|"WP"|"SP"|"WB": {pronóstico: {"1".."7": {fecha: valor}}}}, con las mismas cuentas que entrenar.py
Se corre desde cualquier carpeta: python modelo/bajar_pronosticos.py"""
import json, math, sys, time, urllib.error, urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

ARCH = Path(__file__).resolve().parent / "datos_entrenamiento" / "pronosticos.json"
DESDE = {"gfs_seamless": "2024-01-20", "ecmwf_ifs025": "2024-02-10", "icon_seamless": "2024-01-20"}
LLUVIA = [(-32.05, -58.5), (-32.4, -58.75), (-32.75, -58.8), (-33.0, -58.6)]      # los mismos puntos que bot.py
BOCA, PLATA = [(-33.07, -58.42)], [(-34.7, -57.75)]
H = range(1, 8)
CLAVES = {"lluvia": ["lluvia"], "boca": ["WB"], "plata": ["WP", "SP"]}
RUMBOS = {"boca": [("WB", 135)], "plata": [("WP", 135), ("SP", 180)]}


def pedir(m, puntos, variables, a, b, celda="land"):
    u = ("https://previous-runs-api.open-meteo.com/v1/forecast?latitude=" + ",".join(str(p[0]) for p in puntos) + "&longitude="
         + ",".join(str(p[1]) for p in puntos) + "&hourly=" + ",".join(f"{v}_previous_day{h}" for v in variables for h in H)
         + f"&models={m}&start_date={a}&end_date={b}&timezone=America/Argentina/Buenos_Aires&cell_selection={celda}")
    for n in range(5):
        try:
            with urllib.request.urlopen(u, timeout=90) as f:
                r = json.loads(f.read())
            return [x["hourly"] for x in (r if isinstance(r, list) else [r])]
        except (urllib.error.URLError, TimeoutError) as e:
            if n == 4 or getattr(e, "code", 0) == 400:
                raise
            time.sleep(61 if getattr(e, "code", 0) == 429 else 5)     # 429: límite por minuto


def dias(tiempos, *series):
    """Agrupa por día; solo días con las 24 horas."""
    g = defaultdict(list)
    for t, *v in zip(tiempos, *series):
        g[t[:10]].append(v)
    return {d: x for d, x in g.items() if len(x) == 24 and all(None not in y for y in x)}


def empuje(x, rumbo):
    c = [v * math.cos(math.radians(a - rumbo)) for v, a in x]
    return sum(y * abs(y) / 100 for y in c) / len(c)


def grupo(k, m, hasta, viejo):
    """Un pronóstico y un grupo de puntos: {variable: {días antes: {fecha: valor}}} con los días que faltan."""
    hay = [d for x in viejo.get(CLAVES[k][0], {}).get(m, {}).values() for d in x]
    a, sal = date.fromisoformat(max(hay)) - timedelta(days=2) if hay else date.fromisoformat(DESDE[m]), defaultdict(lambda: defaultdict(dict))
    while a <= hasta:
        b = min(hasta, a + timedelta(days=179))
        x = pedir(m, LLUVIA, ["precipitation"], a, b) if k == "lluvia" else pedir(
            m, BOCA if k == "boca" else PLATA, ["wind_speed_10m", "wind_direction_10m"], a, b, "land" if k == "boca" else "nearest")
        for h in H:
            if k == "lluvia":
                p = [dias(y["time"], y[f"precipitation_previous_day{h}"]) for y in x]
                for d in set.intersection(*(set(y) for y in p)):
                    sal["lluvia"][str(h)][d] = round(sum(max(0, z[0]) for y in p for z in y[d]) / len(p), 2)
            else:
                for d, v in dias(x[0]["time"], x[0][f"wind_speed_10m_previous_day{h}"], x[0][f"wind_direction_10m_previous_day{h}"]).items():
                    for c, rumbo in RUMBOS[k]:
                        sal[c][str(h)][d] = round(empuje(v, rumbo), 2)
        a = b + timedelta(days=1)
    print(k, m, "listo", flush=True)
    return m, sal


def main(hasta):
    sal = json.loads(ARCH.read_text(encoding="utf8")) if ARCH.exists() else {}
    with ThreadPoolExecutor(3) as p:                 # de a tres: Open-Meteo limita por minuto
        for m, x in p.map(lambda a: grupo(*a, hasta, sal), [(k, m) for k in CLAVES for m in DESDE]):
            for c, y in x.items():
                for h, z in y.items():
                    sal.setdefault(c, {}).setdefault(m, {}).setdefault(h, {}).update(z)
    orden = {k: {m: {h: dict(sorted(z.items())) for h, z in y.items()} for m, y in x.items()} for k, x in sal.items()}
    tmp = ARCH.with_suffix(".tmp"); tmp.write_text(json.dumps(orden, separators=(",", ":")), encoding="utf8"); tmp.replace(ARCH)


if __name__ == "__main__":
    main(date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 else date.today() - timedelta(days=1))
