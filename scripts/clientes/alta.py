"""Da de alta un restaurante cliente a partir de una ficha JSON.

    python scripts/clientes/alta.py ficha.json            # simulacro: enseña lo que haría
    python scripts/clientes/alta.py ficha.json --aplicar  # lo crea de verdad

Crea el restaurante, su horario, sus cierres, sus mesas y el usuario
administrador, y conecta el dominio <slug>.cita-lista.es al Worker de la app.
Ver ejemplo-ficha.json para el formato.
"""
import json
import re
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from comun import DOMINIO_BASE, WORKER, ZONA_CF, ErrorApi, auth_admin, cloudflare, rest  # noqa: E402

DIAS = {"domingo": 0, "lunes": 1, "martes": 2, "miercoles": 3, "miércoles": 3, "jueves": 4,
        "viernes": 5, "sabado": 6, "sábado": 6}
SALAS = {"interior", "terraza", "barra", "privado", "sala_vip"}
RE_TRAMO = re.compile(r"^(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})$")


def tramos(texto):
    """'13:00-16:00, 20:00-23:30' -> [('13:00','16:00'), ('20:00','23:30')]; 'cerrado' -> []."""
    texto = (texto or "").strip().lower()
    if texto in ("", "cerrado", "cerrada", "-"):
        return []
    salida = []
    for parte in texto.split(","):
        m = RE_TRAMO.match(parte.strip())
        if not m:
            raise SystemExit(f"Tramo de horario no válido: «{parte.strip()}» (formato 13:00-16:00)")
        h1, m1, h2, m2 = m.groups()
        salida.append((f"{int(h1):02d}:{m1}", f"{int(h2):02d}:{m2}"))
    if len(salida) > 2:
        raise SystemExit(f"Como mucho dos turnos por día: «{texto}»")
    return salida


def mesas(ficha):
    """Acepta una lista de mesas o un atajo: {"interior": "4x2, 6x4"} = 4 mesas de 2 y 6 de 4."""
    m = ficha.get("mesas", [])
    if isinstance(m, list):
        return [{"name": str(x["nombre"]), "capacity": int(x["plazas"]), "section": x.get("sala", "interior"),
                 "combinable": bool(x.get("juntable", True))} for x in m]
    salida, n = [], 0
    for sala, texto in m.items():
        for grupo in str(texto).split(","):
            cuantas, plazas = (int(v) for v in grupo.strip().lower().split("x"))
            for _ in range(cuantas):
                n += 1
                salida.append({"name": str(n), "capacity": plazas, "section": sala, "combinable": True})
    return salida


