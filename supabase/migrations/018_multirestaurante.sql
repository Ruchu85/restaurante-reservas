-- ============================================================
-- MIGRACIÓN 018: VARIOS RESTAURANTES EN UN SOLO DESPLIEGUE
-- ============================================================

-- 1. Dominio público de cada restaurante (casapepe.cita-lista.es).
--    Las páginas de reserva resuelven el restaurante por el dominio de la
--    petición; null = se sirve el del entorno (la demo).
alter table restaurants add column if not exists domain text;
create unique index if not exists restaurants_domain_key on restaurants (lower(domain));

-- 2. Alta de usuarios: antes TODO usuario nuevo quedaba como admin del
--    restaurante de demo, y el registro público de Supabase está abierto:
--    cualquiera podía darse de alta y modificar la demo. Ahora el restaurante
--    sale de app_metadata, que solo puede fijar la clave de servicio (el script
--    de alta). Sin él, el perfil se crea sin restaurante y no entra al panel.
--    La rama del salón (otra app que comparte la base de datos) no cambia.
create or replace function public.handle_new_user()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
declare
  app_type text := new.raw_user_meta_data->>'app';
  rest_id  uuid := nullif(new.raw_app_meta_data->>'restaurant_id', '')::uuid;
  rol      text := coalesce(nullif(new.raw_app_meta_data->>'role', ''), 'admin');
begin
  if app_type = 'salon' then
    insert into public.profiles (id, salon_id, role)
    values (new.id, '00000000-0000-0000-0000-000000000001', 'admin')
    on conflict (id) do nothing;
  else
    insert into public.profiles (id, restaurant_id, role, full_name)
    values (new.id, rest_id, case when rol in ('admin', 'staff') then rol else 'staff' end,
            new.raw_user_meta_data->>'full_name')
    on conflict (id) do nothing;
  end if;
  return new;
end;
$$;
