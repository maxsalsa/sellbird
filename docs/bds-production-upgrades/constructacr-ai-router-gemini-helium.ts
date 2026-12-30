// Drop-in upgrade for escb77/constructacr -> src/lib/ai-router.server.ts
// Upgrades legacy Gemini Flash defaults -> `gemini-helium` ($0 Free Tier compatible)
// and enforces a 25s AbortSignal.timeout per provider attempt so Vercel Serverless
// `/__server` routes never hit the 300s runtime timeout observed in telemetry.

export const PROVIDER_TIMEOUT_MS = 25_000;

export const ENDPOINTS: Record<string, { url: string; env: string; images: boolean }> = {
  gemini: {
    url: "https://generativelanguage.googleapis.com/v1/interactions",
    env: "GEMINI_API_KEY",
    images: true,
  },
  groq: {
    url: "https://api.groq.com/openai/v1/chat/completions",
    env: "GROQ_API_KEY",
    images: false,
  },
  openrouter: {
    url: "https://openrouter.ai/api/v1/chat/completions",
    env: "OPENROUTER_API_KEY",
    images: true,
  },
};

export const DEFAULT_MODELS: Record<string, string> = {
  gemini: "gemini-helium",
  groq: "llama-3.3-70b-versatile",
  openrouter: "google/gemma-4-31b-it:free",
};

const DEPRECATED_GEMINI_PREFIXES = [
  "gemini-1.0",
  "gemini-1.5",
  "gemini-2.0",
  "gemini-2.5",
  "gemini-4-argon",
];

export function normalizeGeminiModel(model?: string | null): string {
  const clean = (model ?? "").trim();
  if (!clean) return DEFAULT_MODELS.gemini;
  const lower = clean.toLowerCase();
  if (DEPRECATED_GEMINI_PREFIXES.some((prefix) => lower.startsWith(prefix))) {
    return DEFAULT_MODELS.gemini;
  }
  return clean;
}

export async function callGeminiInteractionsV1(params: {
  apiKey: string;
  system: string;
  userText: string;
  model?: string;
  timeoutMs?: number;
}): Promise<{ text: string; model: string; inTok: number; outTok: number }> {
  const model = normalizeGeminiModel(params.model);
  const res = await fetch(ENDPOINTS.gemini.url, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "x-goog-api-key": params.apiKey,
    },
    body: JSON.stringify({
      model,
      system_instruction: params.system,
      input: params.userText,
      store: false,
    }),
    signal: AbortSignal.timeout(params.timeoutMs ?? PROVIDER_TIMEOUT_MS),
  });

  if (!res.ok) {
    const detail = (await res.text().catch(() => "")).slice(0, 240);
    throw new Error(`Gemini Interactions v1 HTTP ${res.status}: ${detail}`);
  }

  const data = (await res.json()) as {
    output_text?: string;
    model?: string;
    steps?: Array<{ type?: string; content?: Array<{ type?: string; text?: string }> }>;
    usage?: { input_tokens?: number; output_tokens?: number };
  };

  let text = data.output_text ?? "";
  if (!text && Array.isArray(data.steps)) {
    text = data.steps
      .filter((s) => s.type === "model_output")
      .flatMap((s) => s.content ?? [])
      .filter((c) => c.type === "text" && typeof c.text === "string")
      .map((c) => c.text)
      .join("");
  }

  return {
    text: text.trim(),
    model: data.model ?? model,
    inTok: Number(data.usage?.input_tokens ?? 0),
    outTok: Number(data.usage?.output_tokens ?? 0),
  };
}
