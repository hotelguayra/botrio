"""Prueba un modelo en años que no vio (bloques de 3 años) y con los pronósticos archivados desde 2024. Lo usa reentrenar.py.
Se corre desde modelo/datos_entrenamiento: python ../comparar.py PESO HASTA SALIDA.json
PESO: cuánto pesan los días de río alto. HASTA: último día usado para entrenar ("todo" para usar los nuevos)."""
import json, sys
peso, hasta, salida = float(sys.argv[1]), sys.argv[2], sys.argv[3]
exec(open('../entrenar.py', encoding='utf8').read().split("model={}")[0])
src = open('../entrenar_medidores.py', encoding='utf8').read()
exec(src[src.index("def tapar"):src.index("T,L,al=")])
FIN = N if hasta == "todo" else ix(hasta) + 1
F = J('pronosticos.json')


def archivo(k):
    """[días antes][día]: promedio de los pronósticos que llegan a ese día."""
    o = np.full((len(F[k]), 8, N), np.nan)
    for a, z in enumerate(F[k].values()):
        for h, s in z.items():
            for d, v in s.items():
                if 0 <= ix(d) < N:
                    o[a, int(h), ix(d)] = v
    n = (~np.isnan(o)).sum(0)
    return np.where(n > 0, np.nansum(o, 0) / np.maximum(n, 1), np.nan)


PR = {k: archivo(k) for k in ("lluvia", "WP", "SP", "WB")}
sal = {}
for lugar, T, L, al in (("ciudad", Cm, Cl, 3.5), ("boca", Bm, Bl, 2.9)):
    for h in range(1, 8):
        I, X = [], []
        for i in range(12, N - h):
            if not np.isnan(T[i + h]):
                f = feats(i, h)
                if not np.isnan(f).any():
                    I.append(i); X.append(f)
        I, X = np.array(I), np.array(X)
        if lugar == "ciudad" and h >= 4:             # como el bot: con los medidores de aguas arriba
            G = np.array([grupo((A[i], A[i-1], A[i-3]), (B[i], B[i-1], B[i-3]), Bl[i]) for i in I]); ok = ~np.isnan(G).any(1)
            I, X = I[ok], np.c_[X, G][ok]
        lv = T[I + h]; Y = lv - L[I]; w = 1 + peso * np.clip(lv - (al - 1.2), 0, 1.5); bl = (yr[I] - 2000) // 3
        Z = X.copy()                                 # lo mismo, con lluvia y viento como se pronosticaban ese día
        for j, i in enumerate(I):
            g = lambda k, n: PR[k][max(n, 1), i + n]
            ll = lambda a, z: sum(g("lluvia", n) if n > 0 else R[i + n] for n in range(a, z + 1)) / 50
            Z[j, 18:20] = ll(h - 1, h), ll(h - 4, h - 2)
            Z[j, 21:27] = g("WP", h), g("WP", h - 1), g("SP", h), g("WB", h), g("WP", 0), g("SP", 0)
        P, Pf = np.zeros(len(I)), np.full(len(I), np.nan)
        for b in set(bl):
            te = bl == b; tr = ~te & (I + h < FIN); M = ridge(X[tr], Y[tr], w[tr]); P[te] = pr(M, X[te]); Pf[te] = pr(M, Z[te])
        e, ef = Y - P, Y - Pf
        hi, up, av = lv >= al - .3, (L[I] < al) & (lv >= al), P + L[I] >= al - .2
        ar, nu = ~np.isnan(ef), I + h >= ix("2026-12-13")
        m = lambda x, q: round(float(np.abs(x[q]).mean()), 4) if q.any() else None
        s = lambda x, q: round(float(x[q].mean()), 3) if q.any() else None
        sal[f"{lugar}_{h}"] = {"n": len(I), "todos": m(e, hi | ~hi), "n_altos": int(hi.sum()), "altos": m(e, hi), "sesgo_altos": s(e, hi),
            "detecta": round(float(av[up].mean()), 3) if up.any() else None, "falsas": round(float((lv[av] < al - .2).mean()), 3) if av.any() else None,
            "n_archivo": int(ar.sum()), "archivo": m(ef, ar), "archivo_alto": m(ef, ar & (lv >= al - 1)), "n_archivo_alto": int((ar & (lv >= al - 1)).sum()),
            "n_nuevos": int(nu.sum()), "nuevos": m(e, nu), "nuevos_persistencia": m(Y, nu)}
json.dump(sal, open(salida, "w"))
