"""Genera data/llamadas.html: hoja de llamadas para el móvil (toca y llama).

Tres grupos, por orden de prioridad:
  A. Pagan CoverManager o TheFork (sienten el coste que Cita-Lista quita).
  B. Ya recibieron el correo de octubre (la llamada es un seguimiento).
  C. Buenos restaurantes sin web (la web es el gancho).

La salida lleva teléfonos de negocios: va a data/, que está en .gitignore.
Uso: venv/Scripts/python.exe llamadas.py
"""
from __future__ import annotations

import html
import json
import re
import sqlite3
from pathlib import Path

BASE = Path(__file__).parent
DB = BASE / "data" / "leads.db"
OUT = BASE / "data" / "llamadas.html"

CADENAS = re.compile(
    r"famiglia|saona|lateral|cabezudos|ditaly|diaynoche|telepizza|foster|vips|"
    r"goiko|100 montaditos|tagliatella|burger king|mcdonald|kfc|taco bell|udon|ginos",
    re.I,
)
NO_MESA = re.compile(
    r"kebab|doner|d[öo]ner|pizzer[ií]a|pizza|burger|hamburgues|caf[eé]|churr|bocad|"
    r"tacos|wok|take ?away|para llevar|panader|helad|cervecer[ií]a artesana|food ?truck",
    re.I,
)


def filas(cur: sqlite3.Cursor, sql: str) -> list[dict]:
    cur.execute(sql)
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def main() -> None:
    con = sqlite3.connect(DB)
    cur = con.cursor()
    campos = "id,name,city,province,phone,email,website,rating,review_count,booking_platform,status,google_maps_url"

    a = [
        r for r in filas(cur, f"""select {campos} from leads
            where booking_platform in ('covermanager','thefork') and do_not_contact=0
              and phone is not null and phone!='' order by review_count desc""")
        if not CADENAS.search((r["name"] or "") + " " + (r["website"] or ""))
    ]
    b = filas(cur, f"""select {campos} from leads
        where status='email_sent' and do_not_contact=0 and phone is not null and phone!=''
        order by province, review_count desc""")
    c = [
        r for r in filas(cur, f"""select {campos} from leads
            where (website is null or website='') and do_not_contact=0
              and phone is not null and phone!='' and rating>=4.3 and review_count>=150
            order by review_count desc""")
        if not NO_MESA.search(r["name"] or "") and not CADENAS.search(r["name"] or "")
    ]
    vistos: set[int] = set()
    grupos = []
    for clave, titulo, lista in (
        ("A", "Pagan CoverManager o TheFork", a),
        ("B", "Recibieron el correo de octubre", b),
        ("C", "Buenas reseñas y sin web", c),
    ):
        lista = [r for r in lista if r["id"] not in vistos]
        vistos.update(r["id"] for r in lista)
        grupos.append((clave, titulo, lista))

    datos = {
        k: [
            {
                "id": r["id"],
                "n": r["name"],
                "c": r["city"] or r["province"] or "",
                "t": r["phone"],
                "e": r["email"] or "",
                "w": r["website"] or "",
                "r": r["rating"],
                "rv": r["review_count"],
                "p": r["booking_platform"],
                "m": r["google_maps_url"] or "",
            }
            for r in lista
        ]
        for k, _, lista in grupos
    }
    titulos = {k: t for k, t, _ in grupos}
    plantilla = (BASE / "templates" / "llamadas.html").read_text(encoding="utf-8")
    salida = plantilla.replace("/*DATOS*/null", json.dumps(datos, ensure_ascii=False)).replace(
        "/*TITULOS*/null", json.dumps(titulos, ensure_ascii=False)
    )
    OUT.write_text(salida, encoding="utf-8")
    for k, t, lista in grupos:
        print(f"{k} · {t}: {len(lista)}")
    print(f"-> {OUT}")


if __name__ == "__main__":
    main()
