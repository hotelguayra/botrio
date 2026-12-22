"""Cuánto tarda cada crecida en pasar de un puerto a otro: busca los picos de cada puerto y los empareja.
Solo biblioteca estándar: lo usan el bot (alturas nuevas) y modelo/medir_suelo.py (historial desde 2000)."""
from datetime import date, timedelta

TRAMOS = [("libres", "concordia", 8), ("concordia", "concepcion", 5), ("concepcion", "boca", 5),
          ("rn130", "rp39", 6), ("rp39", "ciudad", 6)]   # días máximos de espera
SUBA_MIN = {"libres": 1., "concordia": 1., "concepcion": .6, "boca": .4, "rn130": 1., "rp39": 1.5, "ciudad": .4}


def picos(serie, lugar, margen=4):
    """serie: {fecha: altura diaria}. Pico = máximo entre `margen` días antes y después, tras subir SUBA_MIN en 10 días.
    Sin los días siguientes completos no se da por terminado."""
    sal = []
    for f in sorted(serie):
        d = date.fromisoformat(f)
        g = lambda a, b: [serie[x] for x in ((d + timedelta(days=n)).isoformat() for n in range(a, b + 1)) if x in serie]
        antes, desp, v = g(-margen, -1), g(1, margen), serie[f]
        if len(antes) < margen - 1 or len(desp) < margen - 1:
            continue
        if v > max(antes) and v >= max(desp) and v - min(g(-10, -1)) >= SUBA_MIN[lugar]:
            sal.append((f, v))
    return sal


def traslados(series):
    """Lista de (desde, hasta, fecha del pico, altura, días que tardó en llegar)."""
    sal = []
    for a, b, tope in TRAMOS:
        pb = picos(series.get(b, {}), b)
        for f, v in picos(series.get(a, {}), a):
            n = [(date.fromisoformat(x) - date.fromisoformat(f)).days for x, _ in pb]
            n = [x for x in n if 0 <= x <= tope]
            if n:
                sal.append((a, b, f, v, min(n)))
    return sal
