/** Locale-aware formatting. Azerbaijani uses space thousands separators ("4 660"). */

export function formatNumber(value: number | null | undefined, lang: string): string {
  if (value == null || Number.isNaN(value)) return "—";
  const locale = lang === "az" ? "az-Latn-AZ" : "en-US";
  const options: Intl.NumberFormatOptions = Number.isInteger(value)
    ? {}
    : { maximumFractionDigits: 2 };
  let out = new Intl.NumberFormat(locale, options).format(value);
  if (lang === "az") out = out.replace(/ | |,/g, " ");
  return out;
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function formatDateShort(iso: string, lang: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleDateString(lang === "az" ? "az-Latn-AZ" : "en-US", {
    month: "short",
    year: "numeric",
  });
}

export function formatTime(ms: number, lang: string): string {
  const date = new Date(ms);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleTimeString(lang === "az" ? "az-Latn-AZ" : "en-US", {
    hour: "2-digit",
    minute: "2-digit",
  });
}

/** "indi/now", "5 dəq/5 min", "3 saat/3 h", "2 gün/2 d"; plain date past a week. */
export function formatRelative(iso: string, lang: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  const az = lang === "az";
  const diffS = Math.max(0, (Date.now() - date.getTime()) / 1000);
  if (diffS < 60) return az ? "indi" : "now";
  if (diffS < 3600) return `${Math.round(diffS / 60)} ${az ? "dəq" : "min"}`;
  if (diffS < 86400) return `${Math.round(diffS / 3600)} ${az ? "saat" : "h"}`;
  if (diffS < 7 * 86400) return `${Math.round(diffS / 86400)} ${az ? "gün" : "d"}`;
  return date.toLocaleDateString(az ? "az-Latn-AZ" : "en-US");
}

/** Interpolate backend {key, params} pairs through i18next-style params. */
export function paramsToStrings(params: Record<string, unknown>): Record<string, string> {
  const out: Record<string, string> = {};
  for (const [k, v] of Object.entries(params)) {
    out[k] = Array.isArray(v) ? v.join(", ") : String(v ?? "");
  }
  return out;
}
