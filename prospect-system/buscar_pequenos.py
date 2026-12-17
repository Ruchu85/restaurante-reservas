"""
Busca restaurantes PEQUEÑOS e independientes que acepten reservas, con Google
Places API (New), y saca un email público de su web.

Por qué así (decisión de Pablo, 17-dic-2026): los grandes ya tienen
CoverManager/TheFork y no van a cambiarse a un producto nuevo. El cliente
posible es el local pequeño que reserva por teléfono o paga comisiones sin
volumen para justificarlas.

Filtros:
  - abierto, tipo restaurante (fuera cafeterías, comida rápida, bares de copas)
  - 30-450 reseñas (tamaño pequeño; los grandes pasan de 1.000)
  - Google dice que acepta reservas (reservable=True)
  - web propia (no Instagram/Facebook/TheFork) y un email publicado en ella
  - el dominio del email recibe correo (registro MX, vía DNS sobre HTTPS)
  - ni cadenas ni hoteles, ni negocios/emails que ya estén en leads.db

Además lee las reseñas que devuelve Google (máx. 5) y marca las que hablan de
reservas, teléfono o «lleno»: es el gancho personal del correo.

Uso:
  venv/Scripts/python.exe buscar_pequenos.py Burgos Salamanca ...   (busca)
  venv/Scripts/python.exe buscar_pequenos.py --guardar              (mete los
      candidatos del último JSON en leads.db, source=google_places_pequenos)

Coste: cada llamada de Text Search con estos campos es del SKU Enterprise +
Atmosphere (1.000 gratis al mes). Una ciudad gasta como mucho QUERIES×3 llamadas.
"""
from __future__ import annotations

import json
import re
import sqlite3
import sys
import time
import uuid
from datetime import date
from pathlib import Path
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).parent))
from src.config.settings import get_settings  # noqa: E402
from src.enrichment.web_analyzer import analyze_website  # noqa: E402

AQUI = Path(__file__).parent
DB = AQUI / "data" / "leads.db"
SALIDA = AQUI / "data" / "pequenos"

URL = "https://places.googleapis.com/v1/places:searchText"
CAMPOS = ",".join("places." + c for c in [
    "id", "displayName", "formattedAddress", "nationalPhoneNumber", "websiteUri",
    "rating", "userRatingCount", "businessStatus", "googleMapsUri",
    "addressComponents", "types", "primaryType", "primaryTypeDisplayName",
    "priceLevel", "reservable", "reviews",
]) + ",nextPageToken"

QUERIES = ["restaurante", "casa de comidas", "restaurante cocina casera", "bistró",
           "restaurante asador", "arrocería", "restaurante italiano", "restaurante japonés",
           "gastrobar", "taberna restaurante", "restaurante vegetariano", "restaurante de autor"]
MIN_RES, MAX_RES = 25, 600

TIPOS_FUERA = {
    "fast_food_restaurant", "cafe", "coffee_shop", "bakery", "ice_cream_shop",
    "sandwich_shop", "meal_takeaway", "meal_delivery", "bar", "pub", "night_club",
    "hamburger_restaurant", "lodging", "hotel", "dessert_shop", "confectionery",
    "cafeteria", "food_court", "buffet_restaurant",
}
CADENAS = [
    "mcdonald", "burger king", "kfc", "telepizza", "domino", "papa john", "vips",
    "ginos", "foster", "goiko", "montaditos", "sureña", "rodilla", "pans &",
    "starbucks", "subway", "tony roma", "lateral", "tagliatella", "udon", "wok",
    "franquicia", "la mafia", "ditaly", "saona", "honest greens", "grosso",
    "hotel", "parador", "taco bell", "five guys", "sushi shop",
]
WEB_NO_PROPIA = (
    "instagram.com", "facebook.com", "thefork", "eltenedor", "tripadvisor",
    "linktr.ee", "google.com", "glovo", "justeat", "ubereats", "wa.me",
    "covermanager", "carta.menu", "linkin.bio", "beacons.ai",
)
EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")
EMAIL_FUERA = ("example", "tuweb", "domain", "sentry", "wixpress", "email.com",
               "correo.com", "yourdomain", "test@", "@2x", ".png", ".jpg", ".webp")
RUTAS_CONTACTO = ["", "contacto", "contacto/", "contact", "aviso-legal", "aviso-legal/", "politica-de-privacidad", "reservas"]
GANCHO_RE = re.compile(
    r"(reserv\w*|tel[eé]fono|llam\w*|no (lo )?cog\w*|complet\w*|lleno|sin mesa|"
    r"sin reserva|imposible|whatsapp|esperar|cola)", re.I)

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"}


