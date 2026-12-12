"""Utilidades comunes de los scripts de clientes (alta, importación, baja).

Leen las claves del .env.local de la raíz del proyecto. Usan la clave de
servicio de Supabase, que se salta RLS: estos scripts solo se ejecutan en local.
"""
import json
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
ZONA_CF = "d662270e7856e8e3d5786b33e71a9ef7"  # cita-lista.es en la cuenta de Pablo
WORKER = "app"
DOMINIO_BASE = "cita-lista.es"


def entorno() -> dict:
    env = {}
    for linea in (RAIZ / ".env.local").read_text(encoding="utf-8").splitlines():
        if "=" in linea and not linea.lstrip().startswith("#"):
            k, v = linea.split("=", 1)
            env[k.strip()] = v.strip().strip('"')
    return env


ENV = entorno()
URL = ENV["NEXT_PUBLIC_SUPABASE_URL"]
CLAVE = ENV["SUPABASE_SERVICE_ROLE_KEY"]


class ErrorApi(Exception):
    pass


def _pedir(url, metodo="GET", cuerpo=None, cabeceras=None):
    datos = json.dumps(cuerpo).encode() if cuerpo is not None else None
    req = urllib.request.Request(url, method=metodo, data=datos, headers=cabeceras or {})
    try:
        with urllib.request.urlopen(req) as r:
            texto = r.read().decode() or "null"
            return json.loads(texto)
    except urllib.error.HTTPError as e:
        raise ErrorApi(f"{metodo} {url.split('?')[0]} -> {e.code}: {e.read().decode()[:400]}") from None


def rest(metodo, tabla, cuerpo=None, **filtros):
    """PostgREST. filtros: columna='eq.valor', select='...', order='...'."""
    q = urllib.parse.urlencode(filtros)
    return _pedir(
        f"{URL}/rest/v1/{tabla}{'?' + q if q else ''}",
        metodo,
        cuerpo,
        {"apikey": CLAVE, "Authorization": f"Bearer {CLAVE}", "Content-Type": "application/json",
         "Prefer": "return=representation"},
    )


def auth_admin(metodo, ruta, cuerpo=None):
    return _pedir(f"{URL}/auth/v1/admin/{ruta}", metodo, cuerpo,
                  {"apikey": CLAVE, "Authorization": f"Bearer {CLAVE}", "Content-Type": "application/json"})


def cloudflare(metodo, ruta, cuerpo=None):
    token = ENV["CLOUDFLARE_API_TOKEN_TIEMPO"]
    cuenta = ENV["CLOUDFLARE_ACCOUNT_ID_TIEMPO"]
    r = _pedir(f"https://api.cloudflare.com/client/v4/{ruta.format(cuenta=cuenta, zona=ZONA_CF)}", metodo, cuerpo,
               {"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    if r is None:  # algunos DELETE responden sin cuerpo
        return None
    if not r.get("success"):
        raise ErrorApi(str(r.get("errors")))
    return r["result"]


def restaurante_por_slug(slug):
    filas = rest("GET", "restaurants", select="*", slug=f"eq.{slug}")
    if not filas:
        raise SystemExit(f"No existe ningún restaurante con slug «{slug}».")
    return filas[0]


def normalizar_telefono(raw) -> str:
    """Misma lógica que src/lib/phone.ts (normalizePhone): la ficha del cliente
    se agrupa por teléfono y tiene que coincidir con la que crea la app."""
    if raw is None:
        return ""
    t = str(raw).strip()
    if t.endswith(".0"):  # números que Excel guarda como decimal
        t = t[:-2]
    if not t:
        return ""
    d = "".join(c for c in t if c.isdigit() or c == "+")
    if d.startswith("00"):
        d = "+" + d[2:]
    if d.startswith("+"):
        return d if len(d) >= 8 else t
    if len(d) == 9 and d.isdigit():
        return "+34" + d
    if len(d) == 11 and d.startswith("34"):
        return "+" + d
    return d or t


def simple(texto) -> str:
    """minúsculas, sin tildes y solo letras/números: para comparar cabeceras."""
    t = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode().lower()
    return "".join(c for c in t if c.isalnum())
