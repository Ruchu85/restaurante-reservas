import { defineCloudflareConfig } from "@opennextjs/cloudflare";

// Sin caché incremental: todas las páginas de la app son dinámicas (force-dynamic).
export default defineCloudflareConfig();