def buscar(cliente: httpx.Client, clave: str, texto: str) -> list[dict]:
    sitios, token = [], None
    for _ in range(3):
        cuerpo = {"textQuery": texto, "languageCode": "es", "regionCode": "ES",
                  "pageSize": 20}
        if token:
            cuerpo["pageToken"] = token
        r = cliente.post(URL, json=cuerpo, headers={
            "X-Goog-Api-Key": clave, "X-Goog-FieldMask": CAMPOS})
        if r.status_code != 200:
            print(f"   ! HTTP {r.status_code}: {r.text[:200]}")
            break
        d = r.json()
        sitios += d.get("places", [])
        token = d.get("nextPageToken")
        if not token:
            break
        time.sleep(2)
    return sitios


def es_candidato(p: dict) -> str | None:
    """Devuelve el motivo de descarte, o None si pasa."""
    nombre = p.get("displayName", {}).get("text", "")
    if p.get("businessStatus") != "OPERATIONAL":
        return "cerrado"
    tipos = set(p.get("types", [])) | {p.get("primaryType", "")}
    if p.get("primaryType") in TIPOS_FUERA or tipos & {"lodging", "hotel"}:
        return f"tipo {p.get('primaryType')}"
    if "restaurant" not in " ".join(tipos):
        return "no es restaurante"
    n = p.get("userRatingCount", 0)
    if not (MIN_RES <= n <= MAX_RES):
        return f"{n} reseñas"
    if p.get("reservable") is not True:
        return "no reservable"
    if any(c in nombre.lower() for c in CADENAS):
        return "cadena/hotel"
    web = (p.get("websiteUri") or "").lower()
    if not web or any(x in web for x in WEB_NO_PROPIA):
        return "sin web propia"
    return None


def _cfemail(hexa: str) -> str:
    k = int(hexa[:2], 16)
    return "".join(chr(int(hexa[i:i + 2], 16) ^ k) for i in range(2, len(hexa), 2))


def _emails_en(html: str) -> tuple[list[str], list[str]]:
    sopa = BeautifulSoup(html, "html.parser")
    cands = [a["href"][7:].split("?")[0] for a in
             sopa.find_all("a", href=re.compile(r"^mailto:", re.I))]
    cands += [_cfemail(x["data-cfemail"]) for x in sopa.select("[data-cfemail]")]
    cands += [_cfemail(m) for m in re.findall(r"email-protection#([0-9a-f]+)", html)]
    texto = sopa.get_text(" ")
    texto = re.sub(r"\s*[\[(]\s*(at|arroba)\s*[\])]\s*", "@", texto, flags=re.I)
    cands += EMAIL_RE.findall(texto)
    enlaces = [a["href"] for a in sopa.find_all("a", href=True)
               if re.search(r"contact|legal|privacidad|reserv|aviso|about|nosotros", a["href"], re.I)]
    buenos = []
    for e in cands:
        e = e.strip().lower().rstrip(".")
        if EMAIL_RE.fullmatch(e) and not any(x in e for x in EMAIL_FUERA):
            buenos.append(e)
    return buenos, enlaces


def email_de_web(web: str) -> str | None:
    base = f"{urlparse(web).scheme}://{urlparse(web).netloc}/"
    dominio = urlparse(web).netloc.removeprefix("www.")
    vistos: list[str] = []
    with httpx.Client(timeout=10, follow_redirects=True, headers=UA) as c:
        try:
            emails, enlaces = _emails_en(c.get(web).text)
        except Exception:
            emails, enlaces = [], []
        vistos += emails
        if not vistos:
            pendientes = [urljoin(web, h) for h in enlaces]
            pendientes = [u for u in dict.fromkeys(pendientes)
                          if urlparse(u).netloc.removeprefix("www.") == dominio][:5]
            pendientes += [urljoin(base, r) for r in RUTAS_CONTACTO[1:]]
            for u in list(dict.fromkeys(pendientes))[:8]:
                try:
                    emails, _ = _emails_en(c.get(u).text)
                except Exception:
                    continue
                vistos += emails
                if vistos:
                    break
    if not vistos:
        return None
    # Preferir el del propio dominio; si no, el primero (gmail, hotmail...).
    propios = [e for e in vistos if e.endswith("@" + dominio)]
    return (propios or vistos)[0]


def tiene_mx(dominio: str, cache: dict) -> bool:
    if dominio not in cache:
        try:
            r = httpx.get("https://dns.google/resolve",
                          params={"name": dominio, "type": "MX"}, timeout=10)
            cache[dominio] = any(a.get("type") == 15 for a in r.json().get("Answer", []))
        except Exception:
            cache[dominio] = False
    return cache[dominio]


def ganchos(p: dict) -> list[dict]:
    out = []
    for rv in p.get("reviews", []):
        txt = (rv.get("originalText") or rv.get("text") or {}).get("text", "")
        if txt and GANCHO_RE.search(txt):
            out.append({"estrellas": rv.get("rating"),
                        "cuando": rv.get("relativePublishTimeDescription"),
                        "texto": txt[:400]})
    return out


def ciudad_de(p: dict) -> tuple[str, str]:
    ciudad = prov = ""
    for c in p.get("addressComponents", []):
        if "locality" in c.get("types", []):
            ciudad = c.get("longText", "")
        if "administrative_area_level_2" in c.get("types", []):
            prov = c.get("longText", "")
    return ciudad, prov


