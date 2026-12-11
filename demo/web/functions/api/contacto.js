/**
 * Recoge el formulario de contacto y lo manda por correo con Resend.
 * Versión Cloudflare Pages Function (la de Vercel sigue en api/contacto.js).
 *
 * Antes la única forma de contactar era un enlace `mailto:`. En móvil —que es
 * por donde entra este público— abre un cliente de correo que mucha gente con
 * Gmail o webmail no tiene configurado, así que el clic se perdía en silencio
 * y no había forma de medir cuántos se perdían.
 */

const DESTINO = "pablo.fernandez@cita-lista.es";

function esc(s) {
  return String(s ?? "")
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

const json = (status, obj) =>
  new Response(JSON.stringify(obj), { status, headers: { "Content-Type": "application/json; charset=utf-8" } });

export async function onRequestPost({ request, env }) {
  const tipo = String(request.headers.get("content-type") || "");
  let datos = {};
  try {
    if (tipo.includes("application/json")) datos = await request.json();
    else if (tipo.includes("form-urlencoded") || tipo.includes("multipart/form-data")) {
      datos = Object.fromEntries((await request.formData()).entries());
    } else {
      const t = await request.text();
      try { datos = JSON.parse(t); } catch { datos = Object.fromEntries(new URLSearchParams(t)); }
    }
  } catch { datos = {}; }
  datos = datos || {};

  // Trampa para robots: es un campo oculto que una persona nunca rellena.
  // Se responde 200 a propósito para que el bot crea que ha funcionado y no
  // reintente por otra vía.
  if (datos.web_url) return json(200, { ok: true });

  const nombre = String(datos.nombre || "").trim();
  const restaurante = String(datos.restaurante || "").trim();
  const email = String(datos.email || "").trim();
  const telefono = String(datos.telefono || "").trim();
  const mesas = String(datos.mesas || "").trim();
  const tieneWeb = String(datos.tiene_web || "").trim();
  const mensaje = String(datos.mensaje || "").trim();
  // De qué campaña o enlace viene la solicitud (lo rellena formulario.js).
  const origen = String(datos.origen || "").trim().slice(0, 200);
  const preferencia = String(datos.preferencia || "").trim().slice(0, 80);
  // Identificador de clic de Google Ads: permite subir después la conversión
  // a Google Ads sin poner su etiqueta ni cookies en la web.
  const gclid = String(datos.gclid || "").trim().slice(0, 200);
  const pagina = String(datos.pagina || "").trim().slice(0, 120);

  if (!nombre || !restaurante || !email) {
    return json(400, { ok: false, error: "Faltan nombre, restaurante o email." });
  }
  // El consentimiento es la base jurídica del tratamiento: sin él no se recoge
  // nada. Se comprueba también aquí y no solo con el `required` del HTML, que
  // se salta cualquiera que envíe la petición a mano.
  const consiente = datos.consiento;
  if (!(consiente === true || consiente === "on" || consiente === "true" || consiente === "1")) {
    return json(400, { ok: false, error: "Hay que aceptar el tratamiento de datos para poder contestarte." });
  }
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(email)) {
    return json(400, { ok: false, error: "Ese correo no parece válido." });
  }
  // Un mensaje larguísimo es casi siempre spam, y de paso acota el tamaño.
  if (mensaje.length > 4000) {
    return json(400, { ok: false, error: "El mensaje es demasiado largo." });
  }

  // 1) Guardarla en la base de datos: así se puede hacer el seguimiento aunque
  // el aviso por correo se pierda, y medir de qué anuncio vino.
  const guardada = await guardar(env, {
    nombre: nombre.slice(0, 200), restaurante: restaurante.slice(0, 200), email: email.slice(0, 200),
    telefono: telefono.slice(0, 50) || null, mesas: mesas.slice(0, 50) || null,
    tiene_web: tieneWeb.slice(0, 80) || null, preferencia: preferencia || null,
    mensaje: mensaje || null, origen: origen || null, pagina: pagina || null, gclid: gclid || null,
  });

  const clave = env.RESEND_API_KEY;
  const remitente = env.RESEND_FROM_EMAIL;
  if (!clave || !remitente) {
    console.error("Faltan RESEND_API_KEY o RESEND_FROM_EMAIL en el entorno");
    return guardada ? exito(tipo) : json(500, { ok: false, error: "El formulario no está disponible ahora mismo." });
  }

  const filas = [
    ["Nombre", nombre],
    ["Restaurante", restaurante],
    ["Email", email],
    ["Teléfono", telefono || "—"],
    ["Mesas", mesas || "—"],
    ["¿Tiene web?", tieneWeb || "—"],
    ["Cómo prefiere empezar", preferencia || "—"],
    ["Origen", origen || "directo"],
    ["Página", pagina || "—"],
    ["Google Ads", gclid ? "sí (gclid)" : "no"],
  ];

  const texto =
    filas.map(([k, v]) => `${k}: ${v}`).join("\n") +
    (mensaje ? `\n\nMensaje:\n${mensaje}` : "");

  const html =
    `<h2 style="font-family:system-ui">Nueva solicitud de prueba</h2>` +
    `<table style="font-family:system-ui;border-collapse:collapse">` +
    filas.map(([k, v]) =>
      `<tr><td style="padding:4px 12px 4px 0"><b>${esc(k)}</b></td><td>${esc(v)}</td></tr>`
    ).join("") +
    `</table>` +
    (mensaje ? `<p style="font-family:system-ui"><b>Mensaje:</b><br>${esc(mensaje).replace(/\n/g, "<br>")}</p>` : "");

  try {
    const r = await fetch("https://api.resend.com/emails", {
      method: "POST",
      headers: { Authorization: `Bearer ${clave}`, "Content-Type": "application/json" },
      body: JSON.stringify({
        from: remitente,
        to: [DESTINO],
        // Así se puede responder al restaurante directamente desde el aviso.
        reply_to: email,
        subject: `Cita-Lista · ${restaurante} (${nombre})`,
        text: texto,
        html,
      }),
    });

    if (!r.ok) {
      console.error("Resend respondió", r.status, await r.text());
      if (!guardada) return json(502, { ok: false, error: "No se pudo enviar. Escríbeme a " + DESTINO });
    }
    return exito(tipo);
  } catch (e) {
    console.error("Fallo enviando el formulario:", e);
    return guardada ? exito(tipo) : json(502, { ok: false, error: "No se pudo enviar. Escríbeme a " + DESTINO });
  }
}

