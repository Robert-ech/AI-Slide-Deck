// Browser-safe formatting helpers for engine output (no Node imports; used by client components).

/** Engine check details carry raw dollars ("maturities 8177000000 vs ... 6584000000.0"); show them as $8.18B. */
export function humanizeDetail(detail: string | null | undefined): string {
  return (detail ?? "").replace(/-?\d{7,}(\.\d+)?/g, (raw) => {
    const v = Number(raw);
    const a = Math.abs(v);
    const text = a >= 1e9 ? `$${(a / 1e9).toFixed(2)}B` : `$${(a / 1e6).toFixed(1)}M`;
    return v < 0 ? `−${text}` : text;
  });
}
