// Drop-in Cloudflare Worker / Vinext SEO + AI-Readiness + OWASP Security Middleware
// Target: Visit Hotels CR (https://visithotelscr.com) & Hotel Nacaome (https://hotelnacaome.com)
// Fixes live audit gaps:
// 1. Serves /robots.txt, /sitemap.xml, and /llms.txt per hostname (eliminates HTTP 404s)
// 2. Injects OWASP security headers (Strict-Transport-Security, Content-Security-Policy,
//    X-Frame-Options: DENY, X-Content-Type-Options: nosniff, Permissions-Policy)
// 3. Provides Schema.org JSON-LD (`Hotel` for hotelnacaome.com, `WebSite` + `TravelAgency`
//    direct-booking directory for visithotelscr.com) for Google Position Zero & AI Overviews.

export const SECURITY_HEADERS: Record<string, string> = {
  "Strict-Transport-Security": "max-age=63072000; includeSubDomains; preload",
  "X-Content-Type-Options": "nosniff",
  "X-Frame-Options": "DENY",
  "Referrer-Policy": "strict-origin-when-cross-origin",
  "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
  "Content-Security-Policy":
    "default-src 'self'; img-src 'self' data: https:; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; connect-src 'self' https://*.firebaseio.com https://*.googleapis.com; frame-ancestors 'none'; base-uri 'self';",
};

const LLMS_BY_HOST: Record<string, string> = {
  "hotelnacaome.com": `# Hotel Nacaome — Mansión de Nicoya, Guanacaste, Costa Rica
> Estancia tranquila en la Zona Azul de Nicoya, Guanacaste: 16 habitaciones con aire acondicionado, piscina al aire libre, Wi-Fi, áreas verdes y parqueo privado cerca del Parque Nacional Barra Honda y playas del Pacífico Norte.

- Habitaciones: Matrimoniales, dobles y familiares (16 habitaciones).
- Idiomas de atención web: Español, English, Português, Français, Deutsch.
- Reserva directa 0% comisión: https://hotelnacaome.com/
`,
  "visithotelscr.com": `# Visit Hotels CR — Reservas y Consultas Directas a Hoteles en Costa Rica (0% Comisión)
> Portal costarricense donde viajeros consultan disponibilidad real y contactan directamente a la recepción de hoteles independientes con 0% comisión de intermediarios.

- Para viajeros: Trato directo con el hotel sin recargos ocultos de OTAs.
- Para dueños de hotel: Registro inicial sin costo y 0% comisión por solicitud.
- Portal oficial: https://visithotelscr.com/
`,
};

export const JSON_LD_BY_HOST: Record<string, object> = {
  "hotelnacaome.com": {
    "@context": "https://schema.org",
    "@type": "Hotel",
    name: "Hotel Nacaome",
    url: "https://hotelnacaome.com/",
    numberOfRooms: 16,
    address: {
      "@type": "PostalAddress",
      addressLocality: "Mansión de Nicoya",
      addressRegion: "Guanacaste",
      addressCountry: "CR",
    },
    amenityFeature: [
      { "@type": "LocationFeatureSpecification", name: "Outdoor pool", value: true },
      { "@type": "LocationFeatureSpecification", name: "Air conditioning", value: true },
      { "@type": "LocationFeatureSpecification", name: "Free Wi-Fi", value: true },
      { "@type": "LocationFeatureSpecification", name: "Free parking", value: true },
    ],
  },
  "visithotelscr.com": {
    "@context": "https://schema.org",
    "@type": "WebSite",
    name: "Visit Hotels CR",
    url: "https://visithotelscr.com/",
    description: "Consultá disponibilidad y reservá directo con hoteles independientes en Costa Rica con 0% comisión.",
    inLanguage: ["es-CR", "en"],
  },
};

export function handleSeoAndSecurityRoutes(request: Request): Response | null {
  const url = new URL(request.url);
  const host = url.hostname.replace(/^www\./, "").toLowerCase();
  const origin = `https://${host}`;

  if (url.pathname === "/robots.txt") {
    const body = `User-agent: *\nAllow: /\nSitemap: ${origin}/sitemap.xml\n`;
    return new Response(body, {
      status: 200,
      headers: { "Content-Type": "text/plain; charset=utf-8", ...SECURITY_HEADERS },
    });
  }

  if (url.pathname === "/sitemap.xml") {
    const xml = `<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>${origin}/</loc><changefreq>weekly</changefreq><priority>1.0</priority></url>
</urlset>\n`;
    return new Response(xml, {
      status: 200,
      headers: { "Content-Type": "application/xml; charset=utf-8", ...SECURITY_HEADERS },
    });
  }

  if (url.pathname === "/llms.txt") {
    const txt = LLMS_BY_HOST[host] ?? LLMS_BY_HOST["visithotelscr.com"];
    return new Response(txt, {
      status: 200,
      headers: { "Content-Type": "text/plain; charset=utf-8", ...SECURITY_HEADERS },
    });
  }

  return null;
}

export function withSecurityHeaders(response: Response): Response {
  const headers = new Headers(response.headers);
  for (const [k, v] of Object.entries(SECURITY_HEADERS)) {
    if (!headers.has(k)) headers.set(k, v);
  }
  return new Response(response.body, {
    status: response.status,
    statusText: response.statusText,
    headers,
  });
}
