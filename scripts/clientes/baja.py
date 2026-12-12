"""Borra un restaurante cliente y todo lo suyo (reservas, mesas, usuarios, dominio).

    python scripts/clientes/baja.py <slug>            # simulacro
    python scripts/clientes/baja.py <slug> --aplicar  # lo borra de verdad

No se puede deshacer. Antes de borrar a un cliente real, exporta sus datos.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from comun import ErrorApi, auth_admin, cloudflare, rest, restaurante_por_slug  # noqa: E402

PROTEGIDOS = {"restaurante-demo"}


def main():
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    slug = sys.argv[1]
    if slug in PROTEGIDOS:
        raise SystemExit("Ese es el restaurante de la demo: no se borra.")
    r = restaurante_por_slug(slug)
    # Usuarios del restaurante: por su perfil y por app_metadata (un alta que
    # falló a medias deja el usuario con el perfil aún sin restaurante).
    ids = {p["id"] for p in rest("GET", "profiles", select="id", restaurant_id=f"eq.{r['id']}")}
    for u in auth_admin("GET", "users?per_page=1000").get("users", []):
        if (u.get("app_metadata") or {}).get("restaurant_id") == r["id"]:
            ids.add(u["id"])
    perfiles = [{"id": i} for i in ids]
    reservas = rest("GET", "reservations", select="id", restaurant_id=f"eq.{r['id']}")
    print(f"{r['name']} ({slug}) · dominio {r.get('domain')} · {len(reservas)} reservas · {len(perfiles)} usuarios")
    if "--aplicar" not in sys.argv:
        print("Simulacro: no se ha borrado nada. Repite con --aplicar.")
        return

    if r.get("domain"):
        try:
            for d in cloudflare("GET", "accounts/{cuenta}/workers/domains"):
                if d["hostname"] == r["domain"]:
                    cloudflare("DELETE", f"accounts/{{cuenta}}/workers/domains/{d['id']}")
                    print(f"✓ Dominio {r['domain']} desconectado")
        except ErrorApi as e:
            print(f"✗ Dominio: {e}")
    for p in perfiles:
        auth_admin("DELETE", f"users/{p['id']}")
    print(f"✓ {len(perfiles)} usuarios borrados")
    rest("DELETE", "restaurants", id=f"eq.{r['id']}")  # en cascada: mesas, reservas, comensales…
    print("✓ Restaurante borrado")


if __name__ == "__main__":
    main()
