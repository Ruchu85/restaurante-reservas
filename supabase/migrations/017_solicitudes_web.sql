-- Solicitudes de prueba que llegan por el formulario de cita-lista.es.
-- Se guardan además del aviso por correo para poder hacer el seguimiento
-- (y medir la campaña de Google Ads con el gclid) sin depender del buzón.
create table if not exists public.solicitudes_web (
  id uuid primary key default gen_random_uuid(),
  created_at timestamptz not null default now(),
  nombre text not null,
  restaurante text not null,
  email text not null,
  telefono text,
  mesas text,
  tiene_web text,
  preferencia text,
  mensaje text,
  origen text,
  pagina text,
  gclid text,
  estado text not null default 'nueva'
    check (estado in ('nueva','contestada','prueba','cliente','descartada')),
  notas text
);

-- Solo la clave de servicio (Pages Function y scripts) puede leer y escribir:
-- RLS activado y ninguna política para anon/authenticated.
alter table public.solicitudes_web enable row level security;
revoke all on public.solicitudes_web from anon, authenticated;

create index if not exists solicitudes_web_created_at_idx on public.solicitudes_web (created_at desc);
