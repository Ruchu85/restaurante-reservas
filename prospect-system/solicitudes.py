"""Solicitudes de prueba que llegan por el formulario de cita-lista.es.

Uso:
  python solicitudes.py                      # lista las solicitudes (más recientes primero)
  python solicitudes.py --ads-csv            # CSV de conversiones offline para Google Ads
  python solicitudes.py --estado ID cliente  # cambia el estado (nueva, contestada, prueba, cliente, descartada)

Lee NEXT_PUBLIC_SUPABASE_URL y SUPABASE_SERVICE_ROLE_KEY del .env.local de la raíz.
La tabla es public.solicitudes_web (migración 017); RLS sin políticas: solo la clave
de servicio puede leerla.
"""
import csv
import json
import sys
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

RAIZ = Path(__file__).resolve().parent.parent
MADRID = ZoneInfo("Europe/Madrid")
CONVERSION = "Solicitud de prueba"  # nombre exacto de la acción de conversión en Google Ads
VALOR = 50


def entorno():
    env = {}
    for linea in (RAIZ / ".env.local").read_text(encoding="utf-8").splitlines():
        if "=" in linea and not linea.lstrip().startswith("#"):
            k, v = linea.split("=", 1)
            env[k.strip()] = v.strip().strip('"')
    return env["NEXT_PUBLIC_SUPABASE_URL"], env["SUPABASE_SERVICE_ROLE_KEY"]


def pedir(metodo, ruta, cuerpo=None):
    url, clave = entorno()
    req = urllib.request.Request(
        f"{url}/rest/v1/{ruta}",
        method=metodo,
        data=json.dumps(cuerpo).encode() if cuerpo is not None else None,
        headers={"apikey": clave, "Authorization": f"Bearer {clave}",
                 "Content-Type": "application/json", "Prefer": "return=representation"},
    )
    with urllib.request.urlopen(req) as r:
        return json.loads(r.read() or b"[]")


def local(ts):
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(MADRID)


def listar():
    filas = pedir("GET", "solicitudes_web?select=*&order=created_at.desc")
    if not filas:
        print("Sin solicitudes todavía.")
    for f in filas:
        print(f"{local(f['created_at']):%d/%m %H:%M}  [{f['estado']}]  {f['restaurante']} · {f['nombre']} <{f['email']}>"
              f"  {'ADS ' if f.get('gclid') else ''}{f.get('origen') or ''}  {f.get('pagina') or ''}  id={f['id']}")
        for k in ("telefono", "mesas", "tiene_web", "mensaje", "notas"):
            if f.get(k):
                print(f"      {k}: {f[k]}")


def ads_csv():
    filas = pedir("GET", "solicitudes_web?select=created_at,gclid,estado&gclid=not.is.null&order=created_at")
    salida = Path(__file__).parent / "data" / "google-ads" / f"conversiones_{datetime.now(MADRID):%Y%m%d}.csv"
    salida.parent.mkdir(parents=True, exist_ok=True)
    with salida.open("w", newline="", encoding="utf-8") as fh:
        fh.write("Parameters:TimeZone=Europe/Madrid\n")
        w = csv.writer(fh)
        w.writerow(["Google Click ID", "Conversion Name", "Conversion Time", "Conversion Value", "Conversion Currency"])
        for f in filas:
            if f["estado"] == "descartada":
                continue
            w.writerow([f["gclid"], CONVERSION, f"{local(f['created_at']):%Y-%m-%d %H:%M:%S}", VALOR, "EUR"])
    print(f"{len(filas)} conversiones -> {salida}")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["--ads-csv"]:
        ads_csv()
    elif a[:1] == ["--estado"] and len(a) == 3:
        print(pedir("PATCH", f"solicitudes_web?id=eq.{a[1]}", {"estado": a[2]}))
    else:
        listar()