def ya_en_db() -> tuple[set, set]:
    con = sqlite3.connect(DB)
    ids = {r[0] for r in con.execute("select google_place_id from leads where google_place_id is not null")}
    ems = {r[0].lower() for r in con.execute("select email from leads where email is not null and email!=''")}
    return ids, ems


def main_buscar(ciudades: list[str]) -> None:
    clave = get_settings().google_places_api_key
    ids_db, emails_db = ya_en_db()
    SALIDA.mkdir(parents=True, exist_ok=True)
    vistos, cands, descartes, mx = set(), [], {}, {}
    llamadas = 0
    with httpx.Client(timeout=20) as cli:
        for ciudad in ciudades:
            for q in QUERIES:
                texto = f"{q} en {ciudad}"
                print(f"-> {texto}")
                sitios = buscar(cli, clave, texto)
                llamadas += max(1, -(-len(sitios) // 20))
                for p in sitios:
                    if p["id"] in vistos:
                        continue
                    vistos.add(p["id"])
                    if p["id"] in ids_db:
                        descartes["ya en la base"] = descartes.get("ya en la base", 0) + 1
                        continue
                    motivo = es_candidato(p)
                    if motivo:
                        k = "reseñas fuera de rango" if motivo[0].isdigit() else motivo
                        descartes[k] = descartes.get(k, 0) + 1
                        continue
                    cands.append(p)
    print(f"\nLlamadas a Places: ~{llamadas}. Sitios vistos: {len(vistos)}. "
          f"Pasan el filtro de Maps: {len(cands)}")
    print("Descartes:", dict(sorted(descartes.items(), key=lambda x: -x[1])))

    finales = []
    for i, p in enumerate(cands, 1):
        nombre = p["displayName"]["text"]
        web = p["websiteUri"]
        print(f"[{i}/{len(cands)}] {nombre} — {web}")
        email = email_de_web(web)
        if not email:
            print("    sin email en la web")
            continue
        if email in emails_db:
            print(f"    {email} ya está en la base")
            continue
        if not tiene_mx(email.split("@")[1], mx):
            print(f"    {email}: el dominio no recibe correo")
            continue
        an = analyze_website(web)
        ciudad, prov = ciudad_de(p)
        finales.append({
            "place_id": p["id"], "nombre": nombre, "ciudad": ciudad, "provincia": prov,
            "direccion": p.get("formattedAddress"), "telefono": p.get("nationalPhoneNumber"),
            "web": web, "email": email, "maps": p.get("googleMapsUri"),
            "tipo": (p.get("primaryTypeDisplayName") or {}).get("text") or p.get("primaryType"),
            "precio": p.get("priceLevel"), "nota": p.get("rating"),
            "resenas": p.get("userRatingCount"),
            "plataforma": an.booking_platform or "ninguna",
            "reserva_online": bool(an.has_online_booking),
            "whatsapp": bool(an.uses_whatsapp),
            "ganchos_resenas": ganchos(p),
        })
        print(f"    OK {email} · plataforma={finales[-1]['plataforma']} · "
              f"ganchos={len(finales[-1]['ganchos_resenas'])}")
    destino = SALIDA / f"candidatos-{date.today():%Y-%m-%d}.json"
    destino.write_text(json.dumps(finales, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n{len(finales)} candidatos con email válido -> {destino}")


def main_guardar() -> None:
    fich = sorted(SALIDA.glob("candidatos-*.json"))[-1]
    datos = json.loads(fich.read_text(encoding="utf-8"))
    con = sqlite3.connect(DB)
    n = 0
    for d in datos:
        if con.execute("select 1 from leads where google_place_id=?", (d["place_id"],)).fetchone():
            continue
        tam = "solo" if d["resenas"] <= 250 else "small"
        con.execute(
            """insert into leads (id,score,name,address,city,province,phone,email,website,google_place_id,
               google_maps_url,rating,review_count,booking_platform,has_online_booking,uses_whatsapp,
               estimated_size,source,status,do_not_contact,notes,created_at,updated_at)
               values (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,?,datetime('now'),datetime('now'))""",
            (str(uuid.uuid4()), 70, d["nombre"], d["direccion"], d["ciudad"], d["provincia"], d["telefono"], d["email"],
             d["web"], d["place_id"], d["maps"], d["nota"], d["resenas"],
             d["plataforma"] if d["plataforma"] != "ninguna" else "none",
             int(d["reserva_online"]), int(d["whatsapp"]), tam, "google_places_pequenos", "new",
             f"Búsqueda de pequeños {fich.stem[-10:]}"))
        n += 1
    con.commit()
    print(f"{n} leads nuevos guardados desde {fich.name}")


if __name__ == "__main__":
    args = sys.argv[1:]
    if args == ["--guardar"]:
        main_guardar()
    elif args:
        main_buscar(args)
    else:
        print(__doc__)
