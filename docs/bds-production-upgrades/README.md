# BDS `<devs>` Production Upgrade Bundles ($0 Cost · Gemini + Antigravity + Position Zero SEO + OWASP)

Este directorio contiene los parches exactos, auditados con `scripts/bds_qa_ecosystem.py`, listos para aplicar en los repositorios privados de las 5 plataformas en producción sin romper ninguna ruta ni identidad visual:

1. **CONSTRUCTA CR (`escb77/constructacr` · Vercel `gicm/constructacrcom`) — Score actual en vivo: `100/100` en SEO/OWASP**
   - Archivo: [`constructacr-ai-router-gemini-helium.ts`](./constructacr-ai-router-gemini-helium.ts)
   - Qué mejora: Actualiza `DEFAULT_MODELS.gemini` del modelo deprecado `gemini-2.5-flash` a **`gemini-helium`** sobre la API estable **Gemini Interactions `v1`** (`store: false`) y añade `AbortSignal.timeout(25_000)` para erradicar los 2 timeouts de 300 s detectados en `/__server` en Vercel Telemetry.
   - En Vercel (`gicm/constructacrcom`): agregar la variable `GEMINI_API_KEY` (clave gratuita de AI Studio) para aprovechar el Free Tier directo antes de caer a otros proveedores.

2. **pracTICA (`iriesalsa/practicatecnicagit` / `maxsalsa/practicatecnica` · Vercel `gicm/practicatecnicagit`) — Score actual en vivo: `90/100`**
   - Archivo: [`practica-llms.txt`](./practica-llms.txt) -> copiar a `public/llms.txt` y asegurar exclusión en el rewrite SPA de `vercel.json` (`"/((?!api/|assets/|robots\\.txt|sitemap\\.xml|llms\\.txt).*)"`) para llevar el score a **`100/100`**.

3. **quinTICA San Carlos (`quinticasancarlos.com` · Vercel) — Score actual en vivo: `90/100`**
   - Archivo: [`quintica-llms.txt`](./quintica-llms.txt) -> copiar a `public/llms.txt` para llevar el score a **`100/100`** en descubrimiento por buscadores de IA (Google AI Overviews / Gemini / Perplexity).

4. **Visit Hotels CR (`visithotelscr.com`) & Hotel Nacaome (`hotelnacaome.com`) — Motor Vinext en Cloudflare**
   - Archivo: [`cloudflare-vinext-seo-security-middleware.ts`](./cloudflare-vinext-seo-security-middleware.ts)
   - Qué mejora: Sirve `/robots.txt`, `/sitemap.xml` y `/llms.txt` dinámicos por dominio (`200 OK`), inyecta `JSON-LD` (`Hotel` de 16 habitaciones para Nicoya y `WebSite` 0% comisión para Visit Hotels CR) e incorpora cabeceras OWASP (`Strict-Transport-Security`, `Content-Security-Policy`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`), subiendo ambos sitios a **`100/100`**.
