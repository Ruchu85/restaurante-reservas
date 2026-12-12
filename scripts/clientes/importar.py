"""Importa reservas exportadas de CoverManager, TheFork Manager u otro sistema.

    python scripts/clientes/importar.py <slug> reservas.csv            # simulacro con informe
    python scripts/clientes/importar.py <slug> reservas.xlsx --aplicar # las carga de verdad

Opciones:
    --origen NOMBRE   texto para la nota interna (por defecto, «el sistema anterior»)
    --solo-futuras    no carga el historial, solo las reservas desde hoy

Lee CSV (coma o punto y coma, UTF-8 o Latin-1) y Excel (.xlsx). Reconoce las
columnas por su nombre, en castellano o en inglés: fecha, hora (o fecha y hora
juntas), nombre, apellidos, teléfono, email, personas/pax/comensales, estado,
mesa y notas. Si falta alguna imprescindible, dice cuál y qué columnas ha visto.

- Cada reserva crea o actualiza la ficha del cliente (agrupada por teléfono,
  igual que en la app), así que el historial alimenta visitas y plantones.
- La mesa se asigna si su nombre coincide con una del restaurante y está libre;
  si no, la reserva entra sin mesa y se avisa en el informe.
- Volver a lanzarlo no duplica: se salta lo que ya existe (misma hora, nombre y
  número de personas).
"""
import csv
import io
import sys
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).parent))
from comun import ErrorApi, normalizar_telefono, rest, restaurante_por_slug, simple  # noqa: E402

MADRID = ZoneInfo("Europe/Madrid")

# Nombres de columna reconocidos (ya pasados por simple()). El orden importa:
# «personas» va antes que «nombre» porque TheFork llama «Guests» al número.
COLUMNAS = {
    "fechahora": ["fechayhora", "fechahora", "datetime", "fechaybora", "inicio", "startdate", "starttime", "bookingdatetime", "reservationdatetime"],
    "fecha": ["fecha", "date", "dia", "fechareserva", "fechadelareserva", "reservationdate", "bookingdate", "day"],
    "hora": ["hora", "time", "horareserva", "horadelareserva", "horario", "hour", "reservationtime", "bookingtime"],
    "personas": ["personas", "pax", "comensales", "covers", "cubiertos", "guests", "numberofguests", "partysize",
                 "people", "npersonas", "numpersonas", "numerodepersonas", "numerodecomensales", "adultos", "nbguests"],
    "nombre": ["nombre", "name", "firstname", "nombrecliente", "cliente", "customer", "customername", "guestname",
               "nombreycognombres", "nombreyapellidos", "fullname", "comensal", "titular"],
    "apellidos": ["apellidos", "apellido", "lastname", "surname", "familyname"],
    "telefono": ["telefono", "tel", "phone", "movil", "mobile", "phonenumber", "telefonocliente", "celular", "telefonomovil"],
    "email": ["email", "correo", "mail", "emailcliente", "correoelectronico", "emailaddress"],
    "estado": ["estado", "status", "state", "estadoreserva", "bookingstatus"],
    "mesa": ["mesa", "mesas", "table", "tables", "tablename", "numerodemesa", "ndemesa"],
    "notas": ["notas", "nota", "comentarios", "comentario", "observaciones", "notes", "comments", "specialrequests",
              "peticiones", "peticionesespeciales", "requests", "comentariodelcliente"],
}


def leer(ruta: Path):
    if ruta.suffix.lower() in (".xlsx", ".xlsm"):
        try:
            import openpyxl
        except ImportError:
            raise SystemExit("Para leer Excel hace falta openpyxl (pip install openpyxl), o guárdalo como CSV.")
        hoja = openpyxl.load_workbook(ruta, read_only=True, data_only=True).active
        filas = [list(f) for f in hoja.iter_rows(values_only=True)]
    else:
        crudo = ruta.read_bytes()
        for cod in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                texto = crudo.decode(cod)
                break
            except UnicodeDecodeError:
                continue
        dialecto = csv.Sniffer().sniff(texto[:5000], delimiters=",;\t")
        filas = list(csv.reader(io.StringIO(texto), dialecto))
    # La cabecera es la primera fila con al menos tres columnas reconocibles
    # (algunos exportes llevan antes un título o la fecha del informe).
    conocidas = {n for lista in COLUMNAS.values() for n in lista}
    for i, f in enumerate(filas[:15]):
        if sum(simple(c) in conocidas for c in f) >= 3:
            return [str(c or "").strip() for c in f], [x for x in filas[i + 1:] if any(str(c or "").strip() for c in x)]
    raise SystemExit("No encuentro la fila de cabecera. Primeras filas:\n" + "\n".join(map(str, filas[:5])))


def mapear(cabecera):
    usado, mapa = set(), {}
    for campo, nombres in COLUMNAS.items():
        for i, c in enumerate(cabecera):
            if i not in usado and simple(c) in nombres:
                mapa[campo] = i
                usado.add(i)
                break
    return mapa


