/**
 * Portion-standard figures (Stage 6; meal plans were removed on 4 Dec 2026), the
 * same arithmetic as the API (services/api/app/api/routes/planning.py,
 * compute()), so the form recalculates immediately while typing. The API
 * recalculates and stores the figures; these are only for display.
 *
 * Exact: quantities are whole thousandths and conversion factors whole
 * 10^-12, multiplied as BigInt (450 × 150 g is exactly 67,500 g = 67.5 kg).
 *
 * No imports: tested directly with node --test.
 */

const QUANTITY = /^\d{1,12}(\.\d{1,3})?$/;
const THOUSAND = BigInt(1000);
const ZERO = BigInt(0);

/** "67.5" → 67500n (thousandths); anything else → null. */
export function toMilli(text: string | null | undefined): bigint | null {
  const value = String(text ?? "").trim();
  if (!QUANTITY.test(value)) return null;
  const [whole, fraction = ""] = value.split(".");
  return BigInt(whole) * THOUSAND + BigInt(fraction.padEnd(3, "0"));
}

/** 67500n → "67.5" (no trailing zeros). */
export function milliText(value: bigint): string {
  const negative = value < ZERO;
  const abs = negative ? -value : value;
  const whole = abs / THOUSAND;
  const fraction = String(abs % THOUSAND).padStart(3, "0").replace(/0+$/, "");
  return `${negative ? "−" : ""}${whole}${fraction ? `.${fraction}` : ""}`;
}

export function perPersonError(text: string): string | undefined {
  const value = toMilli(text);
  if (value === null) return "Use a number with up to 3 decimals.";
  if (value <= ZERO) return "Must be more than 0.";
  return undefined;
}
