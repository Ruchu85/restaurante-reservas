import { afterEach, describe, expect, it } from "vitest";
import { remitente } from "@/lib/email";

describe("remitente de los correos", () => {
  const original = process.env.RESEND_FROM_EMAIL;
  afterEach(() => {
    process.env.RESEND_FROM_EMAIL = original;
  });

  it("pone el nombre del restaurante aunque el entorno traiga otro", () => {
    process.env.RESEND_FROM_EMAIL = "Restaurante Demo <reservas@cita-lista.es>";
    expect(remitente("Casa Pepe")).toBe('"Casa Pepe" <reservas@cita-lista.es>');
  });

  it("acepta una dirección sin nombre en el entorno", () => {
    process.env.RESEND_FROM_EMAIL = "reservas@cita-lista.es";
    expect(remitente("Casa Pepe")).toBe('"Casa Pepe" <reservas@cita-lista.es>');
  });

  it("quita caracteres que romperían la cabecera", () => {
    process.env.RESEND_FROM_EMAIL = "reservas@cita-lista.es";
    expect(remitente('Bar "El <Rincón>"\r\n')).toBe('"Bar El Rincón" <reservas@cita-lista.es>');
  });
});
