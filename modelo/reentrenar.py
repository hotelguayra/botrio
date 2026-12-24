"""Reentrena con lo que el bot fue anotando y compara con el modelo en uso. No cambia nada si no se le pide.
  python modelo/reentrenar.py datos/historial.sqlite                 actualiza datos, compara y escribe informe.md
  python modelo/reentrenar.py datos/historial.sqlite --aplicar       además reemplaza los archivos del modelo
  --peso 8     cuánto pesan los días de río alto (el modelo en uso: 4)      --sin-bajar   usa los datos ya bajados"""
import argparse, json, math, shutil, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

BASE = Path(__file__).resolve().parent
PESOS = (4, 8, 16)
SALIDAS = ("modelo", "arranque", "libres", "medidores", "suelo")
prom = lambda s: sum(s) / len(s)


def correr(carpeta, *a):
    r = subprocess.run([sys.executable, *map(str, a)], cwd=carpeta, capture_output=True, text=True, encoding="utf8", errors="replace",
                       env={**__import__("os").environ, "PYTHONIOENCODING": "utf8", "OPENBLAS_NUM_THREADS": "1"})
    if r.returncode:
        sys.exit(f"Falló {a[0]}:\n{r.stdout[-1500:]}\n{r.stderr[-1500:]}")
    return r.stdout


def entrenar(tmp, peso):
    """Corre toda la cadena en una copia y devuelve los archivos nuevos, controlados."""
    m = tmp / "modelo"
    shutil.copytree(BASE, m, ignore=shutil.ignore_patterns("__pycache__"))
    for f in m.glob("*.py"):
        s = f.read_text(encoding="utf8")
        f.write_text(s.replace("1+4*np.clip", f"1+{peso}*np.clip"), encoding="utf8")
    d = m / "datos_entrenamiento"
    correr(d, "../entrenar.py")
    shutil.move(d / "modelo.json", m / "modelo.json")
    with ThreadPoolExecutor(2) as p:                 # el suelo no depende del resto
        s = p.submit(correr, d, "../medir_suelo.py")
        for x in ("validar_aprendizaje", "entrenar_libres", "entrenar_medidores"):      # en este orden: van completando arranque.json
            correr(d, f"../{x}.py")
        s.result()
    for n in SALIDAS:                                # misma forma que los que lee el bot y ningún número roto
        a, b = (json.loads((x / f"{n}.json").read_text(encoding="utf8")) for x in (BASE, m))
        if set(a) != set(b):
            sys.exit(f"{n}.json: cambió de forma")
        def ver(x):
            if isinstance(x, float) and not math.isfinite(x):
                sys.exit(f"{n}.json: tiene un número inválido")
            for y in x.values() if isinstance(x, dict) else x if isinstance(x, list) else ():
                ver(y)
        ver(b)
    return m


def medir(r):
    """Promedio de 1 a 7 días por lugar."""
    return {l: {k: prom([r[f"{l}_{h}"][k] for h in range(1, 8)]) for k in ("todos", "altos", "sesgo_altos", "detecta", "falsas", "archivo", "archivo_alto")}
            for l in ("ciudad", "boca")}