// Sin JavaScript el navegador envía el formulario a pelo y esperaría ver
// JSON en pantalla. En ese caso se redirige a una página de gracias.
function exito(tipo) {
  if (tipo.includes("form-urlencoded") || tipo.includes("multipart/form-data")) {
    return new Response(null, { status: 303, headers: { Location: "/gracias" } });
  }
  return json(200, { ok: true });
}

async function guardar(env, fila) {
  const url = env.SUPABASE_URL, clave = env.SUPABASE_SERVICE_ROLE_KEY;
  if (!url || !clave) { console.error("Faltan SUPABASE_URL o SUPABASE_SERVICE_ROLE_KEY"); return false; }
  try {
    const r = await fetch(`${url}/rest/v1/solicitudes_web`, {
      method: "POST",
      headers: { apikey: clave, Authorization: `Bearer ${clave}`, "Content-Type": "application/json", Prefer: "return=minimal" },
      body: JSON.stringify(fila),
    });
    if (!r.ok) { console.error("Supabase respondió", r.status, await r.text()); return false; }
    return true;
  } catch (e) { console.error("Fallo guardando la solicitud:", e); return false; }
}

export function onRequest() {
  return new Response(JSON.stringify({ ok: false, error: "Método no permitido" }), {
    status: 405, headers: { Allow: "POST", "Content-Type": "application/json; charset=utf-8" },
  });
}