def orden_fecha(valores):
    """'dm' o 'md' para fechas con barras: si alguna tiene el primer número >12 es día/mes."""
    for v in valores:
        if isinstance(v, (datetime, date)):
            continue
        p = str(v).strip().split(" ")[0].replace("-", "/").replace(".", "/").split("/")
        if len(p) == 3 and len(p[0]) <= 2 and p[0].isdigit() and p[1].isdigit():
            if int(p[0]) > 12:
                return "dm"
            if int(p[1]) > 12:
                return "md"
    return "dm"


def a_fecha(v, orden):
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    t = str(v).strip().split(" ")[0].split("T")[0]
    if not t:
        raise ValueError("fecha vacía")
    p = t.replace("-", "/").replace(".", "/").split("/")
    if len(p) != 3 or not all(x.isdigit() for x in p):
        raise ValueError(f"fecha no válida «{t}»")
    if len(p[0]) == 4:
        return date(int(p[0]), int(p[1]), int(p[2]))
    a = int(p[2]) + (2000 if len(p[2]) == 2 else 0)
    d, m = (int(p[0]), int(p[1])) if orden == "dm" else (int(p[1]), int(p[0]))
    return date(a, m, d)


def a_hora(v):
    if isinstance(v, datetime):
        return v.time()
    if isinstance(v, time):
        return v
    if isinstance(v, (int, float)) and 0 <= v < 1:  # fracción de día de Excel
        minutos = round(v * 24 * 60)
        return time(minutos // 60, minutos % 60)
    t = str(v).strip().lower().replace("h", ":").replace(".", ":")
    if " " in t and ":" in t.split(" ")[-1]:
        t = t.split(" ")[-1]  # «12/01/2027 21:30»
    pm = t.endswith("pm")
    t = t.replace("am", "").replace("pm", "").strip().rstrip(":")
    hh, _, mm = t.partition(":")
    h = int(hh) + (12 if pm and int(hh) < 12 else 0)
    return time(h % 24, int((mm or "0")[:2]))


def a_estado(v, inicio, ahora):
    s = simple(v)
    if any(k in s for k in ("cancel", "anulad", "rechaz", "denied", "refused")):
        return "cancelled"
    if any(k in s for k in ("noshow", "nopresent", "novino", "noacudi", "noseprese", "ausente")):
        return "no_show"
    if any(k in s for k in ("complet", "finaliz", "liberad", "terminad", "left", "served", "pagad", "cerrad", "atendid", "seated", "sentad", "enmesa", "llego")):
        return "completed" if inicio < ahora else "seated"
    # Confirmada, pendiente, reservada… Si ya pasó, se da por atendida.
    return "completed" if inicio < ahora else "confirmed"


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(args) < 2:
        raise SystemExit(__doc__)
    slug, ruta = args[0], Path(args[1])
    aplicar = "--aplicar" in sys.argv
    solo_futuras = "--solo-futuras" in sys.argv
    origen = "el sistema anterior"
    if "--origen" in sys.argv:
        origen = sys.argv[sys.argv.index("--origen") + 1]
        args = [a for a in args if a != origen]

    r = restaurante_por_slug(slug)
    rid, duracion = r["id"], int(r.get("reservation_duration_minutes") or 90)
    cabecera, filas = leer(ruta)
    mapa = mapear(cabecera)
    print(f"{r['name']}: {len(filas)} filas en {ruta.name}")
    print("Columnas reconocidas: " + ", ".join(f"{k} = «{cabecera[i]}»" for k, i in mapa.items()))
    faltan = [c for c in ("nombre", "personas") if c not in mapa]
    if "fechahora" not in mapa and "fecha" not in mapa:
        faltan.append("fecha")
    if "fechahora" not in mapa and "hora" not in mapa:
        faltan.append("hora")
    if faltan:
        raise SystemExit(f"Faltan columnas imprescindibles: {', '.join(faltan)}.\nCabecera del archivo: {cabecera}")
    if "telefono" not in mapa:
        print("Aviso: no hay columna de teléfono; no se crearán fichas de cliente.")

    col = lambda f, k: f[mapa[k]] if k in mapa and mapa[k] < len(f) else None  # noqa: E731
    orden = orden_fecha(col(f, "fechahora" if "fechahora" in mapa else "fecha") for f in filas)
    mesas = {simple(m["name"]): m["id"] for m in rest("GET", "restaurant_tables", select="id,name", restaurant_id=f"eq.{rid}")}
    ahora = datetime.now(timezone.utc)

    preparadas, errores = [], []
    for n, f in enumerate(filas, start=2):
        try:
            if "fechahora" in mapa:
                v = col(f, "fechahora")
                dia, hora = a_fecha(v, orden), a_hora(v)
            else:
                dia, hora = a_fecha(col(f, "fecha"), orden), a_hora(col(f, "hora"))
            inicio = datetime.combine(dia, hora, MADRID).astimezone(timezone.utc)
            pax = int(float(str(col(f, "personas") or "0").replace(",", ".")))
            if pax < 1:
                raise ValueError("personas vacío")
            nombre = " ".join(str(x).strip() for x in (col(f, "nombre"), col(f, "apellidos")) if x and str(x).strip())
            if not nombre:
                raise ValueError("sin nombre")
        except (ValueError, TypeError, IndexError) as e:
            errores.append(f"fila {n}: {e} → {f}")
            continue
        if solo_futuras and inicio < ahora:
            continue
        email = str(col(f, "email") or "").strip() or None
        preparadas.append({
            "inicio": inicio, "fin": inicio + timedelta(minutes=duracion), "pax": pax, "nombre": nombre[:120],
            "telefono": normalizar_telefono(col(f, "telefono")), "email": email if email and "@" in email else None,
            "estado": a_estado(col(f, "estado"), inicio, ahora),
            "mesa": mesas.get(simple(col(f, "mesa"))) if col(f, "mesa") else None,
            "mesa_texto": str(col(f, "mesa") or "").strip(),
            "notas": str(col(f, "notas") or "").strip()[:1000] or None,
        })

    estados = Counter(p["estado"] for p in preparadas)
    futuras = [p for p in preparadas if p["inicio"] >= ahora]
    sin_mesa = sum(1 for p in preparadas if p["mesa_texto"] and not p["mesa"])
    print(f"\nPreparadas: {len(preparadas)} ({len(futuras)} futuras, {len(preparadas) - len(futuras)} de historial)")
    print("Estados: " + ", ".join(f"{k} {v}" for k, v in estados.most_common()))
    print(f"Fichas de cliente: {len({p['telefono'] for p in preparadas if p['telefono']})} teléfonos distintos")
    if sin_mesa:
        print(f"Mesas que no coinciden con las del restaurante: {sin_mesa} (entrarán sin mesa)")
    if errores:
        print(f"Filas que no se pueden leer: {len(errores)}")
        for e in errores[:10]:
            print("   ", e)
    if preparadas:
        print("Ejemplo: " + ", ".join(f"{p['inicio'].astimezone(MADRID):%d/%m/%Y %H:%M} {p['nombre']} ({p['pax']})" for p in preparadas[:3]))
    if not aplicar:
        print("\nSimulacro: no se ha cargado nada. Repite con --aplicar.")
        return

    existentes = {(x["starts_at"][:16], simple(x["guest_name"]), x["party_size"])
                  for x in rest("GET", "reservations", select="starts_at,guest_name,party_size", restaurant_id=f"eq.{rid}")}
    fichas, creadas, saltadas, sin_mesa_conflicto = {}, 0, 0, 0
    for p in preparadas:
        clave = (p["inicio"].strftime("%Y-%m-%dT%H:%M"), simple(p["nombre"]), p["pax"])
        if clave in existentes:
            saltadas += 1
            continue
        guest_id = None
        if p["telefono"]:
            if p["telefono"] not in fichas:
                hay = rest("GET", "guests", select="id,email", restaurant_id=f"eq.{rid}", phone=f"eq.{p['telefono']}")
                if hay:
                    fichas[p["telefono"]] = hay[0]["id"]
                    if p["email"] and not hay[0]["email"]:
                        rest("PATCH", "guests", {"email": p["email"]}, id=f"eq.{hay[0]['id']}")
                else:
                    fichas[p["telefono"]] = rest("POST", "guests", {"restaurant_id": rid, "phone": p["telefono"],
                                                                    "name": p["nombre"], "email": p["email"]})[0]["id"]
            guest_id = fichas[p["telefono"]]
        fila = {"restaurant_id": rid, "guest_id": guest_id, "guest_name": p["nombre"], "guest_phone": p["telefono"],
                "guest_email": p["email"], "party_size": p["pax"], "starts_at": p["inicio"].isoformat(),
                "ends_at": p["fin"].isoformat(), "status": p["estado"], "source": "admin", "notes": p["notas"],
                "internal_notes": f"Importada de {origen}" + (f" (mesa {p['mesa_texto']})" if p["mesa_texto"] else ""),
                "table_id": p["mesa"]}
        try:
            rest("POST", "reservations", fila)
        except ErrorApi as e:
            if "23P01" not in str(e) or not p["mesa"]:  # 23P01 = mesa ocupada (exclusión)
                raise
            # La mesa ya está ocupada a esa hora: entra sin mesa y la asigna la sala.
            rest("POST", "reservations", {**fila, "table_id": None})
            sin_mesa_conflicto += 1
        existentes.add(clave)
        creadas += 1
    print(f"\n✓ {creadas} reservas cargadas, {saltadas} ya estaban, {len(fichas)} fichas de cliente.")
    if sin_mesa_conflicto:
        print(f"  {sin_mesa_conflicto} entraron sin mesa porque la suya estaba ocupada a esa hora.")


if __name__ == "__main__":
    main()
