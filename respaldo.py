"""Cuida el historial. Lo usa el flujo de GitHub.
  python respaldo.py verificar ANTES DESPUES   falla si el historial nuevo está dañado o perdió registros
  python respaldo.py copiar HISTORIAL CARPETA  copia del día y del mes, comprimidas; quedan 30 días y todos los meses"""
import gzip, sqlite3, sys, tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

# Solo crecen: si alguna tiene menos filas que antes, algo salió mal. `alturas` queda afuera porque a veces reemplaza lecturas.
CRECEN = ("predicciones", "corridas", "lluvias", "lecturas", "factores", "lluvia_prevista", "entradas", "pruebas", "diario")


def filas(f):
    if not Path(f).is_file():
        sys.exit(f"No existe {f}")
    con = sqlite3.connect(f)
    try:
        if con.execute("pragma integrity_check").fetchone()[0] != "ok":
            sys.exit(f"{f}: base dañada")
        hay = {n for n, in con.execute("select name from sqlite_master where type='table'")}
        return {t: con.execute(f"select count(*) from {t}").fetchone()[0] for t in CRECEN if t in hay}
    except sqlite3.DatabaseError as e:
        sys.exit(f"{f}: base dañada ({e})")
    finally:
        con.close()


def verificar(antes, despues):
    a, d = filas(antes), filas(despues)
    mal = [f"{t}: {n} -> {d.get(t, 0)}" for t, n in a.items() if d.get(t, 0) < n]
    if not a.get("predicciones") or mal:
        sys.exit("El historial perdió registros, no se sube. " + "; ".join(mal))
    print("Historial correcto:", d)


def copiar(historial, carpeta, hoy=None):
    filas(historial)
    c, hoy = Path(carpeta), hoy or datetime.now(timezone(timedelta(hours=-3))).date()
    c.mkdir(parents=True, exist_ok=True)
    z = gzip.compress(Path(historial).read_bytes(), 9, mtime=0)
    (c / f"diario-{hoy}.sqlite.gz").write_bytes(z)
    if not (c / f"mensual-{hoy:%Y-%m}.sqlite.gz").exists():
        (c / f"mensual-{hoy:%Y-%m}.sqlite.gz").write_bytes(z)
    for f in sorted(c.glob("diario-*.sqlite.gz"))[:-30]:
        f.unlink()
    p = Path(tempfile.mkdtemp()) / "p.sqlite"        # que la copia se pueda abrir de verdad
    p.write_bytes(gzip.decompress((c / f"diario-{hoy}.sqlite.gz").read_bytes()))
    filas(p)
    print(f"Copia del {hoy}: {len(z) // 1024} KB")


if __name__ == "__main__":
    {"verificar": verificar, "copiar": copiar}[sys.argv[1]](*sys.argv[2:4])
