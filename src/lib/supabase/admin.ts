import { cache } from "react";
import { headers } from "next/headers";
import { createClient } from "@supabase/supabase-js";

/**
 * La portada y la imagen para compartir se generan al compilar (`revalidate`)
 * y consultan Supabase con la clave de servicio. En Vercel esa clave existe, pero
 * el CI de GitHub no la tiene —y no conviene copiarla allí—, así que el build
 * reventaba con «supabaseKey is required» y el CI llevaba semanas en rojo.
 *
 * Solo dentro de GitHub Actions se usa una clave falsa: las consultas devuelven
 * vacío, las páginas pintan su versión de reserva y el build termina. Ese CI no
 * publica nada. En cualquier otro entorno, sin clave real falla como siempre.
 */
const CLAVE_FALSA_PARA_EL_CI = "clave-falsa-solo-para-el-ci-de-github";

export function createAdminClient() {
  const claveServicio =
    process.env.SUPABASE_SERVICE_ROLE_KEY ||
    (process.env.GITHUB_ACTIONS === "true" ? CLAVE_FALSA_PARA_EL_CI : undefined);

  return createClient(
    process.env.NEXT_PUBLIC_SUPABASE_URL!,
    claveServicio!,
    { auth: { autoRefreshToken: false, persistSession: false } }
  );
}

/**
 * Restaurante del entorno (`NEXT_PUBLIC_RESTAURANT_SLUG`): el de la demo.
 * Lo usan la portada y la imagen para compartir, que se cachean por ruta y no
 * pueden depender del dominio de la petición.
 */
export async function getRestaurantIdDelEntorno(): Promise<string | null> {
  const slug = process.env.NEXT_PUBLIC_RESTAURANT_SLUG || "restaurante-demo";
  const admin = createAdminClient();
  const { data } = await admin
    .from("restaurants")
    .select("id")
    .eq("slug", slug)
    .single();
  return data?.id ?? null;
}

/** Dominio de la petición en curso, sin puerto y en minúsculas. */
async function dominioDeLaPeticion(): Promise<string | null> {
  try {
    const h = await headers();
    const host = h.get("x-forwarded-host") || h.get("host");
    return host ? host.split(":")[0].toLowerCase() : null;
  } catch {
    // Fuera de una petición (build, tareas programadas) no hay cabeceras.
    return null;
  }
}

/**
 * Restaurante de las páginas públicas de reserva.
 *
 * Un solo despliegue sirve a todos los restaurantes: cada uno tiene su dominio
 * (`casapepe.cita-lista.es`) guardado en `restaurants.domain`. Si el dominio de
 * la petición no es de ningún restaurante —app.cita-lista.es, localhost—, se usa
 * el del entorno, que es la demo.
 */
export const getRestaurantId = cache(async function getRestaurantId(): Promise<string | null> {
  const dominio = await dominioDeLaPeticion();
  if (dominio) {
    const admin = createAdminClient();
    const { data } = await admin
      .from("restaurants")
      .select("id")
      .eq("domain", dominio)
      .maybeSingle();
    if (data?.id) return data.id as string;
  }
  return getRestaurantIdDelEntorno();
});