def main():
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    ficha = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    aplicar = "--aplicar" in sys.argv

    slug = ficha["slug"].strip().lower()
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,40}[a-z0-9])?", slug):
        raise SystemExit("El slug solo puede tener minúsculas, números y guiones (será el subdominio).")
    dominio = ficha.get("dominio") or f"{slug}.{DOMINIO_BASE}"

    horario = {}
    for dia, texto in ficha.get("horario", {}).items():
        if dia.lower() not in DIAS:
            raise SystemExit(f"Día desconocido en el horario: «{dia}»")
        horario[DIAS[dia.lower()]] = tramos(texto)
    lista_mesas = mesas(ficha)
    for t in lista_mesas:
        if t["section"] not in SALAS:
            raise SystemExit(f"Sala «{t['section']}» no válida. Usa: {', '.join(sorted(SALAS))}")
    usuario = ficha["usuario"]

    print(f"Restaurante: {ficha['nombre']}  ({slug})")
    print(f"Dominio:     https://{dominio}")
    print(f"Mesas:       {len(lista_mesas)} ({sum(t['capacity'] for t in lista_mesas)} plazas)")
    for d in range(7):
        nombre = [k for k, v in DIAS.items() if v == d][0]
        print(f"  {nombre:<10} {' y '.join(f'{a}-{b}' for a, b in horario.get(d, [])) or 'cerrado'}")
    print(f"Usuario:     {usuario['email']}")

    if rest("GET", "restaurants", select="id", slug=f"eq.{slug}"):
        raise SystemExit(f"Ya existe un restaurante con el slug «{slug}».")
    if not aplicar:
        print("\nSimulacro: no se ha creado nada. Repite con --aplicar.")
        return

    rest_ = rest("POST", "restaurants", {
        "name": ficha["nombre"], "slug": slug, "domain": dominio,
        "address": ficha.get("direccion"), "phone": ficha.get("telefono"), "email": ficha.get("email"),
        "website": ficha.get("web"), "timezone": "Europe/Madrid",
        "reservation_duration_minutes": int(ficha.get("duracion_minutos", 90)),
        "max_party_size": int(ficha.get("max_comensales", 10)),
        "min_advance_hours": int(ficha.get("antelacion_minima_horas", 1)),
        "max_advance_days": int(ficha.get("antelacion_maxima_dias", 60)),
    })[0]
    rid = rest_["id"]
    print(f"\n✓ Restaurante creado ({rid})")

    try:
        filas = []
        for d in range(7):
            t = horario.get(d, [])
            filas.append({"restaurant_id": rid, "day_of_week": d, "is_open": bool(t),
                          "opens_at": t[0][0] if t else None, "closes_at": t[0][1] if t else None,
                          "opens_at_2": t[1][0] if len(t) > 1 else None, "closes_at_2": t[1][1] if len(t) > 1 else None})
        rest("POST", "business_hours", filas)
        print("✓ Horario")
        if ficha.get("cierres"):
            rest("POST", "blocked_days", [{"restaurant_id": rid, "date": f, "reason": "Cierre"} for f in ficha["cierres"]])
            print(f"✓ {len(ficha['cierres'])} días de cierre")
        if lista_mesas:
            rest("POST", "restaurant_tables",
                 [{**t, "restaurant_id": rid, "sort_order": i} for i, t in enumerate(lista_mesas)])
            print(f"✓ {len(lista_mesas)} mesas")

        clave = usuario.get("clave") or "Cita-" + secrets.token_urlsafe(9)
        u = auth_admin("POST", "users", {
            "email": usuario["email"], "password": clave, "email_confirm": True,
            "app_metadata": {"restaurant_id": rid, "role": "admin"},
            "user_metadata": {"full_name": usuario.get("nombre", "")},
        })
        # El disparador handle_new_user crea el perfil SIN restaurante: GoTrue
        # guarda app_metadata después de insertar el usuario. Se asigna aquí.
        datos = {"restaurant_id": rid, "role": "admin", "full_name": usuario.get("nombre")}
        if rest("GET", "profiles", select="id", id=f"eq.{u['id']}"):
            rest("PATCH", "profiles", datos, id=f"eq.{u['id']}")
        else:
            rest("POST", "profiles", {"id": u["id"], **datos})
        print(f"✓ Usuario {usuario['email']}")
    except Exception:
        print("✗ Falló a medias. Para deshacerlo: python scripts/clientes/baja.py", slug, "--aplicar")
        raise

    try:
        cloudflare("PUT", "accounts/{cuenta}/workers/domains",
                   {"environment": "production", "hostname": dominio, "service": WORKER, "zone_id": ZONA_CF})
        print(f"✓ Dominio {dominio} conectado (el certificado tarda unos minutos)")
    except ErrorApi as e:
        print(f"✗ No se pudo conectar el dominio: {e}\n  Añádelo a mano en Workers → app → Dominios.")

    print(f"""
Listo. Datos para el cliente:
  Panel:    https://app.{DOMINIO_BASE}/login
  Usuario:  {usuario['email']}
  Clave:    {clave}
  Reservas: https://{dominio}/reservar   (el enlace para su web, Google e Instagram)
""")


if __name__ == "__main__":
    main()