def conviene(a, b):
    """b contra a: no empeora más de 1% en nada importante y mejora 2% o más en algo."""
    c = [(b[l][k] / a[l][k] - 1) for l in a for k in ("todos", "altos", "archivo", "archivo_alto")]
    return max(c) <= .01 and min(c) <= -.02 and all(b[l]["detecta"] >= a[l]["detecta"] - .02 for l in a)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("historial"); p.add_argument("--aplicar", action="store_true"); p.add_argument("--peso", type=int)
    p.add_argument("--sin-bajar", action="store_true"); p.add_argument("--informe", default="informe.md")
    o = p.parse_args()
    if not o.sin_bajar:
        with ThreadPoolExecutor(2) as e:
            for x in [e.submit(correr, BASE.parent, BASE / "actualizar_datos.py", Path(o.historial).resolve()), e.submit(correr, BASE.parent, BASE / "bajar_pronosticos.py")]:
                print(x.result().strip())
    uso = json.loads((BASE / "version.json").read_text(encoding="utf8"))
    hasta = json.loads((BASE / "datos_entrenamiento" / "nuevos.json").read_text(encoding="utf8"))["hasta"]
    with tempfile.TemporaryDirectory() as t:
        t, d = Path(t), BASE / "datos_entrenamiento"
        casos = {"en uso": (uso["peso"], uso["hasta"]), **{f"peso {k}": (k, "todo") for k in sorted({*PESOS, o.peso or 4})}}
        with ThreadPoolExecutor(4) as e:
            tr = {n: e.submit(correr, d, "../comparar.py", *c, t / f"{i}.json") for i, (n, c) in enumerate(casos.items())}
            for x in tr.values():
                x.result()
        R = {n: json.loads((t / f"{i}.json").read_text()) for i, n in enumerate(casos)}
        M = {n: medir(r) for n, r in R.items()}
        buenos = [n for n in casos if n != "en uso" and conviene(M["en uso"], M[n])]
        mejor = min(buenos, key=lambda n: sum(M[n][l]["altos"] for l in M[n])) if buenos else None
        peso = o.peso or (casos[mejor][0] if mejor else uso["peso"])
        nuevo = entrenar(t, peso)
        num = lambda x, n=3: "s/d" if x is None else f"{x:.{n}f}".replace(".", ",")
        s = [f"# Informe de reentrenamiento, {date.today():%d/%m/%Y}", "",
             f"**Recomendación:** {'cambiar al modelo con ' + mejor if mejor else 'no cambiar el modelo todavía: ninguno mejora sin empeorar en otra cosa'}.", "",
             f"Modelo en uso: datos hasta {uso['hasta']}, peso {uso['peso']}. Datos disponibles: hasta {hasta}.",
             "Error medio en metros, promedio de 1 a 7 días de anticipación, siempre en años que el modelo no vio. Menos es mejor.",
             "\"Con pronósticos\" usa la lluvia y el viento que se pronosticaban de verdad, desde 2024.", ""]
        for l, nom in (("ciudad", "Ciudad"), ("boca", "Boca")):
            s += [f"## {nom}", "", "| Modelo | Todos los días | Río alto | Se queda corto (río alto) | Con pronósticos | Con pronósticos, río alto | Llegadas al alerta que anticipa | Avisos de más |",
                  "|---|---|---|---|---|---|---|---|"]
            s += [f"| {n} | {num(x[l]['todos'])} | {num(x[l]['altos'])} | {num(x[l]['sesgo_altos'], 2)} | {num(x[l]['archivo'])} | {num(x[l]['archivo_alto'])} | {100 * x[l]['detecta']:.0f}% | {100 * x[l]['falsas']:.0f}% |"
                  for n, x in M.items()] + [""]
        s += ["## Cómo le fue al modelo en uso en los días nuevos", ""]
        for l, nom in (("ciudad", "Ciudad"), ("boca", "Boca")):
            for h in (1, 3, 5, 7):
                x = R["en uso"][f"{l}_{h}"]
                s.append(f"- {nom}, {h} {'día' if h == 1 else 'días'} antes: {x['n_nuevos']} casos, error {num(x['nuevos'], 2)} m; suponiendo que el río no cambia, {num(x['nuevos_persistencia'], 2)} m.")
        s += ["", f"{R['en uso']['ciudad_3']['n_altos']} días de río alto en la ciudad y {R['en uso']['boca_3']['n_altos']} en la Boca desde 2000."]
        if o.aplicar:
            for n in SALIDAS:
                shutil.copy(nuevo / f"{n}.json", BASE / f"{n}.json")
            (BASE / "version.json").write_text(json.dumps({"hasta": hasta, "peso": peso}) + "\n", encoding="utf8")
            s += ["", f"**Aplicado:** modelo con peso {peso} y datos hasta {hasta}."]
    Path(o.informe).write_text("\n".join(s) + "\n", encoding="utf8")
    print("\n".join(s))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf8", errors="replace")
    main()
