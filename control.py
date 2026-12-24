"""Lo que se maneja desde el panel de control (web/control.html): órdenes, avisos y notificaciones al celular.
  python control.py orden      cumple la orden que vino al pedir la corrida (GitHub la deja en GITHUB_EVENT_PATH)
  python control.py falta      termina bien solo si hay que instalar pywebpush
  python control.py enviar     manda las notificaciones pendientes
Las órdenes solo puede darlas quien tiene una clave de GitHub con permiso sobre el repositorio."""
import base64, hashlib, json, os, sqlite3, sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

import diario

BASE = Path(__file__).resolve().parent
DATOS = BASE / "datos"
SUBS, AJUSTES = DATOS / "suscripciones.json", DATOS / "control.json"
PANEL = "https://hotelguayra.github.io/botrio/control.html"
SERVICIOS = ("fcm.googleapis.com", "updates.push.services.mozilla.com", ".push.apple.com", ".notify.windows.com")
MAX_SUBS = 10
leer = lambda f, d: json.loads(f.read_text(encoding="utf8")) if f.exists() else d
ahora = lambda: datetime.now(timezone(timedelta(hours=-3))).replace(tzinfo=None).isoformat(timespec="minutes")


def ajustes():
    a = leer(AJUSTES, {})
    return {"apagadas": [v for v in a.get("apagadas", []) if v in diario.VARIANTES]}


def orden_recibida():
    f = os.environ.get("GITHUB_EVENT_PATH")
    t = ((leer(Path(f), {}) if f else {}).get("inputs") or {}).get("orden") or ""
    o = json.loads(t) if t else None
    if o is not None and not (isinstance(o, dict) and o.get("tipo") in ("mejora", "suscribir", "baja", "probar")):
        raise ValueError("orden desconocida")
    return o


def cifra():
    """Las suscripciones se guardan cifradas: la rama `datos` es pública."""
    from cryptography.fernet import Fernet
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(b"suscripciones" + os.environ["VAPID_PRIVADA"].encode()).digest()))


def suscripciones():
    sal = {}
    for k, x in leer(SUBS, {}).items():
        try:
            sal[k] = json.loads(cifra().decrypt(x.encode()))
        except Exception:                            # clave cambiada: esa suscripción ya no sirve
            print("Una suscripción no se pudo leer", file=sys.stderr)
    return sal


def guardar_subs(s):
    SUBS.write_text(json.dumps({k: cifra().encrypt(json.dumps(x).encode()).decode() for k, x in s.items()}), encoding="utf8")


def huella(url):
    return hashlib.sha256(url.encode()).hexdigest()[:16]


def validar(s):
    u = urlparse(s["endpoint"])
    if u.scheme != "https" or u.port or not any(u.hostname == x or x[0] == "." and u.hostname.endswith(x) for x in SERVICIOS) or len(s["endpoint"]) > 1000:
        raise ValueError("servicio de notificaciones desconocido")
    largo = lambda t: len(base64.urlsafe_b64decode(t + "=" * (-len(t) % 4)))
    if largo(s["keys"]["p256dh"]) != 65 or largo(s["keys"]["auth"]) != 16:
        raise ValueError("suscripción inválida")
    return {"endpoint": s["endpoint"], "keys": {"p256dh": s["keys"]["p256dh"], "auth": s["keys"]["auth"]}}


def mandar(sub, aviso):
    """True si llegó, None si el dispositivo ya no existe, False si falló."""
    from pywebpush import WebPushException, webpush
    try:
        webpush(sub, json.dumps(aviso, ensure_ascii=False), vapid_private_key=os.environ["VAPID_PRIVADA"], ttl=86400, timeout=20,
                vapid_claims={"sub": "https://hotelguayra.github.io"})
        return True
    except WebPushException as e:
        c = e.response.status_code if e.response is not None else 0
        print(f"Notificación: error {c}", file=sys.stderr)
        return None if c in (404, 410) else False
    except Exception as e:
        print(f"Notificación: {type(e).__name__}", file=sys.stderr)
        return False


def cumplir(o):
    if o["tipo"] == "mejora":
        if o.get("clave") not in diario.VARIANTES or not isinstance(o.get("apagada"), bool):
            raise ValueError("mejora desconocida")
        a = set(ajustes()["apagadas"])
        (a.add if o["apagada"] else a.discard)(o["clave"])
        AJUSTES.write_text(json.dumps({"apagadas": sorted(a)}), encoding="utf8")
        return
    if not os.environ.get("VAPID_PRIVADA"):
        raise ValueError("faltan configurar las notificaciones (VAPID_PRIVADA)")
    s = suscripciones()
    if o["tipo"] == "baja":
        s.pop(str(o.get("id")), None)
        return guardar_subs(s)
    if o["tipo"] == "suscribir":
        x = validar(o["sub"])
        k = huella(x["endpoint"])
        if k not in s and len(s) >= MAX_SUBS:
            raise ValueError("demasiados dispositivos")
        if not mandar(x, {"titulo": "Avisos activados", "texto": "Te aviso acá cuando el bot aprenda algo o necesite tu aprobación.", "url": PANEL}):
            raise ValueError("no se pudo mandar la notificación de prueba")
        s[k] = x
        return guardar_subs(s)
    x = s.get(str(o.get("id")))
    if not x or not mandar(x, {"titulo": "Prueba del bot", "texto": "Las notificaciones funcionan en este dispositivo.", "url": PANEL}):
        raise ValueError("no se pudo mandar la prueba")


def pendientes(con):
    return con.execute("select id, texto, accion from avisos_modelo where notificar=1 and enviado is null and t>=? order by t",
                       ((datetime.fromisoformat(ahora()) - timedelta(days=3)).isoformat(timespec="minutes"),)).fetchall()


def enviar(con):
    s, p = suscripciones(), pendientes(con)
    if not s or not p:
        return
    aviso = {"titulo": "El bot necesita tu aprobación" if any(a for *_, a in p) else "El bot aprendió algo nuevo",
             "texto": " ".join(t for _, t, _ in p)[:300], "url": PANEL}
    r = {k: mandar(x, aviso) for k, x in s.items()}
    if None in r.values():
        guardar_subs({k: x for k, x in s.items() if r[k] is not None})
    if any(r.values()):                              # si no llegó a nadie, se reintenta en la próxima corrida
        con.executemany("update avisos_modelo set enviado=? where id=?", [(ahora(), i) for i, *_ in p])
        con.commit()


def main(que):
    listo = bool(os.environ.get("VAPID_PRIVADA"))
    if que == "orden":
        o = orden_recibida()
        if o:
            cumplir(o)
            print("Orden cumplida:", o["tipo"])
        return
    con = sqlite3.connect(DATOS / "historial.sqlite")
    diario.tablas(con)
    if que == "falta":
        o = orden_recibida()
        sys.exit(0 if listo and (o and o["tipo"] != "mejora" or SUBS.exists() and pendientes(con)) else 1)
    if que == "enviar" and listo:
        enviar(con)


if __name__ == "__main__":
    main(sys.argv[1])
