// Number formatter for data tables. Plain numbers within [1e-3, 1e5) get a
// precision cap; outside that range, scientific notation; null/undefined → "—".

export function fmtNumber(v: unknown): string {
  if (v === null || v === undefined || v === "") return "—";
  if (typeof v === "boolean") return String(v);
  if (typeof v !== "number") return String(v);
  if (Number.isNaN(v)) return "NaN";
  if (!Number.isFinite(v)) return v > 0 ? "+Inf" : "-Inf";
  const abs = Math.abs(v);
  if (abs === 0) return "0";
  if (abs < 1e-3 || abs >= 1e5) return v.toExponential(2);
  return Number(v.toPrecision(5)).toString();
}
